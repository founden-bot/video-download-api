"""The server with a stand-in for the downloader: no network, no key, no credits."""

import threading
import time

import pytest
from bulk_video_downloader import Video
from fastapi.testclient import TestClient
from video_download_api import Settings, app

LINK = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


class Fetch:
    """What `fetch` would answer, and what it was asked."""

    def __init__(self):
        self.asked, self.answer, self.hold = [], {}, None

    def __call__(self, link, out, format, quality, **options):
        self.asked.append((link, format, quality, options))
        if self.hold:
            self.hold.wait(5)
        if self.answer:
            return Video(link, **self.answer)
        import os

        os.makedirs(out, exist_ok=True)
        path = os.path.join(out, f"Me at the zoo.{format}")
        with open(path, "wb") as file:
            file.write(b"video")
        return Video(link, status="done", files=[path], title="Me at the zoo", size=5, source="site")


@pytest.fixture
def fetch():
    return Fetch()


def client(fetch, tmp_path, **settings):
    return TestClient(app(Settings(folder=str(tmp_path), **settings), fetch=fetch))


def test_one_request_gives_the_file(fetch, tmp_path):
    with client(fetch, tmp_path) as api:
        got = api.get("/download", params={"url": LINK, "format": "mp3"})
    assert got.status_code == 200 and got.content == b"video" and got.headers["x-video-source"] == "site"
    assert "Me%20at%20the%20zoo.mp3" in got.headers["content-disposition"]
    link, format, quality, options = fetch.asked[0]
    assert (link, format, quality) == (LINK, "mp3", "1080")
    assert options["sites"] == ["default", "-generic"] and options["via"].startswith("video-download-api/")


def test_google_cloud_run_gets_the_file_in_pieces(fetch, tmp_path, monkeypatch):
    """It refuses an answer over 32 MiB whose length is said first (its quotas page, 29 December 2026)."""
    with client(fetch, tmp_path) as api:
        usual = api.get("/download", params={"url": LINK})
        monkeypatch.setenv("K_SERVICE", "video-download-api")
        there = api.get("/download", params={"url": LINK})
    assert usual.headers["content-length"] == "5" and "content-length" not in there.headers
    assert there.status_code == 200 and there.content == b"video"
    for name in ("content-type", "content-disposition", "x-video-source", "x-credits-used"):
        assert there.headers[name] == usual.headers[name]


def test_the_same_request_is_downloaded_once(fetch, tmp_path):
    with client(fetch, tmp_path) as api:
        for _ in range(3):
            assert api.get("/download", params={"url": LINK}).status_code == 200
        assert api.get("/download", params={"url": LINK, "quality": "360"}).status_code == 200
    assert [ask[2] for ask in fetch.asked] == ["1080", "360"]


def test_a_job_is_started_read_and_its_file_taken(fetch, tmp_path):
    fetch.hold = threading.Event()
    with client(fetch, tmp_path) as api:
        started = api.post("/jobs", json={"url": LINK})
        assert started.status_code == 202 and started.json()["status"] == "processing"
        assert api.get(f"/jobs/{started.json()['id']}/files/0").status_code == 404
        fetch.hold.set()
        for _ in range(50):
            now = api.get(started.json()["status_url"]).json()
            if now["status"] != "processing":
                break
            time.sleep(0.05)
        assert now["status"] == "done" and now["title"] == "Me at the zoo" and now["credits_used"] == 0
        assert api.get(now["files"][0]).content == b"video"
        assert api.get("/jobs/nothing").status_code == 404


def test_only_who_has_the_token_is_served(fetch, tmp_path):
    with client(fetch, tmp_path, token="secret") as api:
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer ünï".encode()}):
            assert api.get("/download", params={"url": LINK}, headers=headers).status_code == 401
        assert not fetch.asked and api.get("/health").status_code == 200
        assert api.get("/download", params={"url": LINK}, headers={"Authorization": "Bearer secret"}).status_code == 200


@pytest.mark.parametrize(("answer", "status", "code"), [
    ({"reason": "no_key", "error": "Sign in to confirm you're not a bot."}, 502, "refused_by_site"),
    ({"reason": "no_credits", "help_link": "https://suprsonic.ai/plans"}, 402, "no_credits"),
    ({"reason": "limit"}, 429, "daily_limit"),
    ({"reason": "failed", "error": "Private video"}, 422, "not_downloaded"),
])
def test_a_video_that_does_not_come_says_why(fetch, tmp_path, answer, status, code):
    fetch.answer = {"status": "failed", **answer}
    with client(fetch, tmp_path) as api:
        got = api.get("/download", params={"url": LINK})
        assert got.status_code == status and got.json()["detail"]["code"] == code
        # A failure is tried again when it is asked for again.
        assert api.get("/download", params={"url": LINK}).status_code == status and len(fetch.asked) == 2


def test_a_long_one_can_be_asked_for_again(fetch, tmp_path):
    fetch.hold = threading.Event()
    with client(fetch, tmp_path, wait_seconds=0.05) as api:
        assert api.get("/download", params={"url": LINK}).status_code == 504
        fetch.hold.set()
        time.sleep(0.2)
        assert api.get("/download", params={"url": LINK}).status_code == 200
    assert len(fetch.asked) == 1


def test_files_are_dropped_after_a_while(fetch, tmp_path):
    with client(fetch, tmp_path) as api:
        api.get("/download", params={"url": LINK})
        jobs = api.app.state.jobs
        jobs.clean()
        assert len(jobs.all) == 1
        next(iter(jobs.all.values())).ended -= 3601
        jobs.clean()
        assert not jobs.all and not any(tmp_path.iterdir())


def test_only_an_address_on_the_internet_is_taken(fetch, tmp_path):
    with client(fetch, tmp_path) as api:
        assert api.get("/download", params={"url": "file:///etc/passwd"}).status_code == 422
        assert api.get("/download", params={"url": LINK, "format": "exe"}).status_code == 422
        for host in ("127.0.0.1:8000", "localhost", "192.168.1.1", "169.254.169.254", "[::1]"):
            assert api.get("/download", params={"url": f"http://{host}/videos/watch/1"}).status_code == 422, host
    assert not fetch.asked
