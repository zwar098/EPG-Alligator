# EPG Alligator

**One accurate TV guide (EPG), made from all your guide sources and worded the way you want.**

EPG Alligator is an open-source guide builder for [Dispatcharr](https://github.com/Dispatcharr/Dispatcharr). You choose the
Dispatcharr channels, and it makes their guide in three steps:

1. **Combine.** Listings from several XMLTV guide sources become one schedule per channel. What one source is missing is
   filled in from the other sources.
2. **Enrich.** ESPN fills in missing teams and tells live games from replays, TMDB adds posters and details to shows and
   movies, and game-thumbs supplies matchup artwork for games.
3. **Format.** Templates you control decide how every title, subtitle and description reads.

The result is a single XMLTV file that's as accurate as possible, for Dispatcharr to load as an EPG source.

EPG Alligator is an independent project. It isn't made, reviewed or endorsed by the Dispatcharr team.

## Main features

### Several sources, one schedule

- When sources disagree about what's on, choose who wins: your highest-ranked source, or the listing most sources agree on
  (your ranking decides when there's no majority).
- Episode numbers, subtitles, descriptions and posters missing from the winning source are filled in from the other
  sources.
- The app keeps the last good download of every source. If a source goes down, that copy is used until it's outdated, and
  your other sources cover the channel.

### Sports checked against ESPN

Guide sources often list a game as "Teams TBA", or don't say whether it's live. EPG Alligator compares the games in your
guide with ESPN's public schedules and results. It's on from the start, and needs no ESPN account or API key.

- **Missing teams:** a "Teams TBA" listing gets its teams when exactly one ESPN game fits its league, network and time.
- **Live or replay:** games are marked Live or Repeat by when ESPN says they were played.
- **College leagues:** a college game that doesn't name its league gets it from ESPN.
- **Rankings and event names:** your title, subtitle and description templates can include college rankings
  ("#7 Wake Forest") and event names ("Big Ten Championship").

The app's **ESPN** page lists what ESPN changed in the last guide. Each of these checks can be switched off on the **Rules**
page.

### Matchup artwork from game-thumbs

Enter the address of a [game-thumbs](https://github.com/sethwv/game-thumbs) server, and supported games in your guide can use
game-thumbs matchup artwork.

- EPG Alligator works out the league and teams from each listing, and asks game-thumbs whether it knows them before using
  the artwork.
- **URL builder:** choose the artwork's shape, style, badges and more from menus, and the app writes the game-thumbs URL for
  you.
- **Your own URL:** or write the artwork URL yourself, with variables such as `{league}`, `{away_team}` and `{home_team}`.

Both show a live preview with listings from your guide, and can be set separately for games, events, replays and classics.

### Works alongside Teamarr

[Teamarr](https://github.com/Pharaoh-Labs/teamarr) creates sports channels in Dispatcharr and makes the guide for them. You can use
Teamarr and EPG Alligator with the same Dispatcharr:

- **You choose whether EPG Alligator ignores Teamarr's channels.** Two optional settings on the Channels page, under
  **Ignored channels**, let those channels keep the guide Teamarr gives them:
  - **Ignore channels Teamarr created** covers the event channels Teamarr creates. It's on by default, and you can turn it off.
  - **Also ignore channels whose guide comes from Teamarr** covers any other channel whose EPG in Dispatcharr comes from
    Teamarr. It's off by default.
- **Teamarr's guide can be one of your sources.** Add its XMLTV address on the Sources page. Team channels that are only in
  that file on game days are matched to your Dispatcharr channels when they appear.

### Titles and descriptions your way

- Every listing is sorted into a content type: Games, Events, Movies, News, Kids, Series and more, or types you add.
- Each content type has its own templates for the title, subtitle, description and artwork. A preview shows the result on
  listings from your own guide.
- **Variables:** templates mix your own words with more than 40 variables, such as the league, teams, season, episode, year
  and start time. For example, `{league_title}: {matchup}` becomes "NFL Football: Texans at Steelers". Filters can change how
  a variable reads, such as its date format or capital letters.
- **Sponsor names removed:** sponsors can be taken out of sports titles, subtitles and descriptions, so "Allstate Sugar Bowl"
  becomes "Sugar Bowl". It works for league names too: "Sky Bet Championship" becomes "EFL Championship". You can edit the
  list of sponsors or turn this off on the Rules page.

### Shows and movies from TMDB (optional)

With your own free [TMDB](https://www.themoviedb.org) API key, shows and movies get the posters, plots, cast and ratings your
guide sources left out. This product uses the TMDB API but is not endorsed or certified by TMDB.

## Also included

- **Automatic channel matching.** The app reads your channel list from Dispatcharr and finds each channel in your guide
  sources. You can change any match by hand.
- **Auto-assign (optional).** The app can automatically add its guide to Dispatcharr as an EPG source, and assign it to
  the channels you selected.
- **Channel logos.** Use a logo from any of your guide sources, upload one, or enter a web address. Logos only go in the
  guide file. The logos set in Dispatcharr aren't changed. When a guide source's logo comes from Gracenote, the app can use
  Gracenote's version made for dark or light backgrounds, whichever you prefer. Three options in Settings › Logos can find
  better or missing logos:
  - Replace outdated Gracenote logos from your guide sources with Gracenote's newest version (off by default).
  - Use [iptv-org](https://github.com/iptv-org/database) logos for channels whose guide sources have none (on by default).
  - Use local stations' own logos from [tv-logos](https://github.com/tv-logo/tv-logos) instead of their network's logo (off
    by default).
- **See how every listing was made.** Click a listing on the Guide page to see each step that shaped it, and fix it there.
  The Rules page explains every rule and what it changed. Most rules can be adjusted or switched off.
- **Alerts (optional).** Get notified by Discord, Telegram, email and more when a guide source stays down.
- **Backups (optional).** Your setup can be backed up automatically, every day or once a week at a time you choose. It's on by
  default: every day at 3:00 AM, keeping the last 7. You can also save your setup as a file yourself, to restore later or to
  move to another EPG Alligator install.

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

Then open `http://<host>:8080` in a browser, where `<host>` is the name or IP address of the computer running Docker, and
follow the steps below.

## First-time setup

Have these ready:

- The address of your Dispatcharr, such as `http://192.168.1.10:9191`.
- An API key from your user settings in Dispatcharr, or the username and password of a Dispatcharr admin account.
- The address of at least one XMLTV guide source. You can also import the XMLTV sources already set up in Dispatcharr.

Then go through the pages in this order:

1. **Setup wizard.** It opens the first time you visit the app, and has a screen for each of these:
   - *Dispatcharr:* enter the Dispatcharr address, and either the API key or the admin account's username and password.
   - *Guide window:* choose how many days the guide covers and how often it's rebuilt. The defaults suit most people.
   - *Sources:* add all your XMLTV guide sources, or import the ones already set up in Dispatcharr. Then drag the most
     reliable one to the top.
   - *Channels:* turn on the Dispatcharr channels that should get a guide. The app finds each one in your guide sources.
   - *Merging:* keep **Priority order**, and leave **Auto-assign the guide in Dispatcharr** off until step 7.
2. **Dashboard.** Wait for the first guide to build. The app downloads your guide sources, then builds the guide.
3. **Channels.** Set the sources filter to **No source** to list the channels that weren't found in any guide source. Click a
   channel's name to add, remove or reorder the sources it uses, or click its logo to choose another.
4. **Settings** (optional). For posters and details from TMDB, turn on **Fill in details from TMDB** and enter your TMDB API
   key.
5. **Formats.** Click a content type, such as Games, and edit its title, subtitle and description templates. The preview
   shows how listings in your guide will read. For matchup artwork, open **Format settings** at the top of the Formats page
   and enter the address of your game-thumbs server.
6. **Guide.** Look through the finished guide, and click a listing to see how it was made. To correct that listing or its
   show, click **Fix this listing**. To change how the app treats all listings, go to the **Rules** page.
7. **Settings › Dispatcharr.** Once you're happy with the guide, send it to Dispatcharr:
   - Under **This app's address, as Dispatcharr sees it**, enter the address Dispatcharr should load the guide from, and
     click **Check address** to confirm it leads to EPG Alligator. It's usually `http://<host>:8080`, or
     `http://epg-alligator:8080` if both run in the same Docker network.
   - Turn on **Auto-assign the guide in Dispatcharr**. After each guide build, the app adds its guide to Dispatcharr as an EPG
     source if it's missing, and assigns it to the channels you selected. Channels that already have an EPG assigned in
     Dispatcharr keep their assignment unless you also turn on **Overwrite existing assignments**. Channels can be restored
     to their previous EPG assignment by using **Put back previous guides** in the same section.
   - To do this by hand instead, leave auto-assign off, add `http://<host>:8080/epg.xml` to Dispatcharr as an XMLTV EPG
     source, and assign it to your channels there.

Click **Save** after making changes on a page. The app then rebuilds the guide by itself.

## Updating

`docker compose pull && docker compose up -d`

### Going back to an older version

The first time a new version starts, it saves a copy of the database from before the update in `config/backups`,
named after the new version and the date, such as `before-0.10.0-2027-01-15.db`. The last 3 are kept. They hold your
passwords and keys, so each is deleted after 30 days, once the new version has made a guide. You can change that, or delete
them yourself, in Settings › Backup. On Linux, only the user the app runs as (see `PUID` below) and root can open them, so you
may need `sudo` for the steps below. To go back:

1. Stop the app: `docker compose down`.
2. In the `config` folder, move `epg-alligator.db`, `epg-alligator.db-wal` and `epg-alligator.db-shm` somewhere else.
   The last two aren't always there. Don't leave them behind: they belong to the database you're replacing.
3. Copy the `before-…` file from `config/backups` into `config`, and name it `epg-alligator.db`.
4. In your compose file, set the image to the older version, such as `ghcr.io/zwar098/epg-alligator:0.9.0`, and run
   `docker compose up -d`.

Changes made since the update are gone. The guide is rebuilt about a minute after the start.

### Image versions

Images are built for Intel/AMD (amd64) and ARM (arm64, e.g. Raspberry Pi 4/5). Tags:

- `latest`: the newest release.
- `0.10.0`, `0.10`: a specific release, if you'd rather update by hand.
- `main`: the main branch, ready for the next release.
- `dev`: work in progress, for trying changes early. It may break.

What changed in each release: [CHANGELOG.md](CHANGELOG.md).

To build it yourself instead, clone this repository and run `docker compose up -d --build`.

## Good to know

### What it connects to

The app has no tracking or ads, and all of its code is in this repository. It connects to:

- **Your Dispatcharr,** to read its channels, groups and EPG sources. It only changes anything there if you turn on
  auto-assign or run it: it then adds one EPG source, assigns it to channels, and asks Dispatcharr to refresh it.
  Settings › Dispatcharr can give channels back the EPG they had before.
- **Your guide sources,** and the web addresses of the logos and artwork in them.
- **ESPN,** for schedules, results, teams and rankings.
- **Gracenote, iptv-org and GitHub,** for channel logos.
- **TMDB, game-thumbs and your alert services,** only if you set them up.

### Which user it runs as

The container starts as root only to make an ordinary user the owner of the files in `/config`, then runs the app as that
user. By default that's user and group 1000, the main user on most Linux computers. To use another, set `PUID` and `PGID`:

```yaml
    environment:
      - PUID=1001  # run "id -u" to see yours
      - PGID=1001  # run "id -g" to see yours
```

- If a guide source is an XMLTV file in a folder outside `/config`, that user has to be able to read it.
- On some network drives the owner can't be changed. If that user can't write to `/config` either, the app keeps running as
  root and says so in its log. `PUID=0` always runs it as root.
- Docker's own `user:` works too, if that user can write to the folder.

### Memory

How much memory the app needs depends on how many channels you select and how many listings they have. These were measured
with made-up guides of about 300 listings per channel, covering 7 days from two guide sources:

| Channels | Listings | Memory to allow |
| --- | --- | --- |
| up to 300 | 90,000 | 1 GB |
| 600 | 180,000 | 1.5 GB |
| 1,000 | 290,000 | 2 GB |

A bigger guide also takes longer to build. Channels you don't select don't count.

### Security

- The app has no login until you turn one on, in the setup wizard or in Settings › Login. Turn it on before you let other
  people reach the app. Exporting your setup with its passwords and keys needs it on. The guide file (`/epg.xml`) never needs a login, so Dispatcharr can read it.
- Behind a reverse proxy, pass on `X-Forwarded-Proto` (https) and `X-Forwarded-For` (so one device's wrong
  passwords don't make the others wait). nginx refuses uploads over 1 MB unless you raise its limit, for example
  `client_max_body_size 1g;`.
- Other websites can't show the app inside their own pages. To allow it for your dashboard, add its address to the
  environment: `EPGALLIGATOR_FRAME_ANCESTORS=https://dash.example.com`.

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

EPG Alligator is free, open-source software under the [GNU General Public License v3.0](LICENSE). You can use it, inspect it,
change it and share it. It comes with no warranty: you use it at your own risk.
