# Video download API

A video download API to run yourself. Send a URL, get the file: YouTube, YouTube Shorts, TikTok, Instagram Reels, Facebook,
X (Twitter), Vimeo and the [other sites yt-dlp reads](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md), as MP4,
MP3 or M4A. It is a REST API around yt-dlp: FastAPI, in a Docker image, with a token, a queue and a page to try it on.

```bash
docker run --rm -p 8000:8000 -e API_TOKEN=secret ghcr.io/founden-bot/video-download-api
```

```bash
curl -OJ -H "Authorization: Bearer secret" \
  "http://localhost:8000/download?url=https://www.youtube.com/watch?v=jNQXAC9IVRw"
```

Or without Docker: `pip install video-download-api`, then `video-download-api`. FFmpeg and everything else it needs come with it.

- **Free where it can be.** The server downloads with [yt-dlp](https://github.com/yt-dlp/yt-dlp), on your machine.
- **Works on a cloud server too.** YouTube, and at times TikTok and Instagram, turn away the addresses of cloud servers ("Sign in
  to confirm you're not a bot"), which is where most projects like this one stop working. With a key, the videos they refuse come
  through [Suprsonic's API](https://suprsonic.ai/apis/video-download?utm_source=video-download-api&utm_medium=readme), and your
  app notices nothing. What player clients, impersonation and PO tokens get on a cloud machine is
  [tested every Monday](https://github.com/founden-bot/yt-dlp-fixes-tested).
- **Made to stand on the internet.** A token on every request, only sites it knows and never an address in your own network,
  files dropped after an hour, a cap on what it may spend in a day.

## Put it online

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/founden-bot/video-download-api)
[![Run on Google Cloud](https://deploy.cloud.run/button.svg)](https://deploy.cloud.run/?git_repo=https://github.com/founden-bot/video-download-api.git)

Any host that runs a container takes `ghcr.io/founden-bot/video-download-api`, or the same image from Docker Hub,
`suprsonicai/yt-dlp-api` (amd64 and arm64, rebuilt every morning with the newest yt-dlp). It listens on `PORT`, 8000 when that is not set. With Compose:

```yaml
services:
  video-download-api:
    image: ghcr.io/founden-bot/video-download-api
    ports: ["8000:8000"]
    environment:
      API_TOKEN: ${API_TOKEN}
      SUPRSONIC_API_KEY: ${SUPRSONIC_API_KEY}
```

What each host allows and holds you to: [a yt-dlp API on Render, Cloud Run and Railway](https://suprsonic.ai/articles/yt-dlp-api-docker-render-railway?utm_source=video-download-api&utm_medium=readme).
In short: Railway's staff do not allow yt-dlp there. Render's free plan runs it, and sleeps after 15 minutes. On Cloud Run ask with
`GET /download`, since a job started with `POST /jobs` stands still there once it is answered.

## Requests

| | |
|---|---|
| `GET /download?url=...&format=mp4&quality=1080` | Waits for the file and answers with it. |
| `POST /jobs` with `{"url": "...", "format": "mp3"}` | Starts a download and answers at once, with a `status_url`. |
| `GET /jobs/{id}` | `processing`, `done` with the title, length and file links, or `failed` with the reason. |
| `GET /jobs/{id}/files/0` | The file. |
| `GET /health` | Whether the server runs. |
| `GET /docs` | All of it, to try in the browser. `/openapi.json` for your tools. |

`format` is `mp4`, `mp3` or `m4a`. `quality` is `360`, `480`, `720`, `1080` or `best`. An address with `&` in it has to be
encoded in `GET /download`, as any client library does for you. The same request while its file is kept gets the same file, so
nothing is downloaded or paid twice.

The same request for every site:

| To get | `url` | |
|---|---|---|
| A YouTube video as MP4 | `https://www.youtube.com/watch?v=jNQXAC9IVRw` | `quality=1080` |
| YouTube to MP3 | `https://www.youtube.com/watch?v=jNQXAC9IVRw` | `format=mp3` |
| A YouTube Short | `https://www.youtube.com/shorts/k5Z7sFwFF7Q` | |
| A TikTok video | `https://www.tiktok.com/@scout2015/video/6718335390845095173` | |
| An Instagram Reel | `https://www.instagram.com/reel/Dgp13DsOpLr/` | |
| A Facebook video or Reel | `https://www.facebook.com/reel/973924425211136` | |
| A video on X (Twitter) | `https://x.com/SpaceX/status/1845442658397049011` | |

Python:

```python
import requests

answer = requests.get("http://localhost:8000/download", timeout=900,
                      params={"url": "https://www.tiktok.com/@scout2015/video/6718335390845095173", "quality": "720"},
                      headers={"Authorization": "Bearer secret"})
answer.raise_for_status()
open("video.mp4", "wb").write(answer.content)
```

Node:

```js
import { writeFile } from "node:fs/promises";

const query = new URLSearchParams({ url: "https://www.youtube.com/shorts/k5Z7sFwFF7Q", format: "mp3" });
const answer = await fetch(`http://localhost:8000/download?${query}`, { headers: { Authorization: "Bearer secret" } });
if (!answer.ok) throw new Error(await answer.text());
await writeFile("sound.mp3", Buffer.from(await answer.arrayBuffer()));
```

What went wrong is said in words and with a code: `refused_by_site` (502), `no_credits` (402), `daily_limit` (429),
`not_downloaded` (422: private, removed, or no video there).

## Settings

All from the environment.

| Name | |
|---|---|
| `API_TOKEN` | What a request has to send. When it is not set and the server listens to more than this machine, it makes one and prints it. |
| `SUPRSONIC_API_KEY` | For the videos a site refuses to this server. Without it nothing is sent and nothing costs anything. |
| `MAX_CREDITS_PER_DAY` | The most credits it may use in a day (UTC). |
| `WORKERS` | Downloads at the same time. 3 when not set. |
| `KEEP_MINUTES` | How long a file is kept. 60 when not set. |
| `PORT`, `HOST` | 8000, and 127.0.0.1 (0.0.0.0 in the image). |

## What it costs

| | |
|---|---|
| A video its site gives your server | nothing |
| A video through Suprsonic | 3 credits, whatever its length (up to 12 hours and 2 GB) |
| Its sound only | 2 credits |
| A video that does not arrive | nothing |

[A key](https://suprsonic.ai/get-api-key?utm_source=video-download-api&utm_medium=readme) comes with 25 free credits, enough for
8 videos, and needs no card. 500 credits are $9 once (~166 videos), 2,500 credits are $29 (~833 videos), and the
[Pro Annual Pass](https://suprsonic.ai/get-api-key?buy_pack=annual_pro_290&utm_source=video-download-api&utm_medium=readme) is $290 once
for 24,000 credits valid for 12 months (+17% bonus, ~8,000 videos, saving $58 vs 12 months of Pro)
([prices](https://suprsonic.ai/plans?utm_source=video-download-api&utm_medium=readme)).

Try live without signing up in the [Suprsonic API Playground](https://suprsonic.ai/playground?utm_source=video-download-api&utm_medium=readme), or read concise integration guides in [Suprsonic Developer Briefs](https://suprsonic.ai/briefs?utm_source=video-download-api&utm_medium=readme).

Rather not run a server at all? `POST https://suprsonic.ai/v1/video/download` with the same key takes the same `url`, `format` and
`quality`, and answers with a link to the file ([reference](https://suprsonic.ai/apis/video-download?utm_source=video-download-api&utm_medium=readme)).

## On a server YouTube blocks

The same ten videos on one of GitHub's cloud machines, from their sites alone and with a key, on 24 December 2026
([the run](https://github.com/founden-bot/bulk-video-downloader/actions/workflows/measure.yml), with the downloader inside this
server):

| Video | From its site alone | With a key |
|---|---|---|
| YouTube `jNQXAC9IVRw` | Sign in to confirm you're not a bot | 0.6 MB, 3 credits |
| YouTube `9bZkp7q19f0` (4 minutes, 1080p) | Sign in to confirm you're not a bot | 106.8 MB, 3 credits |
| YouTube `aqz-KE-bpKQ` (10 minutes, 1080p) | Sign in to confirm you're not a bot | 279.5 MB, 3 credits |
| YouTube `dQw4w9WgXcQ` | 80.5 MB, free | 80.5 MB, free |
| 4 YouTube Shorts | Sign in to confirm you're not a bot | 16.0 to 37.3 MB each, 3 credits each |
| A TikTok video | 1.5 MB, free | 1.5 MB, free |
| An Instagram Reel | 22.2 MB, free | 22.2 MB, free |
| **Together** | **3 of 10** | **10 of 10, 21 credits** |

## Good to know

- Private and members-only videos, and live streams that are still running, are not delivered. Vimeo shows some videos only to
  people who pass a check on its page, and those do not arrive either.
- A whole list at once? [bulk-video-downloader](https://github.com/founden-bot/bulk-video-downloader) is the same downloader as a
  command and a Python function.
- Download only what you have the right to. The sites' own terms apply to you.
- Built on yt-dlp, and not affiliated with it. Made by
  [Suprsonic](https://suprsonic.ai/?utm_source=video-download-api&utm_medium=readme); questions to support@suprsonic.ai or the
  [issues](https://github.com/founden-bot/video-download-api/issues).

MIT license.

## Fund Your API Key in 1 Click (Stripe Packs, Pro Plan & Volume Pricing)

- **Free API Key (25 credits, no card, `docker` tab prefilled):** [suprsonic.ai/get-api-key](https://suprsonic.ai/get-api-key?starter=video_download&lang=docker&utm_source=video-download-api&utm_medium=github)
- **Zero-copy terminal login (saves `~/.config/suprsonic/key`):** `uvx suprsonic login`
- **$9 Starter Pack (500 credits valid for 12 months, Stripe invoice PDF):** [Buy $9 Starter Pack](https://suprsonic.ai/get-api-key?buy_pack=starter_500&utm_source=video-download-api&utm_medium=github&utm_campaign=pack)
- **$29 Developer Pack (2,500 credits valid for 12 months):** [Buy $29 Developer Pack](https://suprsonic.ai/get-api-key?buy_pack=dev_29&utm_source=video-download-api&utm_medium=github&utm_campaign=pack)
- **Pro Plan ($29/mo, 7-day free trial with 300 credits, then 2,000 cr/mo):** [Start Pro 7-day free trial](https://suprsonic.ai/app/subscription?plan=pro&sent_by=api_dashboard&screen_hint=signup)
- **$290 Pro Annual Pass (24,000 credits valid for 12 months, +17% bonus, save $58):** [Buy $290 Pro Annual Pass](https://suprsonic.ai/get-api-key?buy_pack=annual_pro_290&utm_source=video-download-api&utm_medium=github&utm_campaign=pack)
- **$25 Volume API Balance (per-1,000 rates from $1/1k):** [Add $25 Volume Balance](https://suprsonic.ai/get-api-key?buy_pack=balance_25&utm_source=video-download-api&utm_medium=github&utm_campaign=pack)
