import hashlib
import hmac
import ipaddress
import os
import shutil
import socket
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as StillRunning
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

import yt_dlp
from bulk_video_downloader import Budget, Video, fetch
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, HttpUrl

KEY_PAGE = "https://suprsonic.ai/get-api-key?starter=video_download&lang=docker&utm_source=video-download-api&utm_medium=server"
# Only sites yt-dlp has an extractor for. Its general one opens any address, the server's own network included.
SITES = ["default", "-generic"]

Format = Literal["mp4", "mp3", "m4a"]
Quality = Literal["360", "480", "720", "1080", "best"]


def _is_public(host: str) -> bool:
    """Whether every address `host` stands for is one on the internet, and not in the server's own network."""
    try:
        found = {place[4][0].partition("%")[0] for place in socket.getaddrinfo(host.strip("[]"), None)}
    except OSError:
        return True  # nothing by this name: the download says so
    return all(ipaddress.ip_address(address).is_global for address in found)


def _pieces(path: Path) -> Iterator[bytes]:
    with open(path, "rb") as file:
        while piece := file.read(1 << 20):
            yield piece


def _number(name: str, usual: int | None) -> int | None:
    said = (os.environ.get(name) or "").strip()
    return int(said) if said else usual


@dataclass
class Settings:
    """Read from the environment."""

    token: str = field(default_factory=lambda: (os.environ.get("API_TOKEN") or "").strip())
    workers: int = field(default_factory=lambda: _number("WORKERS", 3) or 1)
    keep_minutes: int = field(default_factory=lambda: _number("KEEP_MINUTES", 60) or 1)
    wait_seconds: int = field(default_factory=lambda: _number("WAIT_SECONDS", 900) or 1)
    credits_a_day: int | None = field(default_factory=lambda: _number("MAX_CREDITS_PER_DAY", None))
    folder: str = field(default_factory=lambda: os.environ.get("FILES_DIR") or "")


class Ask(BaseModel):
    url: HttpUrl
    format: Format = "mp4"
    quality: Quality = "1080"


@dataclass
class Job:
    id: str
    ask: Ask
    folder: Path
    work: Future | None = None
    started: float = field(default_factory=time.time)
    ended: float | None = None


class Jobs:
    """What is being downloaded and what is kept. The same request while its file is kept gets that file."""

    def __init__(self, settings: Settings, fetch: Callable[..., Video] = fetch):
        self.settings, self.fetch = settings, fetch
        self.folder = Path(settings.folder or tempfile.mkdtemp(prefix="video-download-api-"))
        self.pool = ThreadPoolExecutor(settings.workers)
        self.all: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.day, self.budget = "", Budget()

    def today(self) -> Budget:
        day = time.strftime("%Y-%m-%d", time.gmtime())
        with self.lock:
            if day != self.day:
                self.day, self.budget = day, Budget(self.settings.credits_a_day)
            # Credits can be added at any time, so an account that had none is asked again.
            self.budget.empty = False
            return self.budget

    def start(self, ask: Ask) -> Job:
        if not _is_public(ask.url.host or ""):
            raise HTTPException(422, {"code": "not_downloaded", "message": "This address is not one on the internet"})
        name = hashlib.sha256(f"{ask.url} {ask.format} {ask.quality}".encode()).hexdigest()[:24]
        budget = self.today()
        with self.lock:
            job = self.all.get(name)
            if job and (not job.work.done() or job.work.result().status == "done"):
                return job
            job = self.all[name] = Job(name, ask, self.folder / name)
            job.work = self.pool.submit(self.run, job, budget)
            return job

    def run(self, job: Job, budget: Budget) -> Video:
        from . import __version__

        try:
            return self.fetch(str(job.ask.url), str(job.folder), job.ask.format, job.ask.quality, budget=budget,
                              via=f"video-download-api/{__version__}", sites=SITES)
        finally:
            job.ended = time.time()

    def clean(self) -> None:
        """Drop what ended longer ago than files are kept."""
        with self.lock:
            old = [job for job in self.all.values()
                   if job.ended and time.time() - job.ended > self.settings.keep_minutes * 60]
            for job in old:
                del self.all[job.id]
        for job in old:
            shutil.rmtree(job.folder, ignore_errors=True)


def problem(video: Video) -> HTTPException:
    said = video.error.rstrip(".") or "the video did not arrive"
    if video.reason == "no_key":
        return HTTPException(502, {
            "code": "refused_by_site",
            "message": f"The site did not give this video to this server: {said}.",
            "fix": f"YouTube and other sites turn most cloud servers away. Set SUPRSONIC_API_KEY to a key from {KEY_PAGE} "
                   "(25 free credits, 3 a video, nothing for one that does not arrive) and ask again.",
        })
    if video.reason == "no_credits":
        return HTTPException(402, {
            "code": "no_credits",
            "message": f"The site did not give this video to this server ({said}), and the Suprsonic account has no credits left.",
            "fix": f"Add credits at {video.help_link} and ask again.",
        })
    if video.reason == "limit":
        return HTTPException(429, {
            "code": "daily_limit",
            "message": f"The site did not give this video to this server ({said}), and MAX_CREDITS_PER_DAY is reached.",
        })
    return HTTPException(422, {"code": "not_downloaded", "message": f"{said}."})


def app(settings: Settings | None = None, *, fetch: Callable[..., Video] = fetch) -> FastAPI:
    settings = settings or Settings()
    jobs = Jobs(settings, fetch)
    stop = threading.Event()

    @asynccontextmanager
    async def life(_: FastAPI):
        def keep_clean():
            while not stop.wait(60):
                jobs.clean()

        threading.Thread(target=keep_clean, daemon=True).start()
        yield
        stop.set()
        jobs.pool.shutdown(wait=False, cancel_futures=True)

    from . import __version__

    api = FastAPI(
        title="Video download API", version=__version__, lifespan=life,
        description="Send the link of a video, get its file: YouTube, Shorts, TikTok, Instagram, Facebook, X, Vimeo and the "
                    "other sites yt-dlp reads.")
    api.state.jobs = jobs
    bearer = HTTPBearer(auto_error=False, description="The server's API_TOKEN")

    def allowed(token: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if settings.token and not (token and hmac.compare_digest(token.credentials.encode(), settings.token.encode())):
            raise HTTPException(401, {"code": "no_token", "message": "Send the server's API_TOKEN: Authorization: Bearer ..."})

    def shown(job: Job, request: Request) -> dict:
        answer = {"id": job.id, "status": "processing", "url": str(job.ask.url), "format": job.ask.format,
                  "status_url": str(request.url_for("job", id=job.id))}
        if not job.work.done():
            return answer
        video = job.work.result()
        if video.status != "done":
            return {**answer, "status": "failed", "error": problem(video).detail}
        return {**answer, "status": "done", "title": video.title, "uploader": video.uploader,
                "duration_seconds": video.seconds, "resolution": video.resolution, "size_bytes": video.size,
                "source": video.source, "credits_used": video.credits,
                "files": [str(request.url_for("file", id=job.id, number=number)) for number in range(len(video.files))],
                "kept_until": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(job.ended + settings.keep_minutes * 60))}

    def give(video: Video, number: int = 0) -> Response:
        path = Path(video.files[number])
        answer = FileResponse(path, filename=path.name, headers={
            "X-Video-Source": video.source, "X-Credits-Used": str(video.credits)})
        if not os.environ.get("K_SERVICE"):
            return answer
        # Google Cloud Run (which sets this name) refuses an answer over 32 MiB, unless it comes in pieces with no length said first.
        told = {name: value for name, value in answer.headers.items() if name not in ("content-length", "accept-ranges")}
        return StreamingResponse(_pieces(path), headers=told, media_type=answer.media_type)

    def find(id: str) -> Job:
        job = jobs.all.get(id)
        if not job:
            raise HTTPException(404, {"code": "no_such_job", "message": "No such job, or its file is no longer kept"})
        return job

    @api.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/docs")

    @api.get("/health", summary="Whether the server runs")
    def health():
        return {"ok": True, "yt_dlp": yt_dlp.version.__version__, "suprsonic_key": bool(os.environ.get("SUPRSONIC_API_KEY"))}

    @api.get("/download", summary="Get a video's file in one request", response_class=FileResponse,
             dependencies=[Depends(allowed)])
    def download(url: Annotated[HttpUrl, Query(description="The video's address")], format: Format = "mp4",
                 quality: Quality = "1080"):
        """Waits for the file and answers with it. For videos of an hour or more, `POST /jobs` is the better way."""
        job = jobs.start(Ask(url=url, format=format, quality=quality))
        try:
            video = job.work.result(settings.wait_seconds)
        except StillRunning:
            raise HTTPException(504, {"code": "still_running", "message": "Still downloading. Ask again, or use POST /jobs",
                                      "id": job.id}) from None
        if video.status != "done":
            raise problem(video)
        return give(video)

    @api.post("/jobs", status_code=202, summary="Start a download", dependencies=[Depends(allowed)])
    def start(ask: Ask, request: Request):
        """Answers at once. Read `status_url` until `status` is `done` or `failed`."""
        return shown(jobs.start(ask), request)

    @api.get("/jobs/{id}", name="job", summary="How a download stands", dependencies=[Depends(allowed)])
    def job(id: str, request: Request):
        return shown(find(id), request)

    @api.get("/jobs/{id}/files/{number}", name="file", summary="Get a job's file", response_class=FileResponse,
             dependencies=[Depends(allowed)])
    def file(id: str, number: int):
        found = find(id)
        video = found.work.result() if found.work.done() else None
        if not video or not 0 <= number < len(video.files):
            raise HTTPException(404, {"code": "no_such_file", "message": "This job has no such file yet"})
        return give(video, number)

    return api


def main() -> None:
    import argparse
    import secrets

    import uvicorn

    parser = argparse.ArgumentParser(prog="video-download-api", description="Start the video download API.")
    parser.add_argument("--host", default=os.environ.get("HOST") or "127.0.0.1", help="the address to listen on (127.0.0.1)")
    parser.add_argument("--port", type=int, default=_number("PORT", 8000), help="the port to listen on (8000)")
    told = parser.parse_args()
    settings = Settings()
    if not settings.token and told.host not in ("127.0.0.1", "localhost", "::1"):
        settings.token = secrets.token_urlsafe(24)
        print(f"API_TOKEN is not set, so this run made one: {settings.token}", flush=True)
    if not os.environ.get("SUPRSONIC_API_KEY"):
        print(f"Without SUPRSONIC_API_KEY this server delivers what the sites give to its address. A key: {KEY_PAGE}", flush=True)
    uvicorn.run(app(settings), host=told.host, port=told.port, proxy_headers=True, forwarded_allow_ips="*")
