import asyncio
import io
import shutil
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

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
