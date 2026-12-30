# EPG Alligator

Combine several XMLTV guide sources into one accurate guide for the
[Dispatcharr](https://github.com/Dispatcharr/Dispatcharr) channels you choose.

- **Merges sources.** Pick a priority order, or let a majority of sources decide. Without a
  majority it falls back to priority. Missing details such as episode numbers, subtitles,
  descriptions and posters are filled in from the other sources.
- **Survives outages.** Every source keeps a last good copy. When one fails, the others cover
  it, and its old data is used until it's outdated.
- **Dispatcharr integration.** Pick channels from your Dispatcharr list. Matching source
  channels are found automatically, and you can override them. Optionally, the app adds itself
  as an EPG source in Dispatcharr and links each channel to its guide.
- **Channel logos.** See every source's logo for a channel and pick one, upload your own, or
  give an address. By default a channel gets its best-ranked source's logo that's easy to see
  on a dark guide (or a light one, if you choose), and one with none is filled in from
  [iptv-org](https://github.com/iptv-org/database). Local stations can get their own logo in place
  of their network's, from [tv-logos](https://github.com/tv-logo/tv-logos). Logos show on the Guide tab and go in the
  guide only; Dispatcharr's own logos are never changed.
- **Formats you control.** Listings are sorted into content types (Games, Events, Movies, News,
  Kids, Series and more, or your own), and each type has templates for its title, subtitle,
  description and artwork, with a live preview. Sports listings get their league and teams
  parsed out, and can use [game-thumbs](https://github.com/sethwv/game-thumbs) matchup artwork.
- **Better sports listings.** ESPN's public schedules fill in "Teams TBA" games, tell live games
  from replays, and add college rankings.
- **TMDB details (optional).** With your own free API key, posters, plots, cast and ratings for
  shows and movies come from [TMDB](https://www.themoviedb.org).
- **Nothing hidden.** Click a listing to see how it was made, step by step, and fix it there. The
  Rules page explains every rule and what it changed; most can be adjusted or switched off.
- **Looks after itself.** Alerts by Discord, Telegram, email and more when a source stays down, and
  daily backups of your setup, which you can also export and import.
- **Web UI.** A first-run wizard, dashboard, channel mapping, source health, and a guide grid
  you can search. A login is optional.

To try it without a real Dispatcharr, see `dev/docker-compose.yml`. It runs the app next to a
mock Dispatcharr with sample guide data.

## Run it

```yaml
services:
  epg-alligator:
    image: ghcr.io/zwar098/epg-alligator:latest
    container_name: epg-alligator
    ports: ["8080:8080"]
    volumes: ["./config:/config"]
    environment:
      - TZ=America/New_York  # your time zone
    restart: unless-stopped
```

```sh
docker compose up -d
```

To update: `docker compose pull && docker compose up -d`.

#### Going back to an older version

The first time a new version starts, it saves a copy of the database from before the update in `config/backups`,
named after the new version and the date, such as `before-0.10.0-2027-01-15.db`. The last 3 are kept. They hold your
passwords and keys. To go back:

1. Stop the app: `docker compose down`.
2. In the `config` folder, move `epg-alligator.db`, `epg-alligator.db-wal` and `epg-alligator.db-shm` somewhere else.
   The last two aren't always there. Don't leave them behind: they belong to the database you're replacing.
3. Copy the `before-…` file from `config/backups` into `config`, and name it `epg-alligator.db`.
4. In your compose file, set the image to the older version, such as `ghcr.io/zwar098/epg-alligator:0.9.0`, and run
   `docker compose up -d`.

Changes made since the update are gone. The guide is rebuilt about a minute after the start.

Images are built for Intel/AMD (amd64) and ARM (arm64, e.g. Raspberry Pi 4/5). Tags:

- `latest`: the newest release.
- `0.10.0`, `0.10`: a specific release, if you'd rather update by hand.
- `main`: the main branch, ready for the next release.
- `dev`: work in progress, for trying changes early. It may break.

What changed in each release: [CHANGELOG.md](CHANGELOG.md).

To build it yourself instead, clone this repository and run `docker compose up -d --build`.

Open `http://<host>:8080` and follow the setup wizard. The merged guide is served at
`http://<host>:8080/epg.xml` (and `/epg.xml.gz`).

### Which user it runs as

The container starts as root only to give the files in `/config` to an ordinary user, then runs the app as that user.
That's user and group 1000, the main user on most Linux computers. For another, set `PUID` and `PGID`:

```yaml
    environment:
      - PUID=1001  # "id -u" says yours
      - PGID=1001  # "id -g"
```

- XMLTV files from another folder have to be readable by that user.
- Where the owner can't be changed and that user can't write, as on some network drives, the app stays root and says so
  in its log. `PUID=0` always keeps it root.
- Docker's own `user:` works too, if that user can write to the folder.

### Memory

What the app needs depends on how many channels you give a guide and how many listings they have. Measured with
made-up guides of about 300 listings a channel, for 7 days from two sources:

| Channels | Listings | Memory to allow |
| --- | --- | --- |
| up to 300 | 90,000 | 1 GB |
| 600 | 180,000 | 1.5 GB |
| 1,000 | 290,000 | 2 GB |

A bigger guide also takes longer to build. Channels you leave unselected don't count.

### Security

- The app has no login until you turn one on, in setup or in Settings › Login. Do that before others can
  reach it. The guide itself (`/epg.xml`) never needs a login, so Dispatcharr can read it.
- Behind a reverse proxy, pass on `X-Forwarded-Proto` (https) and `X-Forwarded-For` (so one device's wrong
  passwords don't make the others wait). nginx refuses uploads over 1 MB unless you raise its limit, for example
  `client_max_body_size 1g;`.
- Other sites can't show the app in a frame. For a dashboard that does, name it:
  `EPGALLIGATOR_FRAME_ANCESTORS=https://dash.example.com`.

If Dispatcharr runs in the same Docker network, set **This app's address, as
Dispatcharr sees it** to something like `http://epg-alligator:8080`.

## Development

```sh
# API (http://localhost:8080)
cd backend
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt pytest   # or .venv/bin/pip
EPGALLIGATOR_DATA_DIR=../config .venv/Scripts/python -m uvicorn app.main:app --reload --port 8080

# Web UI (http://localhost:5173, proxies the API)
cd frontend
npm install
npm run dev

# Tests
cd backend && .venv/Scripts/python -m pytest

# Tests of the web pages, in your own Chrome or Edge, on a throwaway copy of the app in Docker
backend/.venv/Scripts/pip install -r web-tests/requirements.txt
docker build -t epg-alligator:web-test .
backend/.venv/Scripts/python -m pytest -n 4 web-tests  # on Linux, leave out -n 4
```

See [docs/DESIGN.md](docs/DESIGN.md) for how merging works and what's planned.

## License

EPG Alligator is free software under the [GNU General Public License v3.0](LICENSE).
