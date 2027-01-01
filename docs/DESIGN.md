# EPG Alligator design

(Called EPG Aggregator until December 2026. Internal ids keep the short name `epgagg`: the
guide's channel ids `epgagg.<id>`, which Dispatcharr's links depend on, the login cookie, the browser's saved
settings and the name sent to ESPN. The environment settings are `EPGALLIGATOR_…` since 0.10.0; the old
`EPGAGG_…` names still work (`config.env`), and the log says so. On first start the old database
`epg-aggregator.db` is renamed `epg-alligator.db` with its WAL files; a saved Dispatcharr guide name
still at the old default "EPG Aggregator" becomes "EPG Alligator", and auto-assign renames the
guide in Dispatcharr, found by its id; setup files from before (`"app": "epg-aggregator"`) still
import.)

The app takes guide data from several XMLTV sources and merges it into one XMLTV
guide for the Dispatcharr channels you choose. If one source goes down, the guide
keeps working from the others.

## Decisions so far

| Topic | Decision |
|---|---|
| Sources | XMLTV URLs and files (plain or gzipped), added here or imported from Dispatcharr's EPG sources (which then stay lightly linked, see below). |
| Merge modes | **Priority order**: the top-ranked source sets the schedule. **Majority vote**: wins where most sources agree, and falls back to priority order where there is no majority. |
| Per-channel ranking | Each channel has its own ordered list of source channels. The source order on the Sources page is the default; channels follow it until their order is changed by hand. |
| Guide window | Days ahead (1–21) and hours of past programmes are user settings. |
| Scope | Only the Dispatcharr channels you select get a guide. Source data is kept only for mapped channels, so cost grows with your selection, not with source size. |
| Dispatcharr auto-assign | Optional. The app adds itself to Dispatcharr as an XMLTV source (found again by its id; its address and name are kept up to date), has Dispatcharr import it, then links each selected channel. **Overwrite existing assignments** is a separate switch. |
| Web UI login | Optional single user, chosen in the first-run wizard. `/epg.xml` always stays public so Dispatcharr can read it. |
| Alerts | Optional, through [Apprise](https://github.com/caronc/apprise) (Discord, Telegram, ntfy, Pushover, email…): a source down for 6 h, guide data for the channels relying on it under 24 h, daily reminders until it recovers or is acknowledged, and recovery. All three times are settings. |
| Extra metadata | TMDB, optional and off until turned on with a key: fills what the sources leave empty (see TMDB below). |
| Sports data | ESPN's public API (no key) fills in TBA teams (and their encores) and marks replays; each can be turned off on the Rules page. |
| Sports artwork | Optional [game-thumbs](https://github.com/sethwv/game-thumbs) address; artwork templates use relative paths, as Teamarr does (see below). |
| Stack | Python 3.12 + FastAPI + SQLite + APScheduler, and a React + Vite UI, in one Docker image. |

## How data flows

```
fetch (per source schedule)
  └─ download to *.download ─ parse ─ OK? ─ replace last good copy + DB rows
                                     └─ failed? keep last good copy, mark source "error"
build (after refreshes + on an interval)
  └─ for each selected channel:
       mapped sources in rank order (stale ones only if nothing fresher)
       └─ merge engine ─ merged programmes
  └─ ESPN fills (TBA teams, replays) ─ category guesses ─ TMDB details (if on) ─ game-thumbs checks
  └─ format each programme with its content type's templates
  └─ write /config/output/epg.xml (+ .gz) atomically
  └─ store merged programmes for the Guide page
  └─ auto-assign in Dispatcharr (if on)
```

### Last good copy

A new download only replaces the cached file and database rows after it parses as
valid XMLTV. Errors, HTML error pages and empty files leave the previous data in use.
A source is **stale** once its last good copy is older than `stale_after_hours`. Stale
data is still used for a channel when none of that channel's sources has fresh data.

A failed download is tried again sooner than the source's next refresh: after 15 min, then
30 min, 1 h, 2 h and so on, never later than the regular refresh (`retry-source-<id>` jobs).
`failing_since` and `fail_count` describe the current outage and are cleared by the next good
download (or an unchanged one). Reloads from the cached copy don't count either way.

**Downloads without listings.** A download with no current or upcoming listings (channel names
only, or an old guide) is thrown away while the last copy, from the same address, still has some
(`ingest.NoListings`), and counts as a failure. Once that copy runs out the new one is used, and
the source stays failing until listings return. A source that never had listings to lose isn't
failing: an events guide may simply have nothing on.

**Interrupted downloads.** At startup, sources still marked "fetching" get their status back and
are downloaded again (`ingest.recover_interrupted`).

**Cut-off downloads.** A download that stopped partway still parses (lxml's recover mode), so
the parser checks the file ends with `</tv>` (`ParseResult.complete`), and the download checks
it got as many bytes as the server announced. A cut-off download counts as a failure:
`failing_since` and `fail_count`, the retry, and the down notification (its "Last error" says
where it was cut off: "after 1.83 GB (programmes for 9,610 of 14,629 channels)"). Which copy is
used:

- The last complete copy, while it's current: younger than `stale_after_hours`
  (`fetch_state.complete_at`, or `last_success_at` for copies from before this check). The cut-off
  download is thrown away (`ingest.CutOff`).
- Otherwise (it's older, or there has never been a complete one) the cut-off download, which has
  fresher listings: it's saved, `last_success_at` is set so it isn't stale, and
  `fetch_state.complete` is false. Downloading the same cut-off bytes again isn't "unchanged":
  it's read again and still reported.
- A cut-off gzip file can't be read at all, so the last copy stays whatever its age.

The next complete download clears all of it.

### Alerts (`backend/app/alerts.py`)

Settings → Notifications takes Apprise URLs (write-only, like the Dispatcharr API key, and shown
only as "2 URLs (Discord, ntfy)"), with **Send test**. Alerts are checked after every download
and every 15 minutes. Per outage of an enabled source:

| Alert | When |
|---|---|
| EPG source down | It has failed for `alert_down_hours` (default 6). |
| Guide running out | The selected channels that rely on it alone (no other working source) have less than `alert_guide_left_hours` (default 24) of guide data left. Needs at least 2 failures in a row, so a blip the 15-minute retry fixes stays quiet. |
| Still down | Every `alert_reminder_hours` (default 24, 0 = off) after the last alert. |
| EPG source back | It downloads again, if anything was sent about it. |

Messages name the source, how long it has been down, the last error, the channels relying on it
alone (up to 8 named) and when their guide data runs out, in the guide's time zone.
**Acknowledge** (on the Dashboard and Sources page, next to "Down for 5 h · trying again in
12 min") stops the down alert, if not sent yet, and the reminders for this outage. The guide alert
still comes, as it's news. Turning a source off ends its alerts silently. What was sent is kept on
the source (`alert`), tied to `failing_since`, so a new outage starts over. A failed send is tried
at the next check and shown in Settings. The sidebar shows a red count on Sources while any enabled
source is failing or stale.

### Skipping unchanged sources

Each source keeps `fetch_state`: the URL, the server's `ETag` / `Last-Modified`, a SHA-256
of the file, the time offset used, and `loaded_until` (the end of the guide window at the last
read). A refresh sends `If-None-Match` / `If-Modified-Since`; a `304 Not Modified` means no
download. Servers that always send the file (Teamarr generates it per request) are caught by
the hash. Either way an unchanged source is not read again, unless its time offset changed or
the guide window has moved at least 6 hours past `loaded_until` while the file has programmes
beyond it. A changed URL starts over without validators. "Refresh all" only rebuilds when at
least one source actually changed. "Force full refresh" (the ▾ beside a source's Refresh, or beside Refresh all) sends no
validators and reads the file even when its hash matches (`force=true` on both endpoints). `fetch_state.read_for` lists the channels the last read kept
programmes for. A reload after channel, mapping or ignore changes only reads a source that should
now keep a channel not in that list (or whose offset or window moved on, as above); channels
no longer wanted just have their programmes deleted, and other sources are left alone. An
unchanged download is read anyway when the last read didn't cover a channel mapped since: the
reload asked for by that mapping is skipped while the source is updating.

Reads keep listings from the last 48 hours (`LOOK_BACK_SECONDS`), whatever "Past hours to keep" is, and
builds read them too: they go through every stage up to the flags and event notes, so an episode that
aired live yesterday morning still takes New off tonight's repeat. Then the ones that ended before the
guide starts are left out of the guide, its counts and the TMDB page. A source last read before this
(`fetch_state.look_back`) is read again. How far back it really goes depends on the source's file.

### Downloading and reading

"Refresh all" downloads up to `max_parallel_downloads` sources at once (default 3, at most
10). Reading and saving take `ingest.load_lock`, one source at a time: SQLite has a single
writer and parsing is CPU and memory heavy. Auto-mapping holds the same lock, and so does a build while it reads and merges the sources (a few seconds), so it never sees a source
half saved; downloads go on meanwhile. A source asked to update while it's already updating
skips the request (`Outcome.BUSY`): no retry, no alert check, no build.

Reading (`sources/xmltv_parser.py`): a source's mapped channels are usually a tiny share of its
file, so UTF-8 files are searched as raw text, 8 MB at a time. Programme start tags give every
programme's channel and times (for the source's dates and which channels have listings); only the
programmes of wanted channels are parsed as XML. Unusual quoting falls back to a careful attribute
scan for that part of the file, and other encodings go through lxml's iterparse. Gzipped copies
stay compressed on disk and are unzipped as they're read, by a read-ahead thread (`_ReadAhead`)
that unzips the next pieces with zlib in big steps while the scanner works on the current one.

During a build, `parse_sports` remembers its answers while the leagues learned from shows and
the team index stay the same (each has a version counter), and each ESPN `Team` remembers how
well listing names matched it: a build asks the same questions about a listing many times.
The room for remembered answers follows the guide's size (`sports.make_room`); when it runs out,
only the older half is forgotten. Which league a title names is about 150 patterns, so each is
searched only when the title has one of the plain words it needs, which are read from the pattern
(`needles.py`).

A download's new channels are mapped as soon as its channel list is read (`parse_file`'s
`on_channels`; XMLTV lists channels first), so the same read keeps the new mappings' programmes.
A file that lists channels after its programmes is read a second time when that mapping made
anything. Importing sources with "unfilled" mapping does the same per source.

### The build queue (`backend/app/scheduler.py`)

Every build goes through `request_build`: saved formats and source options, Rebuild guide, the
rebuild schedule, the end of an update or reload, and the startup build. Requests within
the delay collapse into one `build-soon` job. Work that downloads, saves or reloads sources runs
inside `source_work()`; a build that comes due while any is going on waits, and runs once when
the last one finishes (the activity panel shows it queued, "waits for the source updates"). It
waits at most `BUILD_WAIT_SECONDS` (2 minutes), then builds with the copies there are, so one slow
source can't hold up the guide; a source that saves later asks for another build. Each source's
save is one transaction and builds read under `load_lock`, so a build never sees half a source.
A download itself is stopped after `ingest.DOWNLOAD_LIMIT_SECONDS` (30 minutes).

While a build runs, requests are dropped, except that one more build follows it when something
changed that it didn't see: a source saved after it read the sources (`ingest.saves()` against
the count the build noted) or settings and formats saved after it started
(`request_build(changed=True)` against `pipeline.inputs()["settings_at"]`).

The scheduler counts in UTC, since a local clock repeats an hour in autumn. APScheduler's own cron
trigger gets stuck in that hour, so `cron.py` has one that goes on past it.

The rebuild schedule (`build_cron`, `backend/app/cron.py`) is a five-part cron expression run in
the guide's time zone (default `0 * * * *`, on the hour). Cron's meaning is kept where
APScheduler's differs: days of the week count from Sunday (0 or 7) and are passed as names, and
setting both the day of the month and the day of the week is refused (cron runs when either
matches; APScheduler would need both). A schedule that runs more often than every 5 minutes is
refused, by the Settings page as it's typed and by `PUT /api/settings`; `GET /api/settings/cron`
gives the next three runs. The old "rebuild every N minutes" setting turns into the nearest
schedule when the database or a backup file is read (`settings_store.upgrade_settings`: 30 →
`*/30 * * * *`, 120 → `0 */2 * * *`). The schedule keeps to the clock rather than counting from
the last build, so with "Skip a scheduled build right after another" (`skip_build_if_recent`, on
by default) a scheduled build is skipped when one finished in the last 15 minutes (after a source
update, say) or is running.

### Progress (`backend/app/progress.py`, `GET /api/activity`)

Jobs wrap their work in `progress.track(key, label, parent=...)`; code below them calls
`progress.update(stage, done, total, unit)` without knowing which job it is in (the current
task is per thread). The web UI polls `/api/activity` (fast while anything runs or is queued)
for the sidebar indicator, the details panel, pop-up notices and page auto-refresh after a
build. Queued one-off jobs (`build-soon`, `reload-sources`) can be started early with
`POST /api/activity/run-now`, except a build waiting for source updates.

### Merge engine (`backend/app/merge/engine.py`)

Two programmes **match** when they overlap by at least `min_overlap` of the shorter
one, and their normalized titles score at least `title_similarity` (a missing title
matches anything). Two games under one title ("College Football") don't match when their teams are
certainly different (`sportsdata/othergame.py`): sources spell a game many ways, so only names the
team index knows as different teams count.

**Priority mode**
1. The top source's programmes form the timeline. Overlaps inside one source are trimmed first.
2. Each lower source fills gaps. A programme is placed only if at least half of it is
   free and the free part is at least `min_gap_fill_minutes`. It is trimmed to fit the gap.
3. Every slot is enriched field by field from the matching programme in each other
   source. A field comes from the first source in rank order that has it. The
   description can instead be the longest one. Categories are combined from all sources.
   New, Live and Premiere are set if any source sets them, or only from the top source. Live from one
   source and Repeat from another: the better source decides (Repeat if it says both).
   Sources mark a film's first showing on a channel as a premiere (TNT's first "Remember the
   Titans", from 2000), so a film keeps Premiere only when released within "Films count as new
   for" years of its showing (default 1: this year or last). Films with no year keep it.
   Reading a source: an episode number leading the description ("S25 E40 Jason Bateman; …",
   EPGenius) becomes the season and episode, and a `<date>` that's only the day a dateless
   repeat airs (EPG Guru's Gracenote listings) isn't taken as its original air date.
   After TMDB, `formatting/flags.py` adds flags the sources missed. A channel whose sources say
   little takes the subtitle, season and episode, first-aired date, and (from an airing at the
   same time) Repeat or New from another channel's listing of the same episode: matched on the
   Gracenote episode id, the title with season and episode, or the title and subtitle; not for
   sports or news. A sports show or newscast marked New whose episode already aired Live (by
   the sources' own Live flags) at least half an hour earlier loses New, without becoming a
   Repeat: sources call every airing of the day's SportsCenter New, the overnight loop of the
   midnight show included. An episode (subtitle, season and episode, or episode id) first aired before
   the day it airs is a repeat unless it's New, Live or a Premiere (a daily show's date can be
   when the show began: EPGenius dates "Sportsnet Central" 2014-10-08). A description that
   begins "From Dec. 7, 2019; …" (Gracenote's word that it's a rerun) with a date before the
   airing day makes a Repeat from that date even when the sources say New: NBC's 10 PM "Saturday
   Night Live" rerun comes numbered 2026 episode 1219, marked New and dated the day it airs. Its
   New flag goes, and the date becomes its first-aired date unless the source gives an earlier
   one (not a listing already a Repeat, Live or a Premiere). A news listing marked New is live, except taped news magazines (Nightline,
   Dateline, 20/20, …). So is one the source calls a repeat, or doesn't mark, that's on at the time in
   its title ("News at 6PM"): Gracenote dates some newscasts with the day the program began
   (`flags.news_on_time`; a channel's own clock comes from its other newscasts, `news_clock`).
   Placeholders and ads lose Repeat, and a repeat dated the day it airs takes the source's
   `<previously-shown>` date instead, or none, before TMDB is asked. Games and events the sources give no flag at all: the same title on
   another channel within 15 minutes marked Live (or New) lends it that (GSOC curling on
   Sportsnet Pacific); a game or event the source dates before the airing day is a Repeat (the
   ESPN replay check trusts such a date and leaves it alone: NFL Network's and Sportsnet 360's
   replays); a game whose teams were shown 30 minutes to 12 hours earlier is a Repeat (TSN 2's
   four airings of one NLL game a night; the first stays as it is, and the same teams the next
   day are another game of a series, and a day's play that carries on after lunch or tea isn't a repeat); and a Classic is a Repeat. These show on the Guide page as
   guesses. With "Live replaces New" (on by default) a live listing isn't also marked New in the
   guide file, and with "Premiere replaces New" (on by default) neither is a premiere. A premiere
   the guide doesn't show (its type's Premiere flag is off, or an old film's) keeps New.
4. A slot that still has no categories notes those of another source's programme in the same
   slot under a different title, when their times line up (overlapping 90% of the longer one):
   sources name the same broadcast differently ("Bath Rugby v Bristol Bears" / "PREM Rugby").
   They're kept aside (`_aligned`) and used only if the listing would otherwise land in Other
   (see "Guessing categories"), so a game that's typed already doesn't turn into a show
   because the other source calls its replay "Sports non-event".

**Majority mode**
1. Matching programmes across sources form clusters.
2. A cluster wins if at least 2 sources are in it and they make up more than half of the
   sources with data for that time.
3. A winning cluster's start and stop times are the most common ones among its members.
   Its title and episode numbers go to a vote. Ties go to the higher-ranked source.
4. Time not covered by a winner is filled with the priority procedure. That is the
   fallback to priority order.

Each merged programme records which source each field came from. The Guide page shows
this when you click a programme.

**Odd one out.** Before merging, each pair of a channel's sources is compared: the share
of the airtime both list where the titles match. The same channel scores near 100%;
two affiliates of one network score low because their local shows differ. A source that
agrees less than 40% with every other one is left out of that channel's merge, as long as
at least two of the others agree with each other (60% or more). The build lists a warning,
since the cause is usually a wrong mapping or a wrong time offset. With only two sources
nothing is dropped, because there is no telling which one is wrong.

### A listing's history (`backend/app/history.py`)

Every rule that changes a listing during a build adds a step to `Merged.steps`: the rule's id,
each changed field's value before and after, and details such as the airing a flag was borrowed
from. They're saved with the listing as `_steps` (about 3 MB for 10,000 listings) and put into
words when its details are opened, so wording can change without a build. `RULES` describes each
rule once, with the setting behind it (none: always on).

- To add a rule that changes listings, add it to `RULES` and call `history.record` with the
  listing before and after; put it in a group and explain it in `rulebook.py`, which the Rules
  page (`/api/rules`) shows, reading limits and lists from the code that uses them. `replay` runs a
  listing's steps over its merged data and must end at what the guide says; `test_history.py`
  checks that for formatting and for a whole build.
- Rules switched on the Rules page itself are in `rulebook.OFF`, with what happens without them. A
  build asks `rulebook.Choices` (`rules_off`, the limits, the taped shows). These settings are saved
  only through `PUT /api/rules`, which rebuilds the guide. Five on/off settings became switches
  there (`settings_store.NOW_RULES`); saved ones carry over at startup and from older backup files.
- League names are a table (`lists.league_rows`: the league, the user's name, whether its sport is added);
  `POST /api/rules/leagues/shows` says what each row shows as it's typed. 0.4.0 kept them as
  "league = name" text with no sport added, which `league_rows` still reads. They change only `{league_name}` and `{league_title}`; the league's code, which art, ESPN and sorting go by, stays.
- Three more lists are "this = that" lines (`formatting/lists.py`).
  Added leagues (`sports.set_added_leagues`) are looked for after the built-in ones' words and have no code;
  a listing that says one keeps it, whatever league its teams play in. Team names feed `|fullteams` and
  `espn.norm_name`, so ESPN's teams match by them (a built-in short name comes first). For the well-known
  shows only the changes are saved. `pipeline.make_formatter` puts the leagues and team names in use.
- Your fixes (`fixes.py`, setting `fixes`) are exceptions for one show, by the title its sources give
  (`title_of`), and optionally two teams or a channel. The build puts what applies into the listing's data:
  `_sort_as` (read by `classify_why`) and `_skip`. A rule in `rulebook.OFF` must check `fixes.skips` (in
  `pipeline.make`, `uses(rule, data)`), so it can be kept off a show. Fixes for two teams are looked up
  again after ESPN has named TBA teams.
- Try it (`trial.py`, `POST /api/rules/try`) runs `pipeline.make` twice, with the saved settings and the
  edited ones, and compares the listings. `make` works the guide out and `_build` saves it; with
  `trial=True` it keeps nothing for later builds and doesn't ask game-thumbs anything new (such listings
  are told as "picture may change"). Anything new in `make` that saves or changes what the whole app uses
  must respect `trial`, or be put back in `trial.run`; `test_trial.py` compares every table and file.
  `pipeline.making` makes builds and trials take turns, and `preview.reading` the Formats preview.
- Clean-ups made while a source is read (`xmltv_parser.py`) aren't in it: the original isn't kept.
- "What each source says" is read from the sources when opened, so it can be newer than the build.

### Auto-mapping (`backend/app/automap.py`)

Each selected channel is matched to one source channel per source, in three passes:

1. **Exact ids.** On every sync, the app remembers which guide entry Dispatcharr has
   assigned to the channel (its *hint*, kept even after auto-assign points the channel at
   this app). When the hint's source URL is one of ours, its tvg_id is used there. The
   hint's tvg_id and the channel's own tvg_id are then looked up in every other source.
   A hint that names a different station than the call sign in the channel's name
   ("FOX - Boston (WFXT)" assigned to WFTX) is ignored.
2. **Station ids.** Some sources (EPG Guru) write ids as `Name(NETWORK)(STATION).us`,
   such as `KGO(ABC)(KGO).us`. The channel's ids without their country (`kgo.us` gives
   "kgo"; Dispatcharr's bare numbers are skipped) and the call signs in its name are
   compared with the station in the last bracket, then with the name in front
   (`usanetwork.us` finds `USANetwork(USA).us`). So the station id picks `WBTS-CD(NBC)(WBTSCD)`
   over its SD feed and subchannels. When feeds of one channel are left, the plain one
   beats HD/SD/ALT (`ACCNetwork(ACC)` over `ACCNetwork(ACCSD)`). Two different channels by
   the same name are left alone.
3. **Names.** The search terms are the channel's name, call signs in brackets, the
   hint's name, and the names of channels found in pass 1, which turns a vague "ABC"
   into "WCVB". Bare network names ("FOX", "CW") from other sources are not used,
   because they fit every affiliate. A leading channel number of three or more digits
   ("219 FS1") is dropped from a name. Then:
   - Numbers must agree, so "Fox Sports 1" never matches "Fox Sports 2".
   - Placeholder entries (`dummy-…`) are skipped.
   - A known country (from a tvg_id suffix such as `.us`) rules out other countries' feeds. It
     comes from Dispatcharr's pick or the channel's own tvg_id, else from the ids the channel's
     exact-id hits and existing mappings have: a channel mapped to `USANetwork(USA).us` never
     gets `USANetwork(USA).ca`, even with no Dispatcharr pick (a fresh install or a restore).
   - A call sign found as a word in a name beats any whole-name match.
   - Ties are broken by how close the candidate's id is, then by the name as it's written: "BBC
     One London" over "BBC One London HD", else the copy closest in quality (a plain name takes
     HD over 4K). Two with the same name and logo are one channel listed twice. Network names
     every affiliate carries ("ABC", "FOX HD") are never settled this way. A tie that still
     can't be broken is left unmapped, because no data beats the wrong channel's data.
   - Names too short to compare ("E4", "Channel 4") must be the same, quality aside.
   - When nothing fits, a country at the end of the name is left off: "ESPN 2 AU" finds
     "ESPN2", but not another country's.

Mappings are filled in again after each source refresh and Dispatcharr sync, for
sources a channel has no mapping in yet. That covers team channels that only appear in
a source such as Teamarr on game days. Channels whose mappings were edited by hand are
left alone.

A channel nobody has ordered by hand follows the source order. Dragging sources on the Sources page
only rearranges the list there; **Save** stores it (`POST /api/sources/reorder`), re-sorts
the mappings of every such channel, and rebuilds the guide once (**Discard** drops the new order).
The Channels page says why each source was matched or not (`automap.explain`, `GET /api/channels/{id}/why`).
It's worked out when a channel is opened, with the functions that do the matching, so it covers old
matches and can't disagree; a match it wouldn't make today says so. `automap.preview` does the same for
another threshold. For logos, `Resolved.ranked` keeps what automatic chose from, and `logos.why_not` puts
it into words.

Auto-mapping (the **Run Auto-Mapping** button, and the runs after refreshes and syncs) also puts
those channels back in the source order, for mappings made before a reorder was saved.

Every page saves the same way (`SaveBar` in `ui.tsx`): edits wait on the page, and a bar along the bottom
says what changed, with **Discard** and one **Save**. Dialogs, the login and the setup wizard keep their
own buttons. On the Channels page the edits can be to several channels' sources; each is saved on its own,
and one that fails stays unsaved.

Saving a channel in the mapping editor marks it as mapped by hand (`mapping_edited`). The Channels
page shows those with a **Manual** badge and lists them alone with the "Mapped by hand" filter
(`GET /api/channels?manual=true`). The automatic runs after refreshes and syncs skip them and a
source reorder keeps their order; **Run Auto-Mapping** may still add a source they're missing, at
the end. **Back to automatic** in the editor (`POST /api/channels/{id}/automatic`) clears the mark:
the channel keeps its sources, gets any it's missing, and is put in the source order.

### Ignored channels (`backend/app/ignore.py`)

Some Dispatcharr channels already get their guide elsewhere, so the app can leave them out.
An ignored channel is hidden from the channel list, gets no guide in the output, and is
never touched by auto-assign. Its mappings are kept, so turning the option off brings it
back as it was. Two settings, on the Channels page under Ignored channels:

- **Channels Teamarr created** (on by default): Teamarr's event channels. Dispatcharr
  doesn't mark them as auto-created, but their tvg_id starts with `teamarr-` (for example
  `teamarr-event-401892843`).
- **Channels whose guide comes from Teamarr** (off by default): any channel whose Dispatcharr
  guide entry comes from an EPG source with "Teamarr" in its name, such as team channels.

The reason is stored on the channel and recomputed after each sync and build, and whenever
these settings change.

### Channel logos (`backend/app/logos.py`)

Each channel's `<icon>` in the output is its choice on the Channels page (`OutputChannel.logo`):

- **Automatic** (None, the default): its best-ranked readable logo among its mapped sources that
  are turned on (the source channels' `<icon>`s), else the best-ranked that loads, else the
  best-ranked (see "Readable logos" below).
- **A source's** (`{"kind": "source", "source_id", "xmltv_id"}`): that source channel's logo,
  whatever its address becomes (with `"twin": true`, its Gracenote version for dark backgrounds,
  while that's there). If the channel is no longer mapped to it, or it has no logo any more, the
  channel goes back to automatic and the build adds a warning.
- **An upload** (`{"kind": "upload", "file"}`): PNG, JPEG, WebP or SVG up to 2 MB, checked by its
  first bytes and kept in `/config/logos` named by a hash of its contents. `/logos/<file>` serves
  it without a login, like `epg.xml`, with a sandboxing Content-Security-Policy so an SVG can't
  run scripts. The guide links it through `public_base_url`; without that the channel falls back
  to automatic, with a warning. Uploads no channel uses are deleted when a logo is saved.
- **An address** (`url`), **one of iptv-org's** (`iptv`), or **none**.

**Filling in** (`logo_fill_iptv`, on by default): a channel left with no logo by automatic gets
iptv-org's (github.com/iptv-org/database, public domain). Its channel and logo lists (about 8 MB
and 6 MB) are downloaded again once 20 hours old, checked every 4 hours (the `iptv-logos` job), and
cut down to `/config/iptv-org/index.json`: channels that have logos and aren't closed, with up to
4 logos each (the main feed's first, then those iptv-org uses, SVG and PNG before others, wider
first; GIF and AVIF left out). A channel matches by its sources' channel ids, which are often
iptv-org's ("ESPN.us", "ESPN.us@East"), or else by its name ("US: ESPN 2 HD" → `espn2`), only
within the countries those ids name and only when the name picks out one channel.

**Readable logos.** Most players' guides are dark, and dark artwork on a see-through background
disappears there. Each logo the guide's channels could use (their sources', Gracenote twins,
iptv-org's matches, addresses picked) is checked once and again weekly by the hourly
`logo-checks` job: downloaded (up to 5 MB, with an `Accept: image/*` header) and measured with
Pillow at 200 px. It doesn't load if the server refuses it, it's missing, or it isn't an image (a
GitHub "blob" page without `?raw=true`, say). A pixel shows on a dark guide when its luma is 64+
or it's brightly coloured (a channel 120+, luma 45+); dark pixels more than 4 px from any that
show are lost, and a logo is hard to see when over 20% of it is lost. Not when the dark part is
a backdrop, though: white lettering edged by a navy box (what shows is a tenth of the logo or
more, and the ring just outside it is 60%+ the dark part) reads, and so does dark lettering on
a white box (the other way round). Black lettering beside a coloured emblem doesn't. SVGs count
as readable. Unreachable servers, and ones answering 429 or 5xx, are tried again next hour.
Wikimedia answers programs with a 403 naming its robot policy: that isn't a broken logo, so it counts
as loading, keeps what an earlier check found, and is left alone for the week.
Checks carry the measure's version (`CHECK_VERSION`), and ones from an older measure are made
again. Results go in `/config/logo-checks.json`; builds only read them, and a logo not checked yet
counts as readable, so nothing waits on a download. When the checks change the logo an
automatic channel gets, a build follows. An empty image (fewer than 16 solid pixels at 200 px,
like Gracenote's 1×1 placeholder for a retired logo) doesn't load.

**Gracenote logos.** Gracenote (`tmsimg.com`) keeps each station's logos through the years in
two series, `…_ld_…` made for dark backgrounds and `…_ll_…` for light ones, each versioned by
the last two letters (`s46594_ld_h15_aa.png`, `_ab`...). The two series are numbered on their
own: TNT Sports 4's current logo is `_ld_ad` and `_ll_ae`, and CBS's 2020 design is only
`_ll_ac`. So the `logo-checks` job looks up each Gracenote station's history (`find_history`,
once and weekly): HEAD requests for `aa`, `ab`... in both series until two in a row are
missing, keeping each version's upload date (`Last-Modified`) and leaving out placeholders
(under 1000 bytes). Histories go in `/config/gracenote-logos.json`, keyed by the station's
address with the series, version and any `?w=…` options taken out. A source's `_ll_` logo
brings its twin, the `_ld_` logo uploaded within two days of it, as a candidate ahead of it
once a check finds the twin loads; while a station's history isn't known, it has no twin.

**Newest Gracenote logos** (`logo_newest_gracenote`, off by default). Sources often give an old
version of a station's logo (TNT Sports 4's was still "BT Sport ESPN", `_ld_aa`). With the
setting on, automatic uses `newest_logos` in place of a source's Gracenote logo: the station's
newest design by upload date (its dark twin first, when it has one), then the newest made for
dark backgrounds when that's an older design (CBS: the 2020 `_ll_ac`, hard to see on dark, then
the 2018 `_ld_ab`). If none of those reads it moves on to the next source, not to older
versions. The checks measure those candidates too. Picks stay exactly as picked: the picker
lists the newest versions in the "From Gracenote and iptv-org" row, picked as an address. Turning the setting on runs
the checks a few seconds later.

**Prefer iptv-org's logos** (`logo_prefer_iptv`, off by default): for automatic, iptv-org's
matches rank after the sources' Gracenote logos (any on tmsimg.com, versioned or not, like
`GNLZZGG…`) and ahead of their others (which have no versions to tell an old one by). The
readability rules still apply.

**Local stations** (`logo_stations`, off by default; `stationlogos.py`). Sources mostly give a
local station its network's logo, and some give another city's. With the setting on, a channel with
a call sign in its name ("(WABC)", or a bare "WABC" that's in the list) ranks its station's own
logos ahead of everything: tv-logos' (github.com/tv-logo/tv-logos, whose US station files are named
by call sign), then its sources' logos whose address names the call sign. Only tv-logos' list of
files is downloaded (daily, `/config/station-logos.json`); the guide links the images, as the
project states no licence. A file of another network than the channel's is skipped (WHAM is on ABC
and The CW), and so are a station's other channels ("MeTV (WCVB)").

**Dark or light** (`logo_background`, "dark" by default): the player's guide logos are for. Checks
measure both ("dark" and "light": hard to see there); on light, a pixel shows when its luma is 191 or
less or it's brightly coloured. The setting picks which one readable logos go by, which Gracenote
twin comes first (`_ld_` or `_ll_`) and which of the newest versions. A picked twin keeps the one it
was picked for (`"twin": true` is dark, `"light"` light). The app's own logo tiles take the setting's
background, from `/api/status`.

The picker (`GET /api/channels/{id}/logos`) lists each source's logo once per image, naming every
source that has it with its rank (twins as their own entries), iptv-org's matches, what each
check found, the logo automatic would give it, and Dispatcharr's own logo for the channel.
That one is read at the channel sync (`effective_logo_id`) and fetched through
`/api/channels/{id}/dispatcharr-logo`, only to compare: the app never sets logos in Dispatcharr.
Dispatcharr's M3U and its own guide output use its channel logos, so players that go through
Dispatcharr see these only when Dispatcharr's "apply logos from EPG" option
(`auto_apply_epg_logos`) is on for this app's EPG source. Saving a logo or the fill-in setting
starts a build.

### Channel ids in the output

Every output channel is written as `epgagg.<dispatcharr channel id>`. The id stays the
same if the channel is renamed. Auto-assign uses it to find each channel's entry
after Dispatcharr imports the guide.

### Dispatcharr API used

| Purpose | Call |
|---|---|
| Auth | `X-API-Key: <key>`, or `POST /api/accounts/token/` (JWT) |
| Channels and groups | `GET /api/channels/channels/`, `GET /api/channels/groups/` |
| Channel profiles | `GET /api/channels/profiles/` (each with the ids of the channels enabled in it) |
| Register our guide; list sources to import | `GET/POST/PATCH /api/epg/sources/` |
| Import it | `POST /api/epg/import/ {id, force}`, then poll `GET /api/epg/sources/{id}/` |
| Link channels | `GET /api/epg/epgdata/`, then `POST /api/channels/channels/batch-set-epg/` |

Each channel sync stores the names of the profiles a channel is enabled in (`OutputChannel.profiles`)
for the profile filter on the Guide and Channels pages (`GET /api/guide?profile=`,
`GET /api/channels?profile=`, the names from `GET /api/channels/profiles`). With a profile chosen,
the group list (`GET /api/channels/groups?profile=`) has only groups with a channel in it, and a
chosen group that has none goes back to All groups. A Dispatcharr without profiles leaves them as
they were; the filter only shows when some channel is in a profile.

The Channels page also filters by source (`GET /api/channels?source=`): a source id lists the
channels with that source anywhere in their list, main or backup; `none` lists channels with no
source. All sources, the default, filters nothing. The filters combine, and **Turn on these 12** and **Turn
off these 12** act on all they leave, on screen or not (without filters, **Turn all on** and **Turn all off**). Turning off asks
first. Each channel's switch is `OutputChannel.selected`, and both take effect at once, unlike the rest of the page's edits.

### Importing sources from Dispatcharr (`backend/app/dispatcharr/sources.py`)

**Import from Dispatcharr** (on the Sources page and in the setup wizard) lists Dispatcharr's EPG
sources, read live. Sources that can't be imported are greyed out with the reason: this app's own
guide, sources that aren't XMLTV (Schedules Direct, dummy), uploaded files (they live in
Dispatcharr's container, where this app can't read them), and sources already added here.
Sources that are on in Dispatcharr start ticked. An imported source:

- gets Dispatcharr's name (with " (Dispatcharr)" added if the name is taken here), URL and refresh
  interval (12 h when Dispatcharr refreshes it only by hand), and goes after the existing sources
  in priority;
- is imported turned off if it's off in Dispatcharr;
- downloads right away. Then channels are mapped as chosen in the dialog: **Auto-map unfilled
  channels** (the default; fills channel/source pairs with no mapping, leaves channels mapped by
  hand alone), **Auto-map all channels** (redoes every automatic mapping in every source; picked
  mappings are kept), or **I'll map them myself**. The wizard maps later, once channels are picked.

**The light link.** An imported source remembers its Dispatcharr id and the URL Dispatcharr had
when the user last accepted it. A source added here by hand with the same URL (case and a trailing
slash ignored) is linked automatically. Every channel sync reads Dispatcharr's sources again and
compares. Nothing is ever changed on its own; the Sources page says what changed and offers:

- Dispatcharr's URL changed: **Use new URL** (switch and download it) or **Keep current**
  (quiet until Dispatcharr's URL changes again). Editing the URL here doesn't count as a change.
- Deleted in Dispatcharr: the source keeps working here, with an **Unlink** button. If it was
  re-added in Dispatcharr with the same URL, the link moves to the new id instead.
- Linked sources show **Unlink**, which makes them plain sources that aren't linked again by URL.
- Sources added in Dispatcharr since are shown in a banner with **Import…** and **Dismiss**.

## Content types and format templates (`backend/app/formatting/`)

Every merged programme goes into the **first** content type whose rules match, in this order
(`Formatter.classify_why`):

1. **Paid programming.** A category in Other's list (consumer, shopping, infomercial, paid
   programming) sends it to Other before anything else.
2. **Two sides of one league**, with no sports category or Games title match and no category
   that makes it something else (drama, news…): straight to the sports sorter, wherever the
   sports types stand.
3. **The types in the order shown on the Formats page.** The sports types are one block
   where it stands: a programme with a category of any of them, or a title matching the Games
   pattern, is sport and sorted among them (see "Sorting sports" below). Any other type
   matches when *any* of these is true:
   - one of the programme's categories is in the type's category list (not case sensitive)
   - the title matches the type's regular expression
   - "has episode information" is on and the programme has a season, episode or subtitle
4. **Other**, for the rest.

The built-in types are Games, Events, Game Replays, Event Replays, Classics, Sports Shows,
Movies, News, Kids, Series and
Other. You can add your own, reorder them (the sports types move as one block, and are saved
together even if an older saved order split them), and reset any built-in type to its
defaults. Each type keeps only the rules it uses: Games categories (they make a programme
sport, not a Game), a title pattern and the highlights length; Events categories, words and
the highlights length; the replays types none (the Repeat flag decides); Classics categories,
words, its on/off switch and its age in seasons; Sports Shows categories and words; Other its paid
programming categories; every other type categories, a title pattern and "has episode
information".

Each type has four templates (title, subtitle, description, artwork URL), switches
for what to include (episode numbers, original air date, categories, cast and crew, ratings,
artwork, and the New, Live, Premiere and Repeat flags, each on its own and shown together under
Flags; formats saved with the one old New/Live/Premiere switch get its value for those three), and an optional category that is
always added (for example "Sports", which helps Plex, Emby and Jellyfin).

The merged data and the formatted output are both stored. The guide shows the
formatted version, and clicking a programme shows both, with the type and why it was chosen
("“Postgame” in the title", "two sides: Bills and Chiefs"). The Formats preview shows the reason
on each sample too.

### Guessing categories (`guessing.py`)

Some sources (EPGenius, for one) send no categories, so their listings fell into Other: about
3,200 of them in a December guide. Where they came from: 53% were on channels only EPGenius
covers (TSN, Sportsnet, CBC, some Boston and SF stations), 38% on local stations EPG Guru - US
lists but has no programmes for (its file names 14,629 channels and schedules 3,153), and 9% had
a programme in another source at the same time under another title.

**From the description.** EPGenius ends many descriptions with Gracenote's genres and the
original air date: "… (Crime drama, Action, Thriller) - 2026-11-28". Before merging, a source's
listing without categories takes those genres (`desc_genres`: every item must look like a genre
word and one must be a known genre, so "(Part 2)", "(05.12)" or a name don't count), and one
without an air date takes the date, which tells this week's game from a classic. Of the
lowercase kinds, "(sports)", "(talk)" and "(family)" are used; "(news)" isn't, as it's on
SportsCentre and Sportsnet Central too. Either way the tags and date are cut from the
description text, and so is Sky's "(05.12)" (the day it airs).

EPGenius also runs some listings' matchup into the start of the description, with no subtitle
and nothing between: "Premier League", "Tottenham Hotspur v ArsenalBitter north London rivals …".
A listing with no subtitle and no teams in its title has that matchup moved to its subtitle
(`matchup_in_description`), when both teams are ones ESPN knows and it ends before the first
sentence does. The ESPN check, the sports sorter and the templates then see the game; without it
the listing had no teams, so no date, and its categories alone decided its type.

**Guesses**, after the merge and ESPN's fills, for listings that would still fall into Other.
The first that gets a listing out of Other is kept, so categories no type takes ("Special") don't
stop the next one:

1. **Another source's listing at the same time** (the merge's `_aligned`, above).
2. **The same title elsewhere** in the guide, typed (another source, channel or airing):
   "Family Feud" Series, "NBC Nightly News With Tom Llamas" News. "FBI - Perdition" also
   matches the show "FBI". The most common set is used if it's at least 60% of them. The
   Classics categories ("Classic sport event") aren't borrowed, since they describe one airing:
   Sky's "Premier League" replays are classics, the live game under the same title isn't.
3. **Well-known shows** the US networks air bare (`KNOWN`): game shows, soaps, talk and court
   shows, entertainment news ("Jeopardy!", "The Young and the Restless", "Extra").
4. **Sports channels**: a channel at least 85% of whose typed listings are sport (10 or more)
   gets "Sports" for the rest ("SportsCentre", "Sportsnet Central"), which the sports sorter
   then sorts as usual. Shows typed only by a generic category (series, news, talk, show,
   special, documentary, interview) don't count towards the share, and on a sports channel
   they get "Sports" too, even though a type takes them: sports networks file their studio
   shows that way ("The Herd With Colin Cowherd" Series, "SEC Now" News, "On the Fly" Series).
   Counted like that, ESPN, ESPNews, FS1, SEC and ACC Network, MLB and NHL Network, TSN,
   Sportsnet, Sky Sports and TNT Sports are at 86–100%, local network stations at 70% or less
   (mostly 15–50%). A show with a real genre stays what it is (TrueSouth, travel and cooking,
   on SEC Network). On a **news channel**, known by its name ("Sky News", Aaj Tak, CNN), listings
   without any category get "News".
5. **Sports titles** elsewhere: "sports", pregame, postgame, all access, highlights
   ("Front Office Sports Tonight", "Patriots All Access").
6. **News titles**: news, eyewitness, good morning, mornings, nightly, "at 11pm", Meet the
   Press, 60 Minutes ("NewsChannel 8 at 6PM", "KTVU Mornings on 2").

**Paid programming.** The Other type's categories (default consumer, shopping, infomercial,
paid programming; editable on the Formats page, empty turns it off) send a listing to Other
before any type is checked, and every other airing of its title gets that category too, even
one another source calls a series ("Under Eye Bags? SOLUTION!", "Ready for a safer shower?…").
Gracenote files infomercials under "Consumer".

Placeholders ("Paid Programming", "SIGN OFF", "Goal Rush is not live right now", "No live 4K
event currently scheduled") get no guess. A guessed category goes into the output like any
other, and the programme details show where it came from ("Guessed: sports channel"). In that
December guide about 390 listings were left in Other: 225 paid programming, the rest
placeholders and local shows nothing recognises.

Type lists that came with this: Kids is children, kids, family (not "animated", which is The
Simpsons too, or "educational", which is travel and how-to shows); Series takes Gracenote's
non-fiction genres (travel, cooking, how-to, nature, religious and so on), game shows, soaps
and crime dramas; News politics and bus./financial; Sports Shows "anthology" (Gracenote's
highlight packages: "Plays of the Month", "SC"; not sport on its own, as the BBC's "Top of the
Pops" is one too); Events motorcycle racing, curling, bull
riding, pro wrestling and a few more.

### Sorting sports (`sportsort.py`)

Sport is split six ways so that each gets its own templates, and team variables don't turn
up empty or wrong in a show like SportsCenter:

| Type | What | Example |
|---|---|---|
| **Games** | Two sides playing, not marked Repeat | "Texans at Steelers", "NBA Basketball" |
| **Events** | A competition without two sides, not marked Repeat | a Grand Prix, a golf round, a downhill, a UFC card |
| **Game Replays** | A Game marked Repeat, not Live or New | ESPN2's replay of last night's game |
| **Event Replays** | An Event marked Repeat, not Live or New | a re-aired qualifying session |
| **Classics** | A game or event played at least N seasons ago (2: before last season) | "All-Time Games", "PL Retro", "UFC Reloaded" |
| **Sports Shows** | Everything else about sport | SportsCenter, pre- and postgame shows, highlights |

A programme is sport when it has a category of any of the sports types, its title matches the
Games title pattern, or it names two teams of a league. It then goes, first match wins, to:

1. **Sports Shows** for a Sports Shows word in the title or subtitle ("Highlights", "Postgame",
   "Review", "Now", "Chequered Flag", "Grand Prix Sunday") or category ("Sports non-event",
   "Sports talk"), and for a documentary (`DOCUMENTARY`, by category) that isn't live. The category gives way to an Events word (some sources file ski races as
   non-events) and to two sides playing longer than the Games highlights length (Sky files the
   130-minute "Int Rugby U: AUS v NZ 2nd Test" as a non-event).
2. **Classics** for a game or event (two sides, a fight, or an Events word or category) played
   at least N seasons ago (a setting on Classics, 2 by default: before last season). The date comes from the replay check or the source. A date on
   or after the showing's own day, in Settings' time zone, is ignored (US sources often give the
   showing's own day and year), unless ESPN dated the replay (`_espn_dated`: a replay that
   evening). Then a season ("EFL 15/16", "SPFL 2017/18", "99-00") or single year in the title or subtitle, or
   "from 2016" in the description, is used. With no
   date, a Classics word ("All-Time", "Retro", "Greatest") or category. EPG Guru gives "Classic sport
   event" to any replay, this week's included, so that one also needs a description of an old game
   ("Relive …", "a classic match", "the 2019 play-off final") that names no recent year. Without one
   the listing is a replay, and is marked Repeat.
   A show's first air date never makes it a classic, nor does any date make one of a live listing.
   The source's date is set aside (`air_date_fits`) when it can't be the game's: an empty date (Dec 31,
   1969); a series' start date, for a broadcast or series with no episode named ("NFL Football", 2002);
   a date after the season or year the listing names ("MotoGP Classics | 1994: British GP", 2013); or, on
   a show of old games that names no year, one over a year old. What the listing says is used instead:
   a full date in the description ("From Sept. 17, 1996.") within the year named, else the year. The
   replay check then looks the game up too, as if the source had given no date.
3. **Events** for a fight (UFC, PFL, boxing): a card is many fights, not one matchup.
4. **Games** for two sides named, "Teams TBA", or a league's game broadcast ("NBA Basketball",
   "Live: FA Cup Football"), or just the league's name ("Premier League", "EFL Championship":
   Sky Sports 1's live matches, before the Events word "Championship"): the title is the league
   and its sport, with nothing before the league but "Live", a year or "Men's"/"Women's".
   "Always College Football" is a show.
5. **Events** for an Events word ("Grand Prix", "Qualifying", "Cup", "PGA") or category
   ("Sports event", "Golf", "Motorsports").
6. **Sports Shows** for anything left (NFL Live, Total Football).

**Length.** A Game or Event too short to be the whole thing becomes a Sports Show, with a reason
like "15 min: highlights or a condensed replay, not the whole game". The limits are settings on
the Games and Events types: Games 60 minutes or shorter (Sky's 15-minute EFL packages, TNT's
30-minute Champions League highlights, Fox's 60-minute condensed college games), Events 20 or
shorter (a 15-minute "MotoGP Rewind"); 0 turns a limit off. A listing marked Live or New is never
cut: in the guide, short highlights and condensed replays are never marked New, and the short
ones that are look like coverage joined in progress (a 30-minute NFL slot on TSN). Classics keep
their short packages ("PL Greatest" runs 15 minutes). Highlights get the Sports Shows templates,
so no team variables and no game-thumbs art.

**Replays.** A Game or Event marked Repeat and not Live or New (the source's flag, the ESPN
replay check's, or the one a first-aired date before the airing day gives) goes to Game Replays
or Event Replays instead: Games for two sides, "Teams TBA" or a league's game broadcast, Events
for the rest and for fight cards. Unflagged listings stay Games and Events: a live game whose
source sends no flags looks the same as a replay. The length check comes first, so a short
replay is still highlights. A classic stays a Classic whatever its flags. **Classics can be
switched off** (on the Classics type): then what would be a classic goes to Game Replays or
Event Replays, flagged or not, with "Classics is off" in its reason. Formats saved before the
replays types existed get them as copies of the user's Games and Events (templates, artwork
and options), not the built-in defaults.

Words are whole words or phrases, not case sensitive, and count outside the team names
("North Carolina Central" is a team, not a show). Each type's word list is on the Formats page,
filled with the built-in list; Reset to default restores it.

"Last season" follows the league. Leagues playing within a calendar year (MLB, MLS, WNBA, CFL,
and events with no league) count seasons by year; the rest (NFL, NBA, NHL, college, European
soccer) by seasons starting in July. In December 2026 the NFL season is 2026, so a 2025 game
is a Game (or a Game Replay) and a 2024 game a Classic; with Classics' age at 3, a 2024 game is
still a Game, and a 2023 game a Classic.

Sports Shows get no team variables (`home_team`, `away_team`, `team1`, `team2`, `matchup`
are empty), and no game-thumbs artwork by default. Classics add "(Played Nov 4, 2001)" to the
description by default, from the `{played}` variable: the same date the sorting uses, so a replay
the source dates to its own showing gets no note. This year shows only when the title says it
("Games of the Year | 2026: Cubs at White Sox" gives "2026"), since sources fill in the showing's
year.

Some sources give a rerun the day of its previous showing as its original air date ("Games of the
Year", shown at 8 PM dated April 4, then at midnight dated the day before). Before the listings
are sorted, the build (`flags.previous_showings`) looks at each programme shown more than once
(same title, episode and description: last year's "Wisla: Men's HS134" is a different one): a date
that is the day of an earlier showing that isn't live and doesn't give that date itself is that
showing's. The listing then takes the earliest date another showing gives (`_played`), or none.
A show of old games whose dates are mostly its episodes' ("Darts Gold") has none of them used.

Saved formats from before the split keep their Sports settings as Games, and the three new types are added right after it.

### Template syntax

| Syntax | Meaning |
|---|---|
| `{title}` | insert a value |
| `{title\|upper}` | apply filters left to right |
| `{sub_title\|\|matchup}` | the first value that is not empty |
| `[{se} · ]{sub_title}` | text in `[ ]` is dropped when a value directly inside it is empty |
| `\{ \} \[ \] \` | literal characters |

Variables, listed under these headers on the Formats page (`VARIABLE_GROUPS`):

- **The programme**: `title`, `sub_title`, `desc`, `category`, `categories`, `type`,
  `age_rating` (TV-14, PG-13), `star_rating`, `tmdb_rating` (empty without a TMDB match).
- **Episode and dates**: `season`, `episode`, `season_episode` (S01E05; `se` for short), `year`,
  `original_air_date`.
- **Flags**: `new`, `live`, `premiere`, `repeat`.
- **Time**: `start`, `stop`, `duration`.
- **Sports** (sports types, and types with a sports category): `sport` (Football, Soccer,
  Tennis: from the league, else the first sport the categories or the title name), `league`,
  `league_name`, `league_title`, `away_team`, `home_team`, `matchup`, `event_note`,
  `broadcast_note`, `played`.
  `league_title` (`league_sport` in 0.4.0; saved formats are renamed) is the league as US guides title games: "College Football",
  "Women's College Basketball" (college leagues: "College" and the sport; men's events don't
  say so), "NFL Football", "English Premier League Soccer"; just the league's name when it already says
  the sport ("Boxing") or is a fight promotion ("UFC"); a tournament's name and year (see
  International football below); empty with no league, so
  `{league_title||title}` falls back to the listing's title. Sports Shows leave the teams and
  `matchup` empty.
- **Artwork**: `icon`, `poster`, `backdrop`, `still` (TMDB) and `thumb_path`. They're URLs, so
  only the Artwork URL takes them: players show the title, subtitle and description as text,
  and a programme's only picture is its `<icon>`.

`sport` and `league_title` follow Formats › Format settings › Soccer or football: **US
names** (default) says "Soccer" everywhere; **Local names** says
"Football" for a soccer league outside the US and Canada and for competitions with no single
home country (Champions League, World Cup, internationals), so "English Premier League Football" but
still "MLS Soccer". Every other sport reads the same either way, and a listing with no league
keeps "Soccer".

`matchup` follows Formats › Format settings: by default as the listing writes it
("Lakers at Celtics", "Arsenal v Chelsea", "UConn vs. Illinois"; "@" becomes "at"), or one
style per sport (home first with "v" for soccer, rugby and cricket, "Away at Home" otherwise).
With Sport naming set to where the league plays, one style per sport follows the league's
country too: leagues of the US and Canada (MLS, NWSL, college soccer, Major League Cricket) go
"Away at Home" ("LAFC at Galaxy"), the rest as above.

`event_note` is what the game is ("Sun Belt Championship", "World Series, Game 7", "2nd
Test") and `broadcast_note` which broadcast it is ("Prime Vision Alt Cast", "SkyCast",
"Spanish"). Listings write them around the matchup: "SkyCast - SEC Championship: Texas vs.
Georgia" gives both, "New Zealand v India, 2nd Test" the first. A part of the lead-in (or tail)
is a broadcast note when it names an alternate feed (Alt Cast, any "-cast" like ManningCast,
Megacast, Simulcast, Prime Vision, Command Center, Field Pass, Film Room, MNF Playbook, Peyton and Eli, Funday
Football, multiview, radio commentary, ASL, en Español, a bare "Spanish", or whose it is, "Rangers
Broadcast"), and an event note when it says championship, bowl, cup, final, round, leg, game N,
playoffs, tournament, classic, series, derby, a numbered Test or ODI and the like, beyond the
league's own name: "Big Ten Championship" is a note, "United Rugby Championship" and "FA Cup" are
leagues. Lead-ins naming only a league, season or show ("NFL Football", "EFL 26/27", "TSN Raptors
in 30") are neither. A broadcast note after the teams ("Bills at Giants - ManningCast") isn't
taken into the team's name. A part naming both with nothing between is split when the rest
names the game: "SkyCast+ CFP First Round" gives "SkyCast+" and "CFP First Round" ("CFP First
Round ManningCast" too), while "Peyton and Eli ManningCast" stays one broadcast note. The note
is the most words at the end that name the game without a broadcast's own "with ..." or "...
Show": "Field Pass with The Pat McAfee Show CFP First Round" gives "Field Pass with The Pat
McAfee Show" and "CFP First Round". A game's
broadcast note doesn't count for the Sports Shows words either: "Command Center: Indiana at
BYU" is a game, not a show for its "center". A title over the teams can name the broadcast too
("Live: Radio Commentary"), but not "The Film Room", which is a show.

A title over a subtitle of just the teams can say what the game is: "2026 MLS Cup" over "New
England Revolution at Vancouver Whitecaps FC" (`SportsInfo.title_note`), by the same rule, less
a sport's name at its end ("Italian Super Cup Soccer"). Fight promotions ("ONE Championship
Mixed Martial Arts") aren't notes, nor are titles of a league the app doesn't know (the guide
shows those titles whole already). It's the last the listing gives, after the description's.
A league's game with no teams listed yet takes both notes from its subtitle ("Saudi Super Cup
Soccer" over "Final", "NBA G League Basketball" over "Winter Showcase Cup: Teams TBA").
A note starting with the year it airs loses it: "MLS Cup" in 2026, while a classic's "2001
World Series, Game 7" keeps its.

When the title and subtitle give no event note, a game's description can: its first sentence,
when that is short (up to 8 words), in title case and names the game by the same rule ("Last
16.", "Second Round.", "The 113th Grey Cup Championship. From Nov. 15, 2026." gives "113th Grey
Cup Championship"). Prose ("Local and regional news."), venues and dates ("From Lumen Field in
Seattle.") and highlights ("Highlights from the Big Ten Championship.") don't count.

ESPN has a note for the games it covers ("Big Ten Championship", "NBA Cup - Quarterfinals",
"ALCS", "1st Leg"; `sportsdata/notes.py`). The build keeps it as `_espn_note`, only when a
format uses `{event_note}`: from the ESPN game a TBA listing was filled from, a replay was dated
from or a live listing was matched to, else the game with the listing's teams on ESPN's scoreboard starting during the listing or
up to four hours before it. The Rules page (Event note chosen) picks which comes
first: **the listing, ESPN fills gaps** (default) or **ESPN, the listing fills gaps**.

The same game on other channels: a game's listing that gives no event note takes the one
another listing of the same game gives (Games and Game Replays with the same league and teams,
starting within 15 minutes; `Formatter.share_notes`), kept by the build as `_shared_note` and
counted as the listing's own. The main broadcast's note (a listing with no broadcast note) comes
first. So ESPNews's "Command Center: Indiana at BYU" gets ESPN's "CFP First Round", ahead of
ESPN's own note for the game; a listing's own words are never replaced.

Notes are tidied (`formatting/notetext.py`), each part between " - " (or note between "; ") on
its own. Results never show: ESPN adds them once a game is played ("Liverpool win 6-5 on
penalties", "2nd Leg - Aston Villa advance 1-0 on aggregate" becomes "2nd Leg"). Neither do
scheduling memos ("Flex Game: 1/9 or 1/10", "Makeup from July 18", "May be played on Dec. 9",
"Rain"), bare numbers ("109") or venue bits ("AT TOKYO"). All-capitals notes are tidied
("WORLD SERIES" to "World Series", "ALCS" stays). College Football Playoff rounds are shortened,
since the title says College Football already: "College Football Playoff First Round Game"
becomes "CFP First Round", "College Football Playoff Quarterfinal at the Rose Bowl" "CFP
Quarterfinal at the Rose Bowl".

Sponsors: with the rule Sponsor names dropped on (default), `event_note` loses its title sponsor,
and so do the finished title, subtitle and description of every listing of a sports type (Games,
Events, both Replays, Classics, Sports Shows), whatever variables made them. Other listings keep
their text: some brands are names there ("Jimmy Kimmel Live!"). Game-thumbs URLs and badges are
left alone. (This was the `|nosponsor` filter; saved templates lose it when formats load.)

- "presented by / powered by / sponsored by / hosted by …" is cut ("… Championship Presented by
  AT&T"). In other text only right after an event's name ("the Rose Bowl Game presented by
  Prudential"), so "a show hosted by Rich Eisen" stays.
- Sponsored league and event names become their own: "Sky Bet Championship" to "EFL
  Championship", "Carabao Cup" to "EFL Cup", "Gallagher Premiership" to "Premiership Rugby",
  "Cricket Celebration Bowl" to "Celebration Bowl".
- A list of brands (bowl and college-event sponsors, Sky Bet, Gallagher, Betfred, Guinness…) is
  taken off the front of a name: "Edward Jones Big 12 Championship", "Allstate Sugar Bowl",
  "AutoZone Liberty Bowl". Brands are matched as written and only before a capitalised word that
  isn't generic, so a name that is only its sponsor stays ("ReliaQuest Bowl", "Bad Boy Mowers
  Series"), as do venues ("Capital One Arena", "Emirates Stadium") and the sport ("Cricket World
  Cup").

The Rules page (Sponsor names dropped) shows both lists: brands ("Allstate") as tags and, in a list of their own, replacements
("Sky Bet Championship = EFL Championship", case ignored) as rows of two boxes. It starts as the built-in
lists (`notetext.default_lines`). Only the user's changes are saved, as `sponsor_changes`
(`{"removed": [...], "added": [...]}`; the API reads and writes the list as text, one entry
per line, as `sponsors_to_drop`), so entries added to the built-in lists later reach the user unless they
removed them. Before any change is saved, the old comma-separated "Your own sponsors"
(`own_sponsors`) are the additions. Reset to default puts the built-in lists back.

These lists, and the categories and words on the Formats page, share one editor
(`components/EntryList.tsx`). It works on the entries as lines of text and knows the
built-in list for "Reset to default", and to put a built-in entry added again back in its old place.
A row's name is changed once the row is left, as it decides where the row goes; a renamed built-in
entry is saved as one removed and one added. Entries are shown alphabetically, except added leagues,
where the first that fits is used.

Renamed variables: saved templates holding `rating`, `team1` or `team2` get `age_rating`,
`away_team` and `home_team`; the old Series and Kids default `[{se} · ]{sub_title}` becomes
`[{season_episode} · ]{sub_title}` (a template of the user's own keeps `{se}`, which still works).
`channel` and `channel_number` are gone: players show the channel beside every programme.

Filters: `lower`, `upper`, `title`, `pascal`, `slug`, `url` / `urlencode`, `pad:N`,
`date:FORMAT`, `time:FORMAT`, `truncate:N`, `trim`, `fullteams`, `default:text`. Dates
and times use the time zone set in Settings. `date` reads YYYY-MM-DD dates, times, and `{played}`'s
"Oct 4, 2026"; anything else (a year, "2015/16") is left as it is. In a game-thumbs badge, commas
in a variable's value are dropped, since commas separate badges: `{played}@br` is one badge.
A badge whose text comes out empty (or just "#") is left out, so `#{away_rank}@tl,#{home_rank}@tr`
shows only the ranked team's badge.

`|fullteams` (`formatting/teamnames.py`) gives a game's two teams their full names wherever they
appear in the text: `{matchup|fullteams}` turns "Nott'm Forest v Brighton" into "Nottingham Forest
v Brighton & Hove Albion". Names come first from the Rules page's Team names ("Plymouth P. =
Plymouth Parkway", for rugby, cricket and non-league clubs), then from ESPN's team
lists (`teamindex.full_name_in`). ESPN's club tags (FC, AFC, SC, …) are dropped unless they're
part of how the club is known (`teamnames.club_name`): "Adelaide United FC" and "AFC Bournemouth"
become "Adelaide United" and "Bournemouth", but an MLS, NWSL or A-League club named for its city
alone keeps its tag ("Sydney FC", "FC Dallas"), as do the clubs in `KEEP_TAG` (AFC Wimbledon,
Paris FC, AC Milan, New York City FC, San Diego FC). The lookup stays in the
listing's league, or for a cup (or a club no longer in that league, as in Sky's "PL Greatest"
retro games) any league of its sport, so "Spurs" in a Premier League game is
Tottenham Hotspur; a name with initials ("W. Bremen") matches the one team there whose words it
abbreviates. A name it doesn't know, or one that fits more than one team, stays as it is, and a
full name already in the text isn't expanded again.

Templates are checked when you save, and unknown variables or filters are rejected.
The Formats page shows a live preview against upcoming programmes, plus the values
of every variable for each sample.

Classifying the upcoming programmes (up to 4,000 in the next two days) is most of a preview's
work, and it's the same for every content type, so `preview.py` remembers it per draft: the
formats, the settings the formatter reads, and the channels' names and ignored state. Up to four
drafts are kept, each for ten minutes or until the next build saves a new guide. After every build
the saved formats are classified straight away (`warm`), so opening the page doesn't wait for it.
Picking a type then only formats that type's samples. The page asks at once when it opens or a
type is picked, and waits for a pause only while you type. It also remembers the answers it got
until the next build, so going back to a type you've already viewed with the same draft shows it
straight away.

The Formats page edits one draft: the type order, and every type's rules, templates and
artwork. One **Save** sends it all and the guide rebuilds once. **Discard** drops every
unsaved edit. A dot marks each type with unsaved edits, and leaving the page (a link in the app,
or closing or reloading the tab) with unsaved changes asks first.

Every edit checks the whole draft (`POST /api/formats/check`, `format_problems`: each problem with
its type and field, no programmes read). Any problem in any type greys out Save and turns that
type's dot red. The type you're viewing shows its problems by its preview (artwork ones in the
builder); problems in other types are listed at the top of the page, each with a link to its type.

### Sports parsing (`sports.py`)

Until sports data providers exist, league and teams are read from the listing itself:

- **League:** found by keywords in the title, subtitle and categories (NFL, NBA,
  "College Football", "Premier League", and so on) and mapped to its game-thumbs code
  (`nfl`, `ncaaf`, `epl`, …).
- **Teams:** "A at B" and "A @ B" mean A is the away team. "A vs B" and "A v B" are
  read home team first, the usual convention in soccer listings. The parser looks at
  the subtitle first, then the part of the title after a colon, then the whole title.
  It drops rankings ("No. 3"), parenthesized notes, and trailing "- Game 3".
  It also drops which match it was ("England - 5th T20", "NZ 2nd Test"), the season of an
  old game ("Man Utd 2009/10", "QPR '12"; "Schalke 04" keeps its number), and a lead-in with
  no separator ("Live FA Cup Barrow", "EFL 15/16:AFC Wimbledon").
- **Not games:** a side naming an event or venue ("WPT World Championship at Wynn Las Vegas":
  championship, tournament, open, casino, speedway, …) means the listing isn't a game.
- **World Cups:** FIFA's U-17, U-20, Club and Women's World Cups get their own art codes (ESPN
  league ids, which game-thumbs accepts). Other sports' World Cups (Alpine skiing, biathlon,
  cyclo-cross, …) get no code instead of the FIFA one, whether the sport comes before or after
  "World Cup" ("IBU World Cup Biathlon"), unless the listing says FIFA.
- **International football** (`TOURNAMENTS` in `sports.py`): the national-team tournaments (the
  World Cups, Euros, Nations Leagues, Gold Cups, CONCACAF W Championship, Copa América, AFCON,
  Asian Cups, Olympic football, invitationals like the SheBelieves and Arnold Clark Cups) and the
  Club World Cup. Leagues proper (Champions, Europa and Conference League) and friendlies aren't
  tournaments.
  - `{league_title}` is our name for the tournament and the year the listing gives, with no
    sport: "2026 CONCACAF W Championship" from "2026 CONCACAF W Championship" or "CONCACAF W
    Championship 2026". The year goes after for the Euros, as UEFA names them ("UEFA Euro
    2028"); a season stays one ("2024-25 CONCACAF Nations League"); no year in the listing, none
    said. `{league_name}` is the name alone.
  - Qualifiers ("qualif…", "WCQ") add "Qualifying" ("2026 FIFA World Cup Qualifying") and use
    the qualifiers' league: `uefa.euroq`, `caf.nations_qual`, `afc.cupq`,
    `concacaf.nations.league_qual`, and for the World Cups the confederation's
    (`fifa.worldq.concacaf`) when the listing names it.
  - Art: the tournament's league (ESPN ids, which game-thumbs and ESPN both know: `uefa.euro`,
    `concacaf.womens.championship`, …), with flags (`country`) for a national team its list
    lacks; tournaments game-thumbs doesn't have (Arnold Clark Cup, Finalissima, the women's
    Nations League, qualifiers without a confederation) get flags. National teams are named as
    their country ("Jamaica").
  - Friendlies: "International Friendly", or "Women's International Friendly", with flags.
  - Australia and India: AFL (`afl`), NRL (`nrl`), NBL (`nbl`) and Indian Super League (`ind.1`) have art and ESPN;
    AFLW, NRLW, State of Origin, WNBL, Super Netball, I-League, Pro Kabaddi League and the Women's Premier League
    (cricket) are names only. In the Australian ones, a round run into the first team ("R10 Cowboys v Eels", "1994 GF
    West Coast v Geelong") becomes the game's note, and the AFL's short names ("STK v WC") are spelled out. A "; show"
    after a matchup isn't part of the team, in any league. ESPN and game-thumbs know NRL clubs by nickname only, and
    game-thumbs shows the Broncos for any full name, so it's asked for the nickname (`espn.nrl_club`).
    ESPN numbers AFL and NRL rounds, so a repeat that names one ("AFL - Round 7 BRI v ADE") is dated by that game,
    or not at all.
- **League from the teams** (`sportsdata/teamindex.py`): when the listing doesn't name a league
  ("Boston Bruins vs. Florida Panthers", "All-Time Games | 1998: Minnesota Twins at New York
  Yankees", "Sydney FC v Melbourne Victory"), it is the one league that has both teams. The
  index is built from ESPN's team lists (NFL, CFL, UFL, NBA, WNBA, NHL, MLB, MLS, NWSL, A-League,
  English leagues 1 to 4, Scottish Premiership, La Liga, Bundesliga, Serie A, Ligue 1, Eredivisie, Indian
  Super League, AFL, and Australia's NBL by full names only, as its nicknames are the NBA's; not the NRL),
  kept in `DATA_DIR/team_index.json` and refreshed by a build once a week. Safeguards:
  - Full names, nicknames and soccer short names count; a city alone doesn't ("Washington at
    Indiana" may be a college game). Cups and European competitions aren't indexed, so "Real
    Madrid vs. Bayern Munich" gets no league.
  - A pair two leagues share ("Giants vs. Cardinals": NFL and MLB) needs a category naming the
    sport. A category of another sport ("Rugby" for "Bulls v Kings") rules the leagues out.
  - Without a sports category, both teams must be named in full, and a category like Movie or
    News rules it out ("Jets vs. Sharks" may be West Side Story).
  - Such a listing (or one with a league and two teams, like "PL: Spurs v Arsenal") gets the
    sports formats even without a sports category, so it gets game-thumbs art.
- **League from the show** (`learn_show_leagues`): each build learns the league of every show
  whose game listings name it, or tell it from full team names: at least 2 of them, and at least
  80% of those with a league. The show is the title, or the title's lead-in when the matchup is in
  it ("All-Time Games - 2004 ALCS Game 5: Yankees at Red Sox" is "All-Time Games"). Its other
  listings then get that league when nothing else gives one ("All-Time Games | 2002 World
  Series, Game 7: Giants at Angels", category "Series"), provided both teams are known teams of
  that sport and at least one plays in that league (a team since relegated still counts:
  "Prem Classics: Man United v Leicester"). Categories like News or Movie rule it out.
- **College games without "college"** (`sportsdata/college.py`): "Drake at Michigan State" with
  no category or league word. College names can't go in the team index (pro cities, and the same
  schools play several sports), so during the ESPN step a game listing with no league is checked
  against ESPN's college scoreboards (men's and women's basketball, FBS/FCS football, men's
  hockey; only the sports its categories name, if any). When exactly one has those teams playing
  within a day of the listing, that's its league (kept as `_league` on the listing): it gets the
  Sports format and art, and goes on to the TBA and replay checks. "Army-Navy Express | 2012: Army
  vs. Navy" (a series) stays a series: ESPN has no game then.
- **Slash matchups:** "PL Greatest: Chelsea/Man Utd 1999" reads home team first, like "v", but
  only when both sides are teams in the index (with Sky's short forms: "Leics", "WHU", "L'pool"),
  since slashes are also in names ("Bodø/Glimt") and seasons ("15/16").

Replays treat archive shows ("PL Retro", "FA Cup Classics", "Darts Gold", "Games of the Year")
that don't say which season as repeats with no date, since the teams' latest meeting isn't the
game shown. One naming the current year ("Games of the Year | 2026") is read as that season.
Calendar-year leagues look back on this year's season before last year's (in December ESPN's
current MLB season is already next year's). Games ESPN lists twice (the 2001 World Series has
Games 4 and 5 twice) are counted once.

College teams are named as ESPN names the school (`espn.with_school_names`, used for the
formatter's team variables and the game-thumbs checks): "Texas-San Antonio" is "UTSA",
"Alabama-Birmingham" "UAB", "Southern Illinois-Edwardsville" "SIU Edwardsville". Only when exactly
one of the league's teams fits, and never a longer name than the listing's ("Pitt" stays Pitt).
Descriptions and the source's own text are left as they are.

### Game-thumbs

Set the **game-thumbs address** once on the Formats page, in the box at the top (Format settings); it applies to every format. Everything in that box is a setting (`STYLE_KEYS` in
`api/formats.py`), saved and previewed with the formats.

Each of the five types below has a switch, **Use game-thumbs** (`thumbs` on the type). Off, neither its URL
builder nor its Artwork URL is used or checked, game-thumbs isn't asked about its listings, and they get
their source's artwork (if "Use the source's artwork" is on). The setup is kept. Formats saved before the
switch are off when they had neither a setup nor a template.

Games, Events, Game Replays, Event Replays and Classics build their artwork with a **URL builder** on the Formats page
(`formatting/artwork.py`), one per type, instead of an Artwork URL template:

- **Automatic league and teams** (on by default) uses `{thumb_path}`. Off, League, Team 1 and
  Team 2 are typed: plain text (`nfl`, `ncaa/basketball`) or variables (`{league}`,
  `{away_team}`, `{home_team}`), encoded for the URL. Empty teams give the league's picture;
  no league gives no game-thumbs URL.
- **Image**: thumb, cover or logo, and game-thumbs' options for it: aspect (thumb, cover),
  style, league logo, teams shown as logos or names (`mode`), fallback, badge (a template),
  and size, trim and light/dark for logos. An option left on Default is left out of the URL,
  so game-thumbs' own default applies; options another image doesn't take are dropped.
- A preview runs the whole draft (this artwork and any unsaved rules and templates) on up to 30
  upcoming listings of the type, one at a time: pick one to see its URL and the image
  game-thumbs returns, loaded by the browser as players load it.
- Artwork is part of the Formats page's one draft and is saved by the page's **Save**.
  The builder's **Reset** puts back that type's last saved artwork. The guide preview pane shows
  artwork as saved, so editing the builder loads no images there; a note says so while the
  type's artwork has unsaved changes.
- **Write my own** turns the builder off (`art` null) for an Artwork URL template, which may
  hold a relative path.
- The default setup makes `[{thumb_path}/thumb.png?logo=true&fallback=true]`, the template
  these types had before the builder. Saved formats with that template (or the older
  `{league}/{away_team|url}/{home_team|url}/…`) get the default setup; any other template of
  the user's own is kept, with the builder off.

- game-thumbs is asked about a type's teams only when its artwork goes by the answers (`checks_thumbs`):
  Automatic is on, or its own Artwork URL uses `{thumb_path}`.
- `{thumb_path}` is `league/team/team` for a matchup, the teams in the order `{matchup}` names
  them, since game-thumbs puts the first on the left: "Drake at Michigan State" has Drake on the
  left, "Texas vs. Georgia" and "Arsenal v Chelsea" the home team (`SportsInfo.home_named_first`,
  following Formats › Format settings). Checked with game-thumbs (below), or
  just `league` (the league's own picture, such as the NCAA volleyball badge) when the teams
  aren't known yet ("Teams TBA"), or when game-thumbs would show a wrong team.
- A programme with neither gets no game-thumbs URL. With "Use the source's artwork" on, it
  falls back to the sources' poster.
- Relative paths get the address put in front. Absolute URLs pass through unchanged.
  With no address set, relative paths are skipped.
- The address goes into the guide as-is, so it must be reachable from your players,
  not just from this container.

game-thumbs finds teams only in the league the URL names (and that league's feeders), so
`{league}` must be right:

- **"EFL"** (Sky: "Live EFL: Sheff Utd v West Ham Utd") doesn't say the division. It's the
  one both teams play in now, by the team index; otherwise (a cup tie, an old game, an unknown
  team) `epl`, whose feeders (Championship, League One, League Two, National League)
  game-thumbs also searches. Sky's short forms ("Utd", "Preston NE", "B'ham") are matched;
  game-thumbs reads them too.
- **International games** of sports game-thumbs has no league for (cricket, rugby's Nations
  Championship, lacrosse, football tournaments it lacks) get flags from its `country` league, only when both sides are
  countries (`countries.py`): game-thumbs matches loosely ("SA" comes out as Saudi Arabia,
  "Kent" as Kentucky). Cricket's short forms ("SA V BAN") become country names.
- **Super cups** are competitions of their own, ahead of their leagues: the Italian Super Cup
  (`ita.super_cup`, also "Supercoppa"), Spanish Super Cup (`esp.super_cup`, "Supercopa") and
  Saudi Super Cup (`ksa.super_cup`). Their teams all play in one league, so without these
  "Italian Super Cup Soccer: Internazionale vs. Lazio" was a Serie A game. ESPN has the first
  two; art falls back to the league's teams (`thumbs.CUPS`), as Copa del Rey's does to La Liga's.
- Also mapped: the Scottish divisions (`sch`, `sl1`, `sl2`), the Saudi Pro League (`ksa.1`),
  franchise cricket (`ipl`, `bbl`, `psl`, `sa20`, `cpl`, `t20blast`, `mlc`) and college
  soccer, water polo, lacrosse, softball, field hockey and women's hockey.
- No art: Premiership Rugby (game-thumbs lists `epr`, but it isn't built into every
  instance), darts, poker, high school and TGL.

**Checking with game-thumbs** (`backend/app/sportsdata/thumbs.py`). game-thumbs matches names
loosely and finds teams only in the URL's league: "Man United" comes out as Carlisle United,
and in December its FA Cup list holds only this season's entrants so far, so "FA Cup Classics -
2008: Man United vs. Arsenal" showed Carlisle and a blank. Each build (after ESPN's fills) asks
game-thumbs who every matchup team resolves to (`/{league}/{team}/raw`) and whether each league
has its own picture (`/{league}/thumb.png`); answers are kept in `gamethumbs_check.json` (right
ones a week, others a day). For each matchup the formatter then tries, until both teams resolve
to themselves: the listing's names, the team index's full names ("Manchester United"; "Ohio
St" as "Ohio State"), a college's full name from ESPN's team list for its league when exactly
one school fits (game-thumbs takes "Georgia Southern" for the Southern Jaguars, but finds
"Georgia Southern Eagles"; the team index leaves colleges out, since their short names can't
tell a league; a school listed with a "State" ESPN leaves out is looked for without it when no
team in the list has the name with it: "Grambling State" is "Grambling Tigers", and
"Appalachian State" is ESPN's "App State Mountaineers" by an alias), in the United Rugby
Championship, whose listings put sponsors in team names, each distinctive word of the name
("DHL Stormers" as "Stormers", "Zebre Parma" as "Zebre": game-thumbs takes the sponsored names
for Benetton), then the teams' own league (one both play in now; for an English cup the
Premier League, which also searches the divisions below). A team game-thumbs only can't find
keeps the matchup (a grey placeholder on that side); initials count ("C. Palace" is Crystal
Palace, "V. Plzen" Viktoria Plzeň); one it would show as another team gets
the league's picture instead. Without answers (no address, game-thumbs down, the Formats
preview before a first build) the listing's names are used. The first build with checks takes
about a minute longer; later ones only ask about new teams.

game-thumbs looks a college name its ESPN list lacks up in NCAA.com's list, which matches loosely
and repeats the asked name as its own ("Texas-San Antonio" came back so, with Texas's logo). Such
answers (`providerId` "ncaa") are judged by the school they matched (`metadata.schoolSlug`), so
the build goes on to ESPN's full name ("UTSA Roadrunners"). The saved answers carry a version;
older ones are asked again.

### ESPN (`backend/app/sportsdata/`)

ESPN's site API is unofficial: no key and no guarantees, so every lookup fails soft (no data
means the listing is left as the source had it). `espn.py` holds the client:

- Scoreboards are fetched one ESPN day at a time (US Eastern dates; ranges are refused).
  College leagues need a division (`groups`), or ESPN lists only featured games.
- Caching: days from yesterday to tomorrow for 30 minutes, later days for 3 hours, older days
  and past seasons for a week, team lists for 24 hours, a team's current season for 6 hours.
  Failures are retried after 5 minutes.
- The cache is saved to `DATA_DIR/espn_cache.json.gz` after each build that fetched something
  (about 330 KB for the current guide) and read back on first use, so a restart doesn't start
  cold: the first build after one took 13 s instead of 44 s. Saved answers are kept for a
  month. Past the times above they are refetched, but while ESPN can't be reached the last
  answer is used rather than none (and ESPN is tried again after 5 minutes).
- Requests run 6 at a time. Before a build formats anything, it loads the days and schedules
  the listings will need.
- ESPN's firewall refuses client names containing "aggregator" (the app's old name), so the app sends
  `epgagg/<version>` and retries as `curl/8.7.1` (what Teamarr and game-thumbs send) on a 403.
- Team names are matched strictly: an exact name, one word more or less ("Shakhtar" /
  "Shakhtar Donetsk"), or a close spelling. "Texas" must not match "Texas A&M". A few common
  short names are aliased ("Man United", "Spurs", "Inter"). A college written "State-Campus" is
  matched by ESPN's abbreviation: "Texas-San Antonio" is UTSA, "Alabama-Birmingham" UAB,
  "Southern Illinois-Edwardsville" SIUE (the "U" after the state's initials only for a state of
  two words or more, or Alabama-Birmingham would be Auburn's "AUB").
- An "EFL" game whose division the sports parser can't tell (an old game, a team promoted
  since) is looked for in the Championship, League One, League Two and the Premier League, in
  that order, not in the Premier League alone.

**One-off events** (`oneoff.py`): a sports listing with no subtitle ("CFP Quarterfinal at the Chick-fil-A
Peach Bowl" on ESPN2) gets it from a listing with the same title that starts within 30 minutes on another
channel. The title needs an event word, and every listing in the guide with it that names teams must name the
same two, so league titles are never filled in. It runs before the ESPN rules, which then see a game.

**TBA teams** (`tba.py`): a "Teams TBA" listing gets the teams of the one ESPN game that fits its
league, start time (within 30 minutes), network and any team it already names. "TBA vs TBA" and
"Teams TBA" fill both teams. A playoff round in the listing rules out games ESPN's note puts in
another round, so an ALDS listing can't take an NLDS game that starts near it. Rounds are read as
(conference, number), the same for every league: play-in 0, then 1 to 4 up to the final (MLB Wild
Card/DS/CS/World Series, NFL Wild Card/Divisional/Championship/Super Bowl, NBA and NHL first round/
second round or semifinals/conference final/final). Conferences are AL/NL, AFC/NFC and East/West;
a listing that doesn't name one fits either.

**Encores of TBA games** (`encores.py`): a channel's encore of a TBA game still says "TBA at FC
Dallas", and ESPN has no game at the encore's time. So every TBA airing a build sees is kept for
7 days in `tba_airings` (filled or not, with the game it turned out to be), and a TBA listing
ESPN couldn't place takes the teams of the earlier airing it repeats. Protections, since several
games may fit:
- Only the same channel's earlier airings, with the same title and subtitle, from the last
  week. Sister networks don't count (FS2 re-airs games that were on FOX).
- Only a listing that looks like an encore: not marked live, and either marked a repeat or at a
  time when ESPN has no game in that league (not just no game that fits).
- A team the listing names must be on the same side of the game.
- Descriptions must agree when both have one (a date the source appends, like
  "(sports) - 2026-12-07", is ignored). A description seen on airings of different games is
  boilerplate and proves nothing.
- Every airing that fits must be of the same game, and an airing nobody could identify blocks
  the fill (it may be the game the encore shows).
- With both teams TBA and no telling description, there must be exactly one earlier airing.

An encore gets the teams, `previously_shown`, and the game's date as its original air date. Each
build replaces the remembered airings still in its guide window with its own, so memory only
reaches back past the window for airings that have aired.

**Replays** (`replays.py`), for a game listing (two teams, a league ESPN covers) that the source
doesn't mark live or give an earlier original air date:

1. A season in the text ("24/25", "2013/2014", "22-23", "2007") means an old game. The teams' meetings that
   season come from a team schedule (either team's: one may be missing a cup tie the other has).
   A team missing from the competition's list (a cup only lists this season's entrants) is looked
   for in the main leagues' lists, since ESPN uses the same team id everywhere; when several
   leagues have a team by that name, the best fit wins ("QPR" is Queens Park Rangers exactly,
   Scotland's Queen's Park only nearly). The meeting is
   then picked by the clues, in this order:
   - a day and month in the description, as Sky writes them: "(01.09)" with the season is a date;
   - a "12/09/26" in the description, read both ways (9 December, 12 September): a reading within a
     day of exactly one meeting picks it. One that matches none is often the airing date, and is
     ignored;
   - "Game N" in the title: the Nth of the teams' postseason meetings ("2004 ALCS, Game 7"), or the
     one ESPN's note numbers;
   - "Final" in the title (not "Semi-Final" or "Finals"): the season's last meeting;
   - the venue, when the description names it and that rules some meetings out ("at Wembley");
   - the listed home team's home game;
   - "of 2017" in the description;
   - "first"/"opening" or "final"/"last" next to derby, meeting or match, or "early-season" /
     "late-season": the earliest or latest meeting still in the running.
   Failing those, a single full date in the description ("From April 15, 2007."), or the year if
   every meeting still in the running shares one. If nothing narrows it down, the listing is only
   marked as a repeat.
2. Otherwise, ESPN's games around the listing decide. If the teams play at that time (starting
   during the listing or up to 45 minutes before it), it's the live game: marked `is_live` and
   `is_new`, losing a source's `previously_shown` (alt-casts like SEC Network's "SkyCast" come
   flagged as repeats), with the game kept as `_espn_live`. If ESPN has them playing within a day of it at a time it hasn't confirmed
   (`timeValid: false`), it's probably this game at its real time. If their game started less than
   3 hours earlier (4 for football and baseball), the listing has joined it in progress: when
   the source calls it New, it's marked Live ("Guessed: the game is on now"; TSN's 30-minute
   slot of Texans at Steelers in the fourth quarter), otherwise left alone.
3. Otherwise it's a replay of their most recent meeting (confirmed times only): from the last
   7 days of scoreboards, then the team's current season, then the season before (not when the
   listing names the season under way, "EFL 26/27" in December 2026: then only a meeting since
   1 July counts). For soccer and rugby only a meeting at the home side the listing names first counts
   ("Sheff Weds v Sheff Utd" is at Hillsborough); when the recent meetings were all at the other
   ground it's an older game, left alone (`other_ground` on the ESPN page). "Game 1" or
   "Game 2" picks that game of a doubleheader on the day of their latest meeting; a higher number
   (or no doubleheader) picks that game of their playoff series.
4. Unless the source marks it a repeat, a listing whose teams play again within 7 days may be
   a preview. It is left alone when it names the next game's home side (and the last game was at
   the other ground). Otherwise a listing of 2 hours or more is a replay (a series' day-after
   encore: preview shows are shorter). A shorter one is a preview, except for the first leg of a
   two-legged tie shown in the week before the second leg.

Team schedules are fetched with the postseason (`seasontype=3`, which ESPN keeps apart) for all
sports but soccer. ESPN has none for rugby union (the page fails), so `espn.season_games` reads the
competition's scoreboard a calendar year at a time instead. Its competitions are found by name
(`_BY_TEXT`) or by the codes `urc`, `6n` and `prem`: Premiership Rugby, URC, Champions Cup, Challenge Cup,
Six Nations, Top 14 and Super Rugby Pacific, never the women's, youth or rugby league ones.
`_RUGBY_CLUBS` gives clubs ESPN has under old names their present ones. Postponed and canceled games (ESPN keeps them beside the rescheduled game)
count when deciding whether a game is on at the listing's time, but never as the game a replay
shows.

A replay gets `previously_shown`, the game's date (in the app's time zone) as
`original_air_date`, and loses `is_new`. The Guide page shows these fields as coming from ESPN.
The Sports format now includes the original air date and the Repeat flag by default.

A "Teams TBA" game ESPN filled in is a game ESPN has at the listing's time (within 30 minutes of
its start), so with the replay setting on it is marked live the same way (`replays.as_live`),
unless the source gives an earlier original air date. Encores of a filled game stay repeats.

**Live from the title** (`replays.live_in_title`): a game listing (two teams in the title), or any
other sports listing ("Live Abu Dhabi F1 GP: Qualifying", "Live Bobsleigh: IBSF World Cup"), whose
title starts with "Live" ("Live EFL: Bolton v Blackburn", "LIVE: Rangers v Celtic") is marked Live
and New the same way, for leagues ESPN doesn't cover and when the replay check is off. Teams are
read from the title only: "Live with Kelly and Mark" has the subtitle "Shopping Day at Live". A
listing with no categories yet is classified with the categories another source gives its slot;
one that's sport only by the categories guessed later is marked in the flags stage. Not when ESPN
found it's a replay, the source already marks it live, or the source gives an earlier original air
date. The
Guide page shows these fields as "Guessed: the title says Live". The setting is "Mark replays and
live games from ESPN"; the build summary counts the live games ESPN marked.

**The ESPN page** (`backend/app/api/espn.py`, `GET /api/espn/listings`; in the nav while
either ESPN setting is on) shows what ESPN did in the last build, without asking ESPN anything:
the build keeps ESPN's decisions with each listing in `output_programmes`. `_espn` is the game a
"Teams TBA" listing was filled from (with `encore_of` for an encore, and the listing's original
wording), `_espn_replay` the game a replay shows, `_espn_live` the game a live listing shows, `_espn_league` a college league ESPN told, and
`_espn_check` why a game ESPN checked was left alone: for a TBA game, no game then (`no_game`),
more than one fits (`unsure`) or ESPN unreachable (`espn_down`); for a replay check, playing that day at an unset time (`time_unset`), still on (`in_progress`), a
preview (`preview`), no earlier meeting (`no_meeting`) or only at the other ground
(`other_ground`), the source already said so
(`source_said`) or dated it (`source_dated`), or ESPN unreachable. Filters: all changes, teams
filled, replays (grouped by game, since one game re-airs many times), live games marked, college, and checked but
not changed (by reason). Each listing links to the game on ESPN.com where it has a page (`api/espn.py`'s `game_url`; not the UFL, CFL and PWHL), and
opens the Guide page's details. It is read-only: a listing is one airing, gone by the next
build, so a wrong call is fixed with a rule, not a per-airing override.

**College rankings** (`sportsdata/ranks.py`, the build's "Looking up college rankings" stage)
give `{away_rank}` / `{home_rank}` (bare numbers), `{left_rank}` / `{right_rank}` (the same, by
where the artwork shows the team: `#{left_rank}@tl,#{right_rank}@tr`), `{away_team_ranked}` / `{home_team_ranked}`
("#7 Wake Forest", or "No. 7 Wake Forest" with Formats › Format settings › College team ranks) and `{matchup_ranked}` (the
matchup in the chosen matchup style with ranked names). An unranked team's rank is empty and its
ranked name is its plain name. Each sport's ranks come from one poll, never mixed, so two teams
never share a rank (`espn.choose_poll`, from `{path}/rankings`, cached 6 hours): football the
College Football Playoff rankings when they're out, else AP; any other sport AP, else its only
poll (USCHO hockey, AVCA volleyball, Inside Lacrosse). Coaches' polls and tournament seedings are
never used, and a poll older than 45 days counts as none (out of season). For one game, both ranks
come from one place: ESPN's scoreboard when the build matched the listing to its game (live, a
replay, a filled TBA game; the ranks at the time, `curatedRank`, which follows the same
Playoff-then-AP rule), else the current poll for games now and replays played within 7 days.
A replay or classic whose source gives its date is never looked up by the replay finder, so its
game is found here: the only one between its teams on that day's scoreboard. Classics, and older
replays, that ESPN has no such game for get none. Kept as `_ranks` on the listing; the
build log counts games ranked from ESPN's game and from the poll.

## TMDB (`backend/app/metadata/`)

Optional, off until turned on in Settings with a TMDB API key (the v3 key or the v4 read access
token both work). It runs in each build after the ESPN fills and the category guesses, so news
shows and sports channels' studio shows already have their type (and are only looked up if that
type is ticked), and its genres can still take what's left in Other out of it. A failure only
adds a build warning; a rejected key stops the lookups for that build.

**Which listings.** Those whose content type is ticked in Settings (Movies, Series, Kids and
Other by default; Sports Shows can be added; Games, Events, the replays types and Classics aren't offered),
except paid programming and placeholders. Movies are searched as films, everything else as
TV. A title TMDB has no show by is tried by shorter names, without a subtitle after a colon
("Foul Play With Anthony Davis: Shorts") and without a host ("Comics Unleashed With Byron
Allen"); such a name must keep two words and be the only show called that, and once the host
is dropped, TMDB's description or cast must name them ("In Depth With Graham Bensinger" isn't
C-SPAN's "In Depth"). Then, when its
listings have no season, episode or episode title, it's tried as a film that fits the time slot
(60% of it up to all of it, for the ads), that TMDB describes, and that is the only such film
by that name (three "Women on the Move" documentaries are a guess): TMDB files holiday specials ("Rudolph the Red-Nosed
Reindeer", 47 minutes in an hour) and the odd film in Other ("Die Hard" on ABC) as films.

A title still not found is looked for in four more ways, each needing exactly the same name
(`find_otherwise`): without accents in the search; in Kids, in any language, for a name of three
words or more that only one show has (many are dubbed); without a yearly special's year or number
("... 2027", "32nd Annual ..."), when only one show has what's left; and by TMDB's other names for
the first five results, in English-speaking countries ("The Great British Baking Show"), for a
show on the air when the episode first aired. Tried and left out: dropping other words
("Inside Edition Weekend", "CBS Presents ..."), which finds little and guesses more.

Listings are grouped by title, so a build asks once per show: "Show - Episode" titles count
as the show (once matched, the title becomes the show and the episode goes in the subtitle,
where local stations leave it empty or say it again; with no numbers or air date, the episode
is found by that name), and a movie's year (from its listing or a "(1978)" tag) is part of its title.

**Matching (`matching.py`).** A wrong match is worse than none, so a show or movie matches only
when TMDB's English name is the listing's title once case, accents, punctuation, "&" and a
leading "The" are set aside ("+" counts: "SC" isn't "SC+"; a trailing "Show" may be left off:
"Karamo" is "Karamo Show"), and it was made in the language setting's language. A year has to
agree (a movie's may be one off). Candidates are ranked, one from the listing's country
("The Office (US)") or the language setting's country first, then the most popular, and the
first of up to four that fits wins: a TV show has to have been on the air when the newest of
its listings' episodes first aired, or for a new episode still be running (CBS's "The
Equalizer" is the 2021 series, not the 1985 one). With no date known, any fits; when none
fits, the first one is used: the dates only choose between shows of the same name, because
TMDB's end dates go stale ("Open House NYC" ended in 2008 there) and sources mark reruns new. A rerun's
"first aired" date on the day it's shown isn't counted: some sources (CW's "The Goldbergs")
give each showing's own date, which would rule out every show that has ended. An episode is found by its season and episode numbers
(unless its name contradicts the listing's episode title), else by its title across the seasons,
else by its first air date in the season running then. Daily shows numbered by date (season
2026) are matched by title or date only. Generic names ("Episode 12") are never used, nor a
name that's only a date: TMDB names daily soaps' episodes by the day they aired ("Monday,
December 21, 2026"; General Hospital's by July dates, as its numbering differs).

**Filling (`enrich.py`).** Only where the sources left a field empty: episode title, plot,
season and episode numbers, first air date; the show's plot where there's no plot at all; a
movie's plot and year; cast (and a movie's director); the rating for the language setting's
country (TV-14, PG-13); TMDB's score as the star rating (with 20 votes or more); and artwork.
Genres become categories where a listing has none, unless that would change its content type
("NBC News Daily" stays News), or are added to a listing in Other, which moves it out; TV's "Family" is left out (Kids would take sitcoms), and every TV match gets "Series" (a movie
"Movie"). Sports types never get categories. The Guide page shows these fields as coming
from TMDB. Settings:

| Setting | Default | Effect |
|---|---|---|
| Artwork | Poster | Poster, Landscape (the episode's still, else the show's backdrop), or none |
| Always use TMDB artwork | Off | Replace the sources' artwork too, not only fill where there's none |
| Use TMDB's details over the sources' | Off | A matched episode's plot, title, numbers and air date (a movie's plot and year) replace the sources'. Never the title (but see "Show - Episode" above), times or flags, and never with the show's general plot |
| Language | en-US | Plots and titles; its country picks the ratings |

**Cache (`tmdb.py`).** Answers are kept in `tmdb_cache.json` in the data folder: searches for
30 days (7 when nothing was found), show details 7 days, movie details 90, a season's episodes
7 days (3 for a show's latest season). The first build asks a few hundred times, four at a time,
backing off when TMDB says to; later builds ask about little but new titles.

**The TMDB page.** Every title the builds looked up, from the `tmdb_titles` table: what it
matched (poster, name, year, a link to TMDB), how many listings and which types. "Change…"
searches TMDB to pick the right show or movie, "Don't match" stops it being filled in, and
"Undo fix" lets the next build match it again. Fixes are kept in `tmdb_titles.pin`, win over the
search and outlive the cache; they apply on the next build (the page can start one). A title the
last build didn't look up (out of the guide, or its type unticked) leaves the list, unless you
fixed it. Both the page and Settings carry
TMDB's required notice.

## Backup and restore (`backend/app/backup.py`, `/api/backup`)

**Export** (Settings › Backup, `GET /api/backup/export`) is one JSON file of what the user set up:
every setting but this install's own (`setup_complete`, the session key, the id of this app's
entry in Dispatcharr), the formats, the sources (by name, with order, refresh, offset, user agent
and their Dispatcharr link), each channel that has a guide, mappings or the Manual mark (by
Dispatcharr channel id, uuid and name, with its mappings as source name + the source's channel
id, in order, and the guide Dispatcharr had picked for it before auto-assign as
`dispatcharr_pick`, and its logo choice, a source's by name, with uploaded images in
`logo_files` as base64), and TMDB fixes. A fresh install can't learn that pick from Dispatcharr, which
points at this app by then, so an import sets it on channels that have none (never over one
Dispatcharr gave the install). Channels Dispatcharr no longer has (old Teamarr game channels) and channels
Channels › Ignored channels hides (Teamarr's, by either setting) are left out, and Replace leaves
them alone. Downloaded data, caches and build history stay out. Passwords and
keys (Dispatcharr key/password, TMDB key, notification URLs) and the login go in only when
"Include passwords and keys" is ticked. The file has `app`, `format` (1) and the app version; a
file from a newer format is refused.

**Import** (`POST /api/backup/preview`, then `/import`) is Replace or Merge:
- Replace: the file becomes the setup. Sources it lacks are deleted (with their mappings and
  downloads), channels it doesn't list are taken out of the guide and lose their mappings and Manual mark,
  settings it lacks go back to their defaults, and TMDB fixes it lacks are cleared.
- Merge: only what the file holds is applied.

Either way, secrets the file doesn't carry are kept, and the login comes only from a file exported
with secrets, and never "on" without its password. Settings are checked as the Settings page checks
them (`system.check_settings`), and formats as the Formats page does; a bad value refuses the whole
file. Channels match by Dispatcharr id, then uuid, then a name only one channel has. When the file
lists channels and Dispatcharr can be reached (with the connection the file brings, if any), the
import syncs channels from Dispatcharr first, so a fresh install finds them. The preview runs the
whole import and rolls it back, so its counts are the import's. The import is one transaction;
afterwards sources refresh and the guide rebuilds.

**Backups folder** (`/config/backups`): `auto-YYYY-MM-DD-HHMMSS.json` by a schedule (`auto_backup`, `backup_day`: daily or
a day of the week, `backup_time` in the `timezone` setting's time; the last `backup_keep` are kept, 7 to start with).
`backup.automatic` makes one when none was made since the schedule last called for it (`last_due`). It runs at that time, and
2 minutes after the start and every 3 hours for one missed while the computer was off; turning backups on looks at once. Turning
them off leaves the ones there. Up to 0.10.0 they were `auto-YYYY-MM-DD.json`, at no set time. Also `before-import-….json`, the setup as it was before each import (the
last 5). Both hold what an export does, with passwords and keys when `backup_secrets` is on (off at first); without, restoring one
keeps the ones set. The one difference in the folder: a backup always keeps the passwords in sources' addresses, or a source
deleted since couldn't be restored. Settings › Backup lists them (`GET /api/backup/files`). A download (`/files/{name}`, only for
those names) goes through `backup.to_download`, which makes it the same as an export, and without any password while no login is
on. Restoring doesn't send the file through the page: preview and import take its name (`file`) and read it whole.

**Before an update** (`backend/app/updates.py`): the first time a version starts (the `app_version` setting says which
ran last), the database is copied to `/config/backups/before-<version>-<date>.db` before anything changes it, for going
back to the version before; the last 3 are kept. It's the older version's own tables, with passwords and keys, and
without only the finished guide's listings, which the first build makes again. The sources' listings are in it: an older
version doesn't read a source's saved file again until the source answers, so a source that's down would lose its
listings. No copy is kept that leaves under 100 MB free; the app starts without one and the Dashboard says so. The changes
themselves (`db._bring_up_to_date`) are one transaction. The
copies can't be downloaded in the app, and can be deleted there (`DELETE /api/backup/files/{name}`, only for these). `updates.delete_old`
deletes those older than `update_copy_days` (30; 0 never), every 6 hours, once a build that began after the newest copy was made
went well. `tests/test_updates.py` updates databases made by real old
releases (`tests/old_setups`, made with `make.py`); add one when a release changes how something is stored.

**Who can read the passwords**: they're in the database as they are, since the app has to start by itself and a key would lie
beside them. `config.private` makes the database (its WAL files too) 0600, and the backups folder 0700, at each start and when a
file is made. Windows folders and some network drives can't do that, which is ignored. `GET /api/backup/export?secrets=true` is
refused (403) while no login is on.

**The user it runs as** (`backend/app/start.py`, the image's command): root only changes the owner of what's in the data
folder (what has the right one is left alone), checks as the new user that it can write there, drops to PUID:PGID and becomes
uvicorn. It stays root when that user can't write, or for a port only root may use. Older versions run as root, so going
back needs nothing.

**First run**: the setup wizard's Welcome step offers "Restore a backup", which imports with
Replace and finishes setup in the same request (`finish_setup`). When the file can't reach
Dispatcharr (exported without secrets) and lists channels, the wizard asks for the Dispatcharr
connection first, with the file's address, sign-in kind and username filled in, then previews again.

## Releases and images (`.github/workflows/docker.yml`)

Every push and pull request runs the backend tests on GitHub Actions; only when they pass is an
image built, for linux/amd64 and linux/arm64, and pushed to `ghcr.io/zwar098/epg-alligator`:

- A version tag `v0.2.0` publishes `0.2.0`, `0.2` and `latest`, so `latest` is always a release,
  then creates the GitHub Release: "EPG Alligator 0.2.0", with the image to pull and notes GitHub
  writes from the pull requests merged since the last release. A pre-release tag (`v0.2.0-beta.1`)
  publishes only its own tag and is marked a pre-release.
- A push to `main` or `dev` publishes `main` or `dev`.
- Pull requests only run the tests.

Work happens on `dev` and reaches `main` through a pull request: `main` is protected, so it only
changes by a pull request whose tests passed (no approval needed, admins included, no force
pushes). Releases are tagged on `main`.

The web UI stage builds on the runner's own platform (`--platform=$BUILDPLATFORM`): its files are
the same everywhere, and building it under ARM emulation would be slow. The version the app shows
comes from the `VERSION` build argument: the tag without its "v", or "<branch> · <short commit>" (the
sidebar puts "v" only before a number). The repo's `docker-compose.yml` names the published image
and keeps `build: .`, so `docker compose pull` fetches a release and `docker compose up -d --build`
builds the checkout.

To release: `git tag v0.2.0 && git push origin v0.2.0`.

**Web page tests** (`web-tests/`, Playwright) run on the image itself: each test starts its own copy beside
`dev/mock_dispatcharr.py`, without internet, and clicks through it in Chrome or Edge. An error in the browser's console, a
404 or a 5xx fails the test. Screenshots and logs of failures go in `web-tests/results`. They run with the backend's tests
for main, tags and pull requests, and nothing is published unless both pass; for dev they're run by hand before pushing.

## Roadmap

1. **Done (MVP):** sources with last-good caching, Dispatcharr channel picker, auto-mapping
   and manual mapping, priority and majority merge, XMLTV output, first-run wizard, dashboard,
   guide page, Dispatcharr auto-assign.
2. **Done:** content types and format templates with live preview, sports league and
   team parsing, the game-thumbs integration.
3. **Done:** ESPN fills in TBA teams and their encores, and marks replays (with an ESPN page
   showing what it did); TMDB fills in shows and movies.
4. **Done:** importing EPG sources from Dispatcharr, and alerts when a source stays down.
5. **Done:** sport split into Games, Events, Classics and Sports Shows, each with its own
   templates, editable word lists, and the reason for each programme's type shown.
6. **Done:** smaller sports follow-ups: a show's league for its listings that don't say it,
   college games whose listing doesn't say "college" (checked with ESPN), and ambiguous
   description dates ("12/09/26") read by the season's meetings.

## Security

`guard.py` sees every request first. One that changes something is refused before its body is read when a
browser sent it for another site (no `X-EPG-Alligator` header, which only the app's own
pages can send, and `Sec-Fetch-Site`, or `Origin` against `Host`, says so), when it isn't logged in, or
when it's too big. `auth.require_user` still guards each route. A session's cookie names the session and a mark
made from the username and password hash, so changing either ends all sessions; logged-out ones are listed in the
`revoked_sessions` setting until their cookies run out. `redact.py` hides passwords in addresses, in all log lines
and in exported files; the app's own backups in /config keep them, as the database beside them does. Importing a
file without them takes them from the source here with the same address. The guide reader stops at limits no real
guide reaches (`MAX_UNPACKED`, `MAX_GAP`, `MAX_CHANNELS`).
