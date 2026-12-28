"""Short-lived Cloudflare delivery of selected local snapshots."""

import asyncio
import os
import re
import secrets
import shutil
import socket
import tempfile
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path

import filetype
import piexif
import uvicorn
from PIL import Image
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route

from threads_mcp.config import Settings
from threads_mcp.errors import Problem


def checked_path(source: str, settings: Settings) -> Path:
    path = Path(source).expanduser()
    if (
        not path.is_absolute()
        or ".." in path.parts
        or not any(
            path.is_relative_to(base) and path.resolve().is_relative_to(base.resolve())
            for base in settings.media.allowed_media_dirs
        )
    ):
        raise Problem("media_denied", "Select files inside allowed_media_dirs.")
    if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise Problem("media_denied", "Choose a direct path without symbolic links.")
    if not path.is_file():
        raise Problem("media_denied", "Select a regular file in allowed_media_dirs.")
    return path


def boxes(data: bytes) -> Generator[tuple[bytes, bytes], None, None]:
    pos = 0
    while pos < len(data):
        size = int.from_bytes(data[pos : pos + 4], "big")
        if size < 8 or pos + size > len(data):
            raise ValueError
        yield data[pos + 4 : pos + 8], data[pos + 8 : pos + size]
        pos += size


def valid_track(track: bytes) -> bool:
    parts = dict(boxes(track))
    if b"edts" in parts:
        raise ValueError
    media = dict(boxes(parts[b"mdia"]))
    if media[b"hdlr"][8:12] != b"vide":
        return False
    table = dict(boxes(dict(boxes(media[b"minf"]))[b"stbl"]))
    sample = table[b"stsd"]
    width = int.from_bytes(sample[40:42], "big")
    height = int.from_bytes(sample[42:44], "big")
    return (
        sample[12:16] in (b"avc1", b"avc3", b"hvc1", b"hev1")
        and 0 < width <= 1920
        and height > 0
        and 0.01 <= width / height <= 10
    )


def check_video(path: Path) -> None:
    # Read only the front movie metadata. Never load a 1 GB video into memory.
    try:
        size = path.stat().st_size
        valid = False
        with path.open("rb") as stream:
            while stream.tell() < size:
                header = stream.read(8)
                payload = int.from_bytes(header[:4], "big") - 8
                if payload < 0 or stream.tell() + payload > size:
                    raise ValueError
                if header[4:] == b"mdat":
                    if valid and payload:
                        return
                    raise ValueError
                if header[4:] != b"moov":
                    stream.seek(payload, os.SEEK_CUR)
                    continue
                if payload > 16_000_000:
                    raise ValueError
                movie = list(boxes(stream.read(payload)))
                header = dict(movie)[b"mvhd"]
                offset = 20 if header[0] else 12
                timescale = int.from_bytes(header[offset : offset + 4], "big")
                duration = int.from_bytes(
                    header[offset + 4 : offset + (12 if header[0] else 8)], "big"
                )
                valid = 0 < duration <= 300 * timescale and any(
                    valid_track(track) for kind, track in movie if kind == b"trak"
                )
    except (ValueError, IndexError, KeyError):
        pass
    raise Problem(
        "invalid_media",
        "Use a fast-start MP4 or MOV video with H.264 or HEVC, no edit lists, at most 1920 pixels wide and up to five minutes long.",
    )


def strip_image(path: Path, mime: str) -> None:
    with Image.open(path, formats=["JPEG", "PNG"]) as image:
        image.verify()
    if mime == "image/jpeg":
        piexif.remove(str(path))
    else:
        # Remove EXIF and textual location metadata without touching compressed pixels.
        data = path.read_bytes()
        clean = bytearray(data[:8])
        pos = 8
        while pos < len(data):
            end = pos + 12 + int.from_bytes(data[pos : pos + 4], "big")
            chunk = data[pos + 4 : pos + 8]
            if chunk not in {b"eXIf", b"tEXt", b"iTXt", b"zTXt"}:
                clean.extend(data[pos:end])
            if chunk == b"IEND":
                break
            pos = end
        path.write_bytes(clean)
    with Image.open(path) as image:
        image.load()
        if image.getexif():
            raise ValueError


def snapshot(settings: Settings, source: str, target: Path) -> str:
    try:
        path = checked_path(source, settings)
        info = path.stat()
        with path.open("rb") as stream:
            if (
                not os.path.samestat(info, os.fstat(stream.fileno()))
                or checked_path(source, settings) != path
            ):
                raise Problem("media_denied", "The selected file changed.")
            mime = filetype.guess_mime(stream.read(512))
            if mime not in {"image/jpeg", "image/png", "video/mp4", "video/quicktime"}:
                raise Problem("invalid_media", "Unsupported format. Use JPEG, PNG, MOV or MP4.")
            limit = 8_000_000 if mime.startswith("image") else 1_000_000_000
            if info.st_size > limit:
                raise Problem("invalid_media", "Limit images to 8 MB and videos to 1 GB.")
            stream.seek(0)
            with target.open("wb") as destination:
                shutil.copyfileobj(stream, destination)
        if target.stat().st_size != info.st_size:
            raise ValueError
        if mime.startswith("image"):
            strip_image(target, mime)
        else:
            check_video(target)
        return str(mime)
    except Problem:
        raise
    except Exception:
        raise Problem("invalid_media", "Check file access, format and media integrity.") from None


class LocalServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self) -> Generator[None, None, None]:
        # Process shutdown belongs to the stdio server.
        yield


@asynccontextmanager
async def serve(files: dict[str, tuple[Path, str]]) -> AsyncIterator[str]:
    async def fetch(request: Request) -> Response:
        item = files.get(request.path_params["key"])
        if item is None:
            return Response(status_code=404)
        path, mime = item
        return FileResponse(path, media_type=mime, headers={"Cache-Control": "private, no-store"})

    app = Starlette(routes=[Route("/{key}", fetch, methods=["GET"])])
    app.router.redirect_slashes = False
    config = uvicorn.Config(
        app,
        access_log=False,
        log_config=None,
        lifespan="off",
        ws="none",
        timeout_graceful_shutdown=1,
    )
    server = LocalServer(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    raise Problem("tunnel_unavailable", "Cannot start the local media server.")
                await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            await task


@asynccontextmanager
async def tunnel(local: str, timeout: float) -> AsyncIterator[str]:
    binary = shutil.which("cloudflared")
    if not binary:
        raise Problem("tunnel_unavailable", "Install cloudflared on PATH or supply public URLs.")
    try:
        process = await asyncio.create_subprocess_exec(
            binary,
            "tunnel",
            "--no-autoupdate",
            "--url",
            local,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        raise Problem("tunnel_unavailable", "Check the cloudflared installation.") from None
    try:
        stream = process.stdout
        assert stream is not None
        try:
            async with asyncio.timeout(timeout):
                while line := await stream.readline():
                    match = re.search(rb"https://[a-z0-9-]+\.trycloudflare\.com\b", line)
                    if match:
                        break
                else:
                    raise Problem(
                        "tunnel_unavailable", "Cloudflared exited before opening a tunnel."
                    )
        except (TimeoutError, ValueError):
            raise Problem(
                "tunnel_timeout", "Check Cloudflare connectivity and tunnel_timeout."
            ) from None

        async def drain() -> None:
            while await stream.read(8192):
                pass

        reader = asyncio.create_task(drain())
        try:
            yield match.group().decode()
        finally:
            reader.cancel()
            with suppress(asyncio.CancelledError):
                await reader
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
        try:
            await asyncio.wait_for(process.communicate(), 2)
        except TimeoutError:
            with suppress(ProcessLookupError):
                process.kill()
            await process.communicate()


@asynccontextmanager
async def delivery(
    settings: Settings, sources: list[str]
) -> AsyncIterator[dict[str, tuple[str, str]]]:
    if not sources:
        yield {}
        return
    with tempfile.TemporaryDirectory() as folder:
        files = {}
        keys = {source: secrets.token_urlsafe(32) for source in sources}
        for source, key in keys.items():
            target = Path(folder) / key
            mime = await asyncio.to_thread(snapshot, settings, source, target)
            files[key] = (target, mime)
        async with serve(files) as local, tunnel(local, settings.media.tunnel_timeout) as public:
            yield {
                source: (
                    f"{public}/{key}",
                    "IMAGE" if files[key][1].startswith("image") else "VIDEO",
                )
                for source, key in keys.items()
            }
