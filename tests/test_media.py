import asyncio
import io
import shutil
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import anyio
import httpx
import pytest
from PIL import Image

from threads_mcp.config import Media, Settings
from threads_mcp.errors import Problem
from threads_mcp.media import delivery


async def test_local_access(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    directory = root / "images"
    directory.mkdir()
    settings = Settings(directory=root)
    async with delivery(settings, []) as urls:
        assert urls == {}
    with pytest.raises(Problem, match="allowed_media_dirs"):
        async with delivery(settings, [str(directory / "photo")]):
            pytest.fail()
    settings.media.allowed_media_dirs = [directory]
    private = root / "private"
    private.write_bytes(b"private")
    invalid = directory / "invalid.jpg"
    invalid.write_bytes(b"not media")
    for file in [private, directory / ".." / "private", invalid]:
        with pytest.raises(Problem, match="allowed_media_dirs|format"):
            async with delivery(settings, [str(file)]):
                pytest.fail()
    link = directory / "link"
    try:
        link.symlink_to(invalid)
    except OSError:
        pytest.skip("No symbolic link support")
    with pytest.raises(Problem, match="symbolic"):
        async with delivery(settings, [str(link)]):
            pytest.fail()


class Tunnel:
    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        script: str = 'print("https://random.trycloudflare.com",flush=True);time.sleep(30)',
    ):
        self.processes: list[asyncio.subprocess.Process] = []
        self.local = ""
        launch = asyncio.create_subprocess_exec

        async def start(*args: str, **kwargs: Any) -> asyncio.subprocess.Process:
            self.local = args[args.index("--url") + 1]
            process = await launch(sys.executable, "-c", "import time;" + script, **kwargs)
            self.processes.append(process)
            return process

        monkeypatch.setattr(shutil, "which", lambda name: sys.executable)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", start)


def photo(path: Path) -> Path:
    exif = Image.Exif()
    exif[270] = "private"
    Image.new("RGB", (10, 20)).save(path, exif=exif)
    return path


async def test_tunnel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path.resolve()
    settings = Settings(directory=root, media=Media(allowed_media_dirs=[root]))
    tunnel = Tunnel(monkeypatch)
    files = [photo(root / "private.jpg"), photo(root / "secret.png")]
    async with httpx.AsyncClient(trust_env=False) as client:
        async with delivery(settings, list(map(str, files))) as urls:
            assert len(tunnel.processes) == 1
            assert (await client.get(tunnel.local + "/")).status_code == 404
            assert (await client.get(tunnel.local + "/private.jpg")).status_code == 404
            for path in files:
                url, kind = urls[str(path)]
                assert (
                    kind == "IMAGE"
                    and path.name not in url
                    and url.startswith("https://random.trycloudflare.com/")
                )
                data = await client.get(tunnel.local + urlparse(url).path)
                assert not Image.open(io.BytesIO(data.content)).getexif()
                with Image.open(path) as original:
                    assert original.getexif()[270] == "private"
                ranged = await client.get(
                    tunnel.local + urlparse(url).path, headers={"Range": "bytes=1-6"}
                )
                assert ranged.status_code == 206 and ranged.content == data.content[1:7]
        assert tunnel.processes[0].returncode is not None
        with pytest.raises(httpx.ConnectError):
            await client.get(tunnel.local)


async def test_cleanup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path.resolve()
    settings = Settings(directory=root, media=Media(allowed_media_dirs=[root], tunnel_timeout=0.1))
    path = str(photo(root / "photo.jpg"))
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(Problem, match="Install cloudflared"):
        async with delivery(settings, [path]):
            pytest.fail()
    hung = Tunnel(monkeypatch, "time.sleep(30)")
    with pytest.raises(Problem, match="tunnel_timeout"):
        async with delivery(settings, [path]):
            pytest.fail()
    assert hung.processes[0].returncode is not None


async def test_cancel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path.resolve()
    settings = Settings(directory=root, media=Media(allowed_media_dirs=[root]))
    path = str(photo(root / "photo.jpg"))
    tunnel = Tunnel(monkeypatch)
    ready = asyncio.Event()

    async def active() -> None:
        async with delivery(settings, [path]):
            ready.set()
            await asyncio.sleep(20)

    task = asyncio.create_task(active())
    await asyncio.wait_for(ready.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert tunnel.processes[0].returncode is not None


async def test_malformed_video(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path.resolve()
    settings = Settings(directory=root, media=Media(allowed_media_dirs=[root]))
    path = root / "video.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00isommp42" + bytes(128))
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(Problem, match="video"):
        async with delivery(settings, [str(path)]):
            pytest.fail()


async def test_cancel_scope_stops_stubborn_tunnel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve()
    settings = Settings(directory=root, media=Media(allowed_media_dirs=[root]))
    path = str(photo(root / "photo.jpg"))
    tunnel = Tunnel(
        monkeypatch,
        'import signal;signal.signal(signal.SIGTERM, signal.SIG_IGN);print("https://random.trycloudflare.com",flush=True);time.sleep(30)',
    )
    try:
        with anyio.CancelScope() as scope:
            async with delivery(settings, [path]):
                scope.cancel()
                await anyio.sleep_forever()
        assert scope.cancelled_caught
        assert tunnel.processes[0].returncode is not None
        async with httpx.AsyncClient(trust_env=False) as client:
            with pytest.raises(httpx.ConnectError):
                await client.get(tunnel.local)
    finally:
        for process in tunnel.processes:
            if process.returncode is None:
                process.kill()
                await process.wait()


async def test_image_aspect_ratio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path.resolve()
    settings = Settings(directory=root, media=Media(allowed_media_dirs=[root]))
    path = root / "wide.png"
    Image.new("RGB", (101, 10)).save(path)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(Problem, match="10:1"):
        async with delivery(settings, [str(path)]):
            pytest.fail()


@pytest.mark.parametrize(
    ("fps", "audio", "sample_size", "accepted"),
    [
        (30, b"mp4a", 1000, True),
        (20, b"mp4a", 1000, False),
        (61, b"mp4a", 1000, False),
        (30, b"ac-3", 1000, False),
        (30, b"mp4a", 500000, False),
    ],
)
async def test_video_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fps: int,
    audio: bytes,
    sample_size: int,
    accepted: bool,
) -> None:
    from struct import pack

    def box(name: bytes, payload: bytes) -> bytes:
        return pack(">I", len(payload) + 8) + name + payload

    duration = bytes(12) + pack(">II", 1000, 1000)

    def track(kind: bytes, codec: bytes, description: bytes, count: int, size: int) -> bytes:
        sample = box(b"stsd", pack(">II", 0, 1) + box(codec, description))
        sizes = box(b"stsz", pack(">III", 0, size, count))
        media = (
            box(b"mdhd", duration)
            + box(b"hdlr", bytes(8) + kind)
            + box(b"minf", box(b"stbl", sample + sizes))
        )
        return box(b"trak", box(b"mdia", media))

    video = track(b"vide", b"avc1", bytes(24) + pack(">HH", 640, 480), fps, sample_size)
    sound = track(b"soun", audio, bytes(16) + pack(">HHHHI", 2, 16, 0, 0, 48000 << 16), 48, 200)
    movie = box(b"moov", box(b"mvhd", duration) + video + sound)
    root = tmp_path.resolve()
    path = root / "test.mp4"
    path.write_bytes(
        box(b"ftyp", b"mp42" + bytes(4) + b"isommp42") + movie + box(b"mdat", bytes(100))
    )
    settings = Settings(directory=root, media=Media(allowed_media_dirs=[root]))
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(Problem) as error:
        async with delivery(settings, [str(path)]):
            pytest.fail()
    assert error.value.code == ("tunnel_unavailable" if accepted else "invalid_media")
