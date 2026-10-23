# Yami

Temporary web tool for reviewing media creatives. Upload a CSV or XLSX of public URLs (up to 30,000). Background workers fetch a thumbnail, compute pHash and dHash, and group lookalikes. You can correct the groups, export XLSX or JSON, then finish the session. Files and database rows are deleted on finish and again when a session expires.

There is no login. Treat the deployment as a private tool and firewall it.

## Stack

- SvelteKit, TypeScript, Tailwind CSS
- FastAPI, PostgreSQL, Redis, Python workers
- Docker Compose, Nginx
- Thumbnails on local disk only (`/data/sessions/{id}/`)

## Local setup

Install [Docker](https://docs.docker.com/get-docker/) and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-groups
docker compose up --build
```

Open http://localhost:8080.

The URL column defaults to `CREATIVE_URL_SUPPLIER`. After you choose a file, pick another header if the URLs are in a different column. Lookalikes are grouped with pHash and dHash only inside the same brand. The brand column defaults to `BRAND`, and you can choose a different header or leave brands together. A file that is only a list of URLs also works. Supported pages are YouTube, TikTok, Facebook, Instagram, Pinterest, X, and AdClarity (`_video.mp4` or `.mp4` is rewritten to `.jpeg`). Other direct image URLs are fetched as-is. If a site blocks the request, that row is marked `BLOCKED`, `NOT_FOUND`, `TIMEOUT`, `UNSUPPORTED`, or `FAILED` and shown as `?`. The rest of the batch continues.

### Tests

```bash
uv run pytest
uv run pyright
```

Frontend type check, from `frontend/`:

```bash
npm install
npm run check
```

## VPS deployment

The same Compose file is the production layout. On an Ubuntu VPS (Singapore or otherwise):

1. Install Docker Engine and the Compose plugin.
2. Clone this repository and `cd` into it.
3. Optional: copy `.env.example` to `.env` and change limits. Compose overrides `DATABASE_URL`, `REDIS_URL`, and `DATA_DIR` so the containers can reach each other.
4. Open only the ports you need. The app listens on `${HTTP_PORT:-8080}`. A typical firewall allows SSH and that HTTP port from your IP, not the whole internet.
5. Start it:

```bash
docker compose up -d --build
docker compose ps
```

6. Put TLS in front if the host is reachable beyond your network. A simple approach is host-level Caddy or Certbot proxying to `127.0.0.1:8080`. This repo does not terminate TLS itself.

Sessions live in the `yami_data` volume (`/data/sessions` in the containers). Downloaded creatives are also kept in `/data/cache`, keyed by URL, so a later upload of the same URL skips AdClarity and reuses the pHash, dHash, and thumbnail. When the disk holding that volume reaches 90%, the oldest cache entries are deleted. Postgres lives in `yami_pg`. Volumes go away with `docker compose down -v`.

Scale retrieval by running more workers:

```bash
docker compose up -d --scale worker=3
```

### Limits

| Variable | Default | Meaning |
| --- | --- | --- |
| `MAX_ASSETS` | 30000 | URLs kept from one upload |
| `MAX_SESSION_DISK_MB` | 2048 | Temporary files per session |
| `MAX_DOWNLOAD_BYTES` | 8388608 | Largest single download |
| `SESSION_TTL_HOURS` | 24 | Sliding `expires_at`, reset from the last activity |
| `PRESENCE_TIMEOUT_SECONDS` | 7200 | Inactivity before automatic deletion (120 minutes) |
| `WORKER_CONCURRENCY` | 48 | Workers that download and hash one creative before taking the next |
| `BATCH_SIZE` | 128 | Distinct URLs claimed per wakeup when the file has 3000 rows or fewer |
| `PER_HOST_CONCURRENCY` | 12 | Concurrent requests to one normal host |
| `ADCLARITY_CONCURRENCY` | 48 | Concurrent requests to an AdClarity host |
| `HASH_CONCURRENCY` | 10 | Hash threads. Kept below the download pool so CPU work does not crowd out Postgres, the API, and the tunnel |
| `HTTP_TIMEOUT_SECONDS` | 8 | How long one download may hold a worker |
| `CACHE_DISK_HIGH_WATER` | 0.90 | Delete the oldest shared-cache entries once the disk is this full |
| `PHASH_THRESHOLD` | 3 | Hamming distance treated as the same creative |
| `PHASH_LOOSE_THRESHOLD` | 3 | Looser pHash distance allowed when dHash also matches |
| `DHASH_THRESHOLD` | 10 | dHash confirmation distance |
| `OCR_ENABLED` | false | Tesseract OCR on the normalized image |
| `ADCLARITY_HOSTS` | empty | Extra hostnames treated as AdClarity |

A file with more than 3000 rows is processed in chunks: 1000 rows up to 5999, 2000 up to 11999, and 3000 after that. A brand with more than 3000 images is clustered in the same chunk sizes, then nearby chunks are merged. pHash distance 3 is the default match.

OCR is off by default because it is slow at tens of thousands of images. The image includes Tesseract, so set `OCR_ENABLED=true` and recreate the worker when you want it.

### Cleanup

- **Finish** deletes the session directory and the database rows immediately.
- A session with no activity for `PRESENCE_TIMEOUT_SECONDS` (120 minutes) is deleted. The clock starts at the last request that touches the session.
- A sweeper deletes sessions whose `expires_at` has passed, including ones abandoned mid-processing. Each touch sets `expires_at` to `SESSION_TTL_HOURS` from that activity.
- Orphan session directories older than the TTL are removed as well.
- Workers stop claiming work for a session once it is gone.

### Retrieval notes

Workers use public HTTP only: YouTube image hosts, official oEmbed for TikTok, Pinterest, and X, and one HTML fetch for Facebook and Instagram preview images. Private, loopback, and link-local addresses are rejected. A 401, 403, 429, or login wall is stored as `BLOCKED`. Nothing in this app tries to bypass that.

Direct video files are a fallback. The worker downloads at most `MAX_DOWNLOAD_BYTES`, keeps a single ffmpeg frame, and deletes the video.

## Layout

- `app/` API, retrieval, grouping, workers
- `frontend/` review UI
- `alembic/` schema migrations
- `docker/` API and Nginx images
