# Changelog

What changed in each release of EPG Alligator. Each version's section here becomes its GitHub
Release's notes. Versions follow [semantic versioning](https://semver.org); images are
`ghcr.io/zwar098/epg-alligator:<version>`.

## [Unreleased]

## [0.12.0] - 2027-01-01

A Sources page that's easier to read, shows what uses each source, and lets you set how often each is checked.

### Added

- The Sources page says how many of the guide's channels use each source, and for how many it's a backup. Click the number to see
  them on the Channels page.
- It also says when each source is checked next.

### Changed

- How often a source is checked is set in its row on the Sources page, instead of in its advanced options. Pick a time, or
  "Other…" to type one. Changing it no longer rebuilds the guide.
- Sources are turned on and off with a switch in their row, instead of in the Edit window.
- Each source takes two lines instead of three, and problems have a line of their own. To unlink one from Dispatcharr, click its
  link icon. On a phone or in a narrow window, each source is a card with everything in sight.
- The window for adding or editing a source shows all its options, without "Show advanced options".
- The current time on the Guide page reads "4:19 pm - January 1, 2027", or "4:19 pm - Jan 1 2027" where the column is narrow.
- On the ESPN page, a game's airing cards are as wide as the widest needs, and when one has another title, all show theirs.

## [0.11.1] - 2027-01-01

An easier to read ESPN page, and links to more sports' games.

### Changed

- On the ESPN page, opening a game's airings shows each as a small card with its time, channel and what changed, instead of a
  row that repeats the game. Click a card for its details.
- On the ESPN page, When is the first column, listings' titles aren't bold, and dates have no weekday. A game from another year
  says which.
- Dates and times read "Fri Jan 1 at 2:00 PM" across the app, instead of "Fri, Jan 1, 2:00 PM".

### Fixed

- In Settings › Login, Confirm password is under Password instead of under Username.
- On the ESPN page, games in rugby union, the NRL, the AFL, Australian basketball, the Big Bash League and college volleyball link
  to their pages on ESPN.com. UFL, CFL and PWHL games no longer do: ESPN has no pages for them, so the links didn't open.

## [0.11.0] - 2027-01-01

Backups on a schedule you choose, better protection for your passwords and keys, and a clearer Channels page.

### Added

- A schedule for the automatic backups, in Settings › Backup: every day or once a week, the time, and how many to keep (1 to
  30). One missed while the computer was off is made once it's back. You can also turn them off. The backup before every
  import and the database copy before every update are always made. A long list of backups scrolls.
- Automatic backups, and those saved before imports, can include your passwords and keys, as an export can. It's off unless you
  turn it on. Downloading one with them needs a login; restoring it in the app doesn't.
- The database copies from before updates, which hold your passwords and keys, can be deleted in Settings › Backup. They're also
  deleted automatically after 30 days, once the new version has made a guide. You can choose 7, 14, 30 or 90 days, or never.

### Changed

- The Channels page has an on/off switch for each channel instead of a checkbox, dims the ones that aren't in the guide, and says
  how many are. "Select all shown" and "Deselect all shown" are now "Turn all on" and "Turn all off", or "Turn on these 12" when
  the filters leave 12. They always included channels you'd have to scroll to. Turning off asks first.
- Exporting your setup with its passwords and keys needs a login to be turned on. Without one, anyone who could open the app
  could download them.
- A downloaded backup leaves out the passwords in your sources' addresses, as an export does, unless it was saved with passwords
  and keys. Restoring one in the app still brings them back.
- The copies from before updates can't be downloaded in the app anymore. Going back uses the file in `config/backups`.
- The database and the backups folder can only be read by the user the app runs as, where the drive allows it. A backup tool
  that runs as another user may need to run as that one, or as root.
- Automatic backups are made at 3:00 AM in your time zone, unless you choose another time. Before, they were made at no set
  time, once a day.

### Fixed

- An export without passwords could still hold one, if a source's address has a password in it and Dispatcharr had linked that
  source to a channel.

## [0.10.0] - 2026-12-30

Safer updates: a copy of the database is kept to go back with, and the app no longer runs as root.

### Added

- Before an update changes anything, the database is copied to the backups folder, so you can go back to the version
  before. Settings › Backup lists the last 3 copies, and the README has the steps. They hold your passwords and keys.

### Security

- The app no longer runs as root. The container gives the files in `/config` to user 1000 the first time it starts, then
  runs as that user. For another user, set `PUID` and `PGID`; `PUID=0` keeps it root. **XMLTV files you read from another
  folder have to be readable by that user.**

### Changed

- An update that fails partway leaves the database as it was.
- Environment settings start with `EPGALLIGATOR_` instead of `EPGAGG_`, such as `EPGALLIGATOR_LOG_LEVEL`. The old names
  still work, so there's nothing you have to change.

## [0.9.0] - 2026-12-30

Australian and Indian leagues, tighter security, much faster rebuilds of big guides, and many fixes to setup and the guide.

### Security

- After 8 wrong passwords in 5 minutes, that device has to wait. A wrong username takes as long to refuse as a wrong
  password.
- Logging out ends the session, also for a copy of its cookie. Changing the username or password logs out every other
  device. **You'll have to log in again once after this update.**
- Passwords and keys in sources' addresses are hidden in the log, and left out of an exported setup file unless you
  include passwords and keys. A source restored without its password says so.
- Changes sent by another website are refused.
- An upload is refused before it's received when it's from someone who isn't logged in, or is over 1 GB.
- A damaged or hostile guide file can't use up the memory any more.
- Other sites can't show the app in a frame, unless you name them (`EPGAGG_FRAME_ANCESTORS`). Over https, the login
  cookie is only sent over https.
- The web and XML libraries and the build tools are updated, which fixes known security problems in them.
- Logos are only opened as PNG, JPEG, WebP, GIF or SVG.

### Added

- Setup: sources can be reordered, edited, deleted and tried again on the Sources step, and one that fails says why.
- "Check address" beside this app's address, in setup and in Settings › Dispatcharr, says whether the address leads to
  this app and offers one that does.
- Local newscasts a source calls repeats are marked Live when they're on at the time in their title, such as "News at
  6PM". It works for stations in other time zones too.
- Australian and Indian leagues: the AFL, NRL, NBL and Indian Super League, with artwork and ESPN's times and repeats.
  AFLW, NRLW, State of Origin, WNBL, Super Netball, the I-League, Pro Kabaddi and cricket's Women's Premier League are
  recognized by name; there's no artwork for them.
- "M United" is Melbourne United in Australian basketball. Anywhere else it stays as the listing has it.
- A live game listed only as "College Basketball" and the like gets its teams from ESPN, when exactly one game is on that
  network at that time.

### Changed

- Setup: the Dispatcharr step tries the connection before going on, and so does linking the guide with this app's
  address. Either can still be saved if it fails. Enter works on the Dispatcharr step too.
- Setup fills in an address for this app that it has checked, when it can find one.
- Connection errors say what's wrong and what to try, for example that `localhost` is this app's own container.
- A rebuild waits at most 2 minutes for source updates, then uses the copies there are. One slow or silent source no
  longer holds up the guide. It's rebuilt when that source finishes.
- A download is stopped after 30 minutes, and tried again later.
- The guide rebuilds faster, most of all with hundreds of channels. The README says how much memory to allow for them.
- A full disk, a cut-off or damaged download, and an address that can't be found are explained in plain words.
- Sources failing in Dispatcharr aren't ticked for import, and adding an address another source already has asks first.

### Fixed

- Channels can be opened with the keyboard, and so can setup's earlier steps. In a pop-up window, Tab stays in the window.
- On a phone, choosing a channel scrolls to its sources, and setup's Merging step and TMDB's
  match window fit the screen.
- College teams no longer get a professional team's name: "Delaware at Liberty" became "Delaware at New York Liberty".
- A listing is no longer marked both Live and Repeat when two sources disagree. The higher-priority source decides.
- The ESPN and TMDB pages no longer show zeros while they load.
- White text on blue buttons and Live tags is easier to read.
- Rebuilds and updates no longer stop when the clocks go back in autumn. The rebuild schedule got stuck in the hour
  that happens twice, until a restart.
- Evening repeats no longer say they first aired that day. They show the real date when the source gives one.
- "To Be Announced" and paid programming are no longer marked as repeats.
- Tennis listings such as "Madrid SF 1 Alcaraz v Vacherot" no longer put the round in the player's name. A listing with
  two matches isn't read as one.
- Sources that write times with a zone's name, such as "EST", are read in that zone instead of UTC.
- A source whose new guide has no current listings no longer replaces a good copy. It counts as failing, and the last
  copy stays in use while it still has listings.
- A source being downloaded when the app restarted no longer stays on "Fetching". It's downloaded again at once.
- A download that isn't used no longer replaces the source's channel list.
- Connecting to Dispatcharr with a username and password no longer logs in again for every action, which ran into
  Dispatcharr's limit of a few logins a minute and was reported as a wrong password.
- Restoring a backup no longer replaces a working Dispatcharr connection with one from the file that has no password
  or key. On a new install, the connection you just entered always stays.
- A new install no longer offers to import its own guide, left in Dispatcharr by an earlier install.
- A space around the Dispatcharr API key is ignored, and an error never shows the key.
- Dashboard: the count of linked channels includes the ones that were linked already, instead of saying 0.
- A Dispatcharr URL with a page at the end, such as `/login`, says so instead of "Internal Server Error".
- Auto-mapping finds channels a guide lists in HD, SD and 4K, very short names such as "E4" and "Channel 4", and names
  that end in a country, such as "ESPN 2 AU".
- Team names no longer include the round, league or show around them, as in "R10 Cowboys" and "Inter Kashi; Indian Super
  League".
- A channel deleted and made again in Dispatcharr under the same name keeps its selection, sources and logo.
- A day of Test cricket is no longer marked as a repeat after lunch and tea.
- "Top of the Pops" and the like are no longer sorted as sport. Shows before and after a game, and old matches from
  titles such as "1990's Classic Matches", are no longer sorted as games.
- Listings without a category on news channels, such as Aaj Tak, are sorted as news.
- A guide that marks nearly every listing as a premiere no longer has that passed on, and categories that are only
  a number are left out.
- Syncing while Dispatcharr is starting up says so.

## [0.8.3] - 2026-12-29

The Rules page is tidier: no repeated information, and more links to where things are changed.

### Changed

- Rules page: "Your fix" is gone from the rules, as Your fixes at the top already shows it all. Details that said the
  same thing twice, or named a page there's already a link to, are shorter.
- Rules page: "Outdated source not used" and "Paid programming" have buttons to where they're changed.
- Rules page: "Event note chosen" names both places a note comes from, in order.

## [0.8.2] - 2026-12-29

Lists are easier to edit, input boxes work the same on every page, and the Rules page is easier to read.

### Changed

- The lists on the Formats and Rules pages (categories, words, taped shows, sponsors, well-known shows, added leagues and
  team names) are easier to read and edit. Entries are shown in a short scrolling list, and one box finds or adds
  them. Click ✕ to remove an entry, or "Reset to default" to get the built-in list back. "Edit as text" still gives
  you a plain text box. Your lists carry over as they are.
- Rules page: the leagues from your guide, and the games with no league, are all shown in a scrolling list too.
- Rules page: click a section's name to close or open it. Section names are larger, to stand out
  from the rules.
- Rules page: every rule always shows, including those that didn't apply in the last build.
- Search boxes work the same on every page: placed first, with a ✕ to clear them. The boxes that add to a
  list have one too.
- Enter saves in the login boxes of Settings and setup, and URLs and other technical boxes aren't spell-checked.

### Fixed

- Number boxes can be emptied to type a new number, instead of jumping to 0 or another value. Saving says which numbers
  are allowed.

## [0.8.1] - 2026-12-28

More alternate broadcasts are named, MNF Playbook with Next Gen Stats among them.

### Added

- `{broadcast_note}` recognizes more alternate broadcasts: MNF Playbook with Next Gen Stats, Monday Night Football with
  Peyton and Eli, Funday Football, multiviews, ASL, radio commentary, and whose broadcast it is ("Rangers Broadcast").

## [0.8.0] - 2026-12-28

More sports covered: ESPN lookups for rugby and five more leagues, new artwork, and fixes from a full check of the guide's sports listings.

### Added

- **ESPN lookups for rugby**: replays get the date the match was played, live matches are marked Live, and TBA teams are
  filled in. It covers the United Rugby Championship, Premiership Rugby, European Champions Cup and Challenge Cup, Six
  Nations, Top 14 and Super Rugby Pacific.
- **ESPN lookups for five more leagues**: the PWHL, Big Bash League, World Baseball Classic, Saudi Pro League and women's
  college soccer.
- **Artwork for the World Juniors and Premiership Rugby**: the World Juniors show each country's flag, "Canada U20"
  included, with the IIHF logo, and Premiership Rugby its clubs' badges. The World Baseball Classic has its own artwork and name.

### Changed

- `{league_name}` names the winter sports, cycling and show jumping World Cups ("FIS Alpine Ski World Cup") instead of
  just "World Cup", and `{sport}` covers more sports: motorcycle and snowmobile racing, biathlon, ski jumping, bobsled,
  cyclo-cross, show jumping, timbersports, CrossFit, strongman and Australian rules football.

### Fixed

- Documentaries and season recaps ("Keep Calm and Slalom", "30 for 30") are Sports Shows, whatever their title names, and
  CrossFit's Rogue Invitational is sport. The new Sports Shows words are added to a saved list unless words were removed from it.
- Recent replays are no longer taken for Classics because a source calls them "Classic sport event", which some give to any
  replay. Without a date, that category now needs a description of an old game too; otherwise the listing is a replay.
- **Classics no longer show the date an archive show first aired as the date the game was played**: "MotoGP Classics | 1994:
  British GP" said August 27, 2013. The year in the title or description counts over the source's date, and ESPN is then
  asked for the exact day. With no year to go by, the date is left out. Empty dates no longer show as December 31, 1969.
- Live and new games with no teams listed ("NFL Football") are no longer Classics because of the date their series began.
- Leagues that were taken for others: League One Volleyball, the Women's Big Bash and the EFL's "The Championship"
  play-offs. World Series games in archive shows are MLB.
- CFP games are recognized as college football whenever they air, and a bowl's replays take its teams from the game when
  their own listing doesn't name them.
- College replays and classics whose source gives the date they were played now get the ranks from that day. They were
  left without ranks unless the game was in the last week.

## [0.7.0] - 2026-12-28

A clearer app: a regrouped Settings page, one way of saving everywhere, plainer wording, and fixes from a full check of the app.

### Added

- **Turn game-thumbs off for a content type**: Games, Events, Game Replays, Event Replays and Classics each have a switch
  under Artwork on the Formats page. Off, listings use their source's artwork, and the type's setup is kept for later.
- **A-League Women** is its own league, with its own schedule, artwork and name. Its games were taken for the men's
  A-League, where most of the clubs have a team too.

### Changed

- **How this listing was made** is easier to read: each step is a row with a short name, what happened, and one "⋯"
  menu for its links. It also says when game-thumbs couldn't show both teams, and which one.
- **What each source says** shows the best source in full, then what the others say differently and which parts are the
  same as which source's ("Same title, subtitle and times as …"). **Details used**
  (was "Every detail before formatting") puts the main ones first and says where one came from only when it isn't the
  best source.
- **Settings** is regrouped and reworded, with buttons at the top that jump to each section. Everything about Dispatcharr is in one
  section, and logos have their own. Some settings moved to the page they affect:
  - Soccer or football (was Sport naming), Matchups and College team ranks (was Ranks): the Formats page, under Format settings. The
    preview shows them before you save.
  - Game-thumbs address: the same box.
  - Sources to download at once: the Sources page.
  - Ignored channels: the Channels page.
- **Saving works the same way on every page.** Settings, Formats, Rules, Sources and Channels keep your changes until
  you press Save, in a bar along the bottom that says what changed, with Discard beside it. One Save covers the whole
  page; on Channels that includes the sources of several channels at once. The login has its own Save.
- **Artwork** opens bigger when you click it, in a listing's details and on the Formats page.
- **ESPN page:** every row that opens a listing now has a "View listing" link, which also works from the keyboard,
  and each airing of a game shows its full title.
- **Clearer wording** across the app: shorter descriptions, box titles that say what was counted (the ESPN page's
  "College games" is now "College leagues added"), and one word for each thing ("listing", "Rebuild guide",
  "outdated"). Nothing about how the app works changed.
- **More sponsors are dropped** from sports listings: Freedom Mortgage, The Onion, State Farm, Liberty Mutual, WHOOP and a
  dozen more. Five golf, tennis and ski events lose their sponsor too ("Genesis Scottish Open" is "Scottish Open").
- Links open where you'd expect: a listing's Formats links go to its own content type, and the Dashboard's "without a source"
  shows just those channels.
- Changing the login's password in Settings asks for it twice, as setup does.
- **More TMDB matches**, for titles the search used to miss: yearly specials ("New Year's Rockin' Eve 2027", "32nd
  Annual Critics Choice Awards"), shows TMDB files under another name ("The Great British Baking Show"), names with
  accents, and dubbed kids' shows ("Miraculous: Tales of Ladybug and Cat Noir"). Titles that already matched stay as
  they were.

### Fixed

- Turning off Automatic league and teams for a content type now stops the app asking game-thumbs about its teams.
- The Formats page fits the screen on phones.
- Saving one section of Settings no longer discards unsaved changes in the others, and picking another channel no longer
  discards changes to the last one's sources. Leaving Settings, Sources or Channels with unsaved changes asks first.
- Replays of college football games were matched to last year's meeting once the bowls began, giving them the wrong date
  and rankings. The same would have happened to other US sports during their playoffs.
- Matchup artwork for more college games: College of Charleston, smaller schools such as Western Oregon, and sports ESPN
  keeps no team list for, such as women's soccer.
- "Past hours to keep" set to 0 kept 6 hours.
- When sources list different games at the same time under the same title ("College Football"), a listing no longer takes the
  other game's date, description or flags.
- An episode that aired live is no longer New again once that airing is more than a few hours old: builds now look back up to
  48 hours when deciding New, Live and Repeat. "Hours to look back" on the Rules page works past "Past hours to keep" too.
- Copy URL on the Dashboard did nothing unless the app was opened over https or on localhost.
- Uploading a guide file with the same name as another source's replaced that source's file, and uploading a new version
  of a source's own file wasn't read until its next refresh.
- The app's own guide could be offered for import from Dispatcharr after reinstalling, which would have made the guide from itself.
- Numbers in Settings outside their limits say so before you save.
- The Dashboard's channel count and alerts no longer include channels removed from Dispatcharr.
- After importing a setup, Settings shows the imported values right away, and Restore on an automatic backup takes you to the
  Import part instead of the top of the page.
- Settings: "Saved" beside the login goes away with the next change, Log out appears as soon as a login is set, and "Put back
  previous guides" says what it did.
- The TMDB page updates when a rebuild finishes, and its note about fixes waiting for a rebuild is right after a second fix.
- Setup: changed channel sources aren't dropped without asking, imported sources aren't offered again, and Save says what's
  wrong when it's greyed out.
- The Sources page fits the screen on phones.
- A team game-thumbs has no logo for gets its badge from another league it plays in, where there is one, instead of a gray
  placeholder.

## [0.6.0] - 2026-12-27

Logos: change one from the guide, local stations' own logos, and logos for light backgrounds.

### Added

- **Change a logo from the guide**: click a channel's logo on the Guide page to pick another.
- **Use local stations' own logos**, a setting (Settings › Guide, off by default): a channel with a call sign in its
  name, like "ABC - New York (WABC)", gets its station's logo ("ABC 7") in place of the network's. They come from
  [tv-logos](https://github.com/tv-logo/tv-logos), or from a source's logo that names the station.
- **Prefer logos for** dark or light backgrounds, a setting (Settings › Guide), to match your player's guide. It
  picks logos that are easy to see there, and Gracenote's version for that background. It was always dark before.

### Fixed

- Logos on Wikipedia's servers, which iptv-org often links, are no longer taken as broken when those servers
  refuse automated checks.
- A backup keeps a picked Gracenote logo's version for dark backgrounds, instead of the source's own version.

## [0.5.0] - 2026-12-27

Search your guide's listings, and choose how each league is named, with or without its sport.

### Added

- **Search listings on the Guide page**: the search box finds upcoming listings by title and subtitle, as well
  as channels. Results are above the guide, soonest first, one row for a listing on several channels. Click one
  for its details, or "Show in guide" to go to it.
- A one-off event whose source names the teams on some channels only gets them on the others too: the CFP
  quarterfinal at the Peach Bowl had no teams on ESPN2, ESPNU and SEC Network, so it wasn't treated as a
  game there. The rule, "Teams taken from another channel", has a switch on the Rules page.
- **League names** on the Rules page (Sports details read) are now a table: for each league, your name for it, a
  tick box for whether its sport is added, and what `{league_name}` and `{league_title}` then show, updated as you
  type. "English Premier League" can lose its "Football" with one click, or become "EPL Football". Names saved in
  0.4.0 carry over and show the same.

### Changed

- Rules page: the long lists of known leagues and known genres are folded, and the leagues are grouped by sport.
  Searching for one opens its list.
- The variable `{league_sport}` is now `{league_title}`, since not every league has its sport added. Your saved
  formats are updated for you.
- Formats page: each sports type has a short description of its own, and the order sport is sorted in is on the
  Rules page, under "Content type chosen". The sports types' names are fixed; one you had renamed goes
  back to its standard name.

### Fixed

- The sponsors in "VRBO Fiesta Bowl", "SERVPRO First Responder Bowl" and "Ethos Citrus Bowl" are dropped.

## [0.4.0] - 2026-12-27

See how your guide is made, and change it: every listing shows its steps, a new Rules page explains and
switches each rule, and the Channels page says why each channel is matched.

### Added

- **How this listing was made**: a programme's details in the Guide list every step from the
  sources to the guide, in order, with what each one changed ("Repeat: no → yes") and a link to
  the setting behind it. Steps no page explained before are there too: New removed from a Live
  listing, a dropped sponsor, details borrowed from another channel's airing (and which one), and
  the team names tried with game-thumbs when a matchup has no picture. Shows after the next build.
- **Rules**, a new page: every rule that can change a listing, in plain words, in the order it
  happens, with how many listings it changed in the last build. Open one for how it decides, with
  its exact limits and word lists, and those listings. A listing's history links to the rules it used.
- **Switches on the Rules page** for the 10 rules behind New, Live, Premiere and Repeat, and for
  "Live" in a sports title. All are on, as before. You can also edit the taped news shows that
  aren't marked Live, how long before its listing a live game may start (45 minutes), how long a
  game may still be on (3 hours, or 4 for football and baseball), how close to a "Teams TBA"
  listing its game must start (30 minutes), how far back a repeated game is looked for (12 hours),
  and how close two channels' listings of one broadcast must start (15 minutes). Saving rebuilds
  the guide.
- **Your own names and leagues**, as lists on the Rules page. Give a league the name you want
  ("English Premier League = Premier League"), which `{league_sport}` and `{league_name}` then use
  exactly as typed; add leagues the app doesn't know, by the words that mean them; and change the
  built-in list of well-known shows and their categories. The page offers the leagues in your guide,
  and the games that have none.
- **Try it** on the Rules page: see which listings your changes would change, before and after, without
  saving. The same change to many listings is one line. It takes some seconds, as it makes the guide
  twice, with and without your changes; builds wait until it's done.
- **Fix this listing**, in a programme's details in the Guide: an exception for one show. Always sort it as
  one content type, or keep a rule off it ("Not for this show" beside each step does the same), on every
  channel or one, and for a game just for those two teams. Try it first, like any rule change. Your fixes
  are listed on the Rules page, where you can remove them, and are part of backups. It also takes a
  team's or league's name to the lists on the Rules page, to rename it.
- **Why each channel is matched**: click a channel on the Channels page and every source says why it was
  matched ("Its id names the station, “KGO”") or wasn't (another country's channel, a different number,
  names not alike enough, or a tie), with a button to use the closest one anyway. It also says when the
  last build didn't use a source, and why.
- **Why a channel has its logo**: the logo picker says why Automatic uses the one it does, and not each of
  the others.
- **What each source says**: the same details show every source's own version of the listing,
  with the ones that weren't used.

### Changed

- Settings that switch a rule moved from Settings to the Rules page, next to what they change:
  Live and Premiere replacing New, how old a film can be and keep Premiere, dropping sponsors and
  their list, where event notes come from, and what ESPN fills in and marks. Your choices carry
  over, also from older backup files.
- The two ESPN settings are now a switch for each of their rules, so you can keep games marked Live
  without marking replays. Recognising college leagues and looking up rankings have their own too.
- **Full team names** moved from Settings to the Rules page too, as Team names. They now also help
  match your listings to ESPN's games, not only the `|fullteams` filter.
- **Auto-map match threshold** moved from Settings to the Channels page, as "How alike names must be",
  under "How auto-mapping matches channels". It shows what another number would add or drop before you save.

### Fixed

- The United Cup (tennis) and the World Juniors (hockey) are known by name: a United Cup game could be
  titled just "Group D".
- A description in Settings: TMDB does change a title that holds both the show and the episode.

## [0.3.7] - 2026-12-21

Daily soaps' episodes are no longer named by a date from TMDB.

### Fixed

- Daily soaps no longer take an episode name that's only a date from TMDB: "The Young and the
  Restless" read "S54E51 · Monday, December 21, 2026", and "General Hospital" a July date. They
  now read "S54E51".

## [0.3.6] - 2026-12-21

Matchup pictures for college schools ESPN names differently and for rugby teams named with their sponsors.

### Fixed

- College games whose schools ESPN names differently get their matchup picture again, not just
  the league's: "Appalachian State" (ESPN's "App State"), and "Grambling State", "Austin Peay
  State" and "Stephen F. Austin State" (ESPN's names leave out "State"). The Myrtle Beach Bowl
  showed only the College Football picture.
- United Rugby Championship games with sponsors in the team names ("DHL Stormers vs. 10bet
  Lions", "Hollywoodbets Sharks", "Zebre Parma") get their matchup picture, not just the
  league's: game-thumbs took those names for Benetton.

## [0.3.5] - 2026-12-20

The Premier League's games are named "English Premier League".

### Changed

- The Premier League is named "English Premier League": its games read "English Premier League
  Football" (or "… Soccer"), whatever the listing calls it ("Premier League", "EPL").

## [0.3.4] - 2026-12-19

Reruns marked New by every source are caught by the date in their description.

### Fixed

- A rerun whose description says when it's from ("From Dec. 7, 2019; host Jennifer Lopez") is
  a Repeat from that date, even when every source calls it New and dates it today: NBC's 10 PM
  "Saturday Night Live" showed as New and "First aired" today.

## [0.3.3] - 2026-12-19

Games named by their titles, super cups of their own, and alternate broadcasts named with their hosts.

### Added

- A title naming the game over a subtitle of just the teams is the game's note: EPG Guru's
  "2026 MLS Cup" over "New England Revolution at Vancouver Whitecaps FC" now shows as
  "MLS Soccer - MLS Cup". A note's year is left out in the year the game airs.
- The Italian, Spanish and Saudi Super Cups are competitions of their own: "Italian Super Cup
  Soccer: Internazionale vs. Lazio" was filed as a Serie A game.
- A league's game with the teams not listed yet takes its note from the subtitle: "Saudi Super
  Cup Football - Final", "NBA G League Basketball - Winter Showcase Cup".

### Fixed

- A broadcast named "with" its hosts ("Field Pass with The Pat McAfee Show CFP First Round")
  had the hosts taken as the round, and its "Show" made the game a show. It's now "College
  Football - CFP First Round (Field Pass with The Pat McAfee Show)".

## [0.3.2] - 2026-12-18

One game, one name: the same game on several channels says the same round on each.

### Changed

- The same game on several channels says what the game is on each of them: a listing that
  doesn't name the round (ESPNews's "Command Center: Indiana at BYU") takes it from the same
  game's listing on another channel ("CFP First Round" on ESPN), ahead of ESPN's own note.
- College Football Playoff rounds are shortened: "College Football Playoff First Round Game"
  becomes "CFP First Round".

### Fixed

- A broadcast's name joined to the round ("SkyCast+ CFP First Round") was all taken as the
  broadcast, so the title said "College Football - College Football Playoff First Round Game
  (SkyCast+ CFP First Round)". It's now "College Football - CFP First Round (SkyCast+)".
- An alternate broadcast whose name has a Sports Shows word ("Command Center", "Film Room") was
  sorted as a show, not the game it is.

## [0.3.1] - 2026-12-11

Newer logos: Gracenote's newest version of a channel's logo, or iptv-org's ahead of the sources'.

### Added

- **Use the newest Gracenote logos** (Settings › Guide, off by default). Sources often give an
  older version of a channel's Gracenote logo, from before the channel's look changed (TNT
  Sports 4's was still "BT Sport ESPN"). With this on, channels on Automatic get Gracenote's
  newest design, or, when that's hard to see on a dark guide (CBS's 2020 logo is only made for
  light backgrounds), the newest version made for dark backgrounds. Versions are looked up in
  the background and again weekly. The logo picker shows them beside iptv-org's logos. Logos you
  picked stay as they are.
- **Prefer iptv-org's logos** (Settings › Guide, off by default). For channels on Automatic,
  iptv-org's logo comes before the sources' own, except Gracenote's.
- A logo that one of the logo settings chose (newest Gracenote, preferred or filled in from
  iptv-org) has a dot in its corner on the Channels page and the Guide tab. The side panel, the
  logo picker and the logo's hover text name the setting, and the Channels page can show just
  those channels ("Logo from a logo setting").

### Changed

- The logo picker says where each logo comes from (the source as it gives it, or a newer
  version from Gracenote, with the year it was made and whether it's for dark or light
  backgrounds) and marks the one Automatic uses.

### Fixed

- An empty image, such as Gracenote's placeholder for a retired logo, counted as a logo that
  loads.
- A Gracenote logo made for light backgrounds was paired with the dark-background logo of the
  same version letter, but Gracenote numbers the two kinds separately (TNT Sports 4's light
  "ae" goes with the dark "ad"). They're now paired by when they were uploaded.

## [0.3.0] - 2026-12-11

Channel logos: choose each channel's logo, and get ones that are easy to see on a dark guide.

### Added

- **Channel logos on the Channels page.** A new Logo column opens a picker for each channel:
  - **Automatic** (the default), from its sources;
  - any of its sources' logos, one tile per image, naming every source that has it;
  - a match from [iptv-org](https://github.com/iptv-org/database);
  - an image you upload (PNG, JPEG, WebP or SVG, up to 2 MB);
  - an image address;
  - or no logo.

  Each choice is previewed on a dark and a light background, next to the logo Dispatcharr
  has for the channel now. A **Without a logo** filter finds the gaps.
- **Logos in the guide.** The guide file gives each channel its chosen logo. Players that get
  the guide through Dispatcharr show these once Dispatcharr applies logos from EPG Alligator's
  EPG source (an option on that source in Dispatcharr). EPG Alligator never changes
  Dispatcharr's own logos.
- **Logos on the Guide tab**, beside each channel's number and name. Long names now wrap onto
  two lines instead of being cut off.
- **Fill in missing logos from iptv-org** (Settings › Guide, on by default). A channel none of
  whose sources has a logo gets iptv-org's, matched by its sources' channel ids, or by name
  within their country. The list is downloaded about once a day.
- **Logos are checked in the background**, each one once and again weekly: does it load as an
  image, and can it be seen on a dark guide. The picker marks logos that are hard to see or
  don't load.
- Backups include logo choices and uploaded images.

### Changed

- **Automatic picks a logo that's easy to see.** A channel gets its best-ranked source's logo
  that shows up on a dark guide and loads. If none does, it gets the best-ranked one that loads.
  For a Gracenote logo made for light backgrounds, the version Gracenote makes for dark ones
  comes first. Logos you pick yourself are always kept as picked.
- The guide rebuilds by itself when the logo checks change a channel's logo, or when you change
  the iptv-org setting or the app's address.

### Upgrading

- Nothing to do. The first logo check runs about a minute and a half after the app starts. The
  app now uses Pillow to read images; it's included in the image.

## [0.2.1] - 2026-12-06

A schedule for rebuilds, a clearer ESPN tab and a tidier builds table.

### Added

- **Rebuild schedule as a cron expression** (Settings › Guide), in the guide's time zone. It
  comes with presets, a plain-English description and the next three runs. Schedules more often
  than every 5 minutes are refused. Your old "every N minutes" setting is converted to the
  nearest schedule, including in backup files.
- **Skip a scheduled build right after another** (on by default). A scheduled build is skipped
  when one finished in the last 15 minutes, or when one is running.
- Builds table: click a **failed** or **stopped** status to show or hide why.

### Changed

- **ESPN tab:** listings are grouped under the ESPN game they matched, in the order they first
  aired. Columns are ESPN game, Listing, When and What changed. A game's row shows the days its
  airings span and how many channels show it, plus a line that opens every airing.
- ESPN tab: a listing the source already marks as a repeat with its first-aired date now says
  so plainly.
- Builds table: "Took" is now **Duration**, "College" is **Leagues found** and "Replays" is
  **Replays marked**. Columns are spaced evenly, and the table scrolls instead of cutting off
  its headers.

### Fixed

- Builds cut short by a restart or crash showed as "running" forever. They now show as
  **stopped**, with the reason.
- Reading progress shows "120 MB of 311 MB" again, not raw byte counts, after new channels are
  mapped.

## [0.2.0] - 2026-12-06

Much faster source reading and builds, and forced refreshes.

### Added

- **Force full refresh** for one source, or for all of them: from the ▾ beside each source's
  Refresh and beside Refresh all. It downloads and reads the whole file even when it hasn't
  changed.
- **Premiere replaces New** (on by default): a listing marked Premiere isn't also marked New.
- Development images: `:dev` is built from every push to the dev branch, and shows its version
  as "dev · <commit>".

### Changed

- **Much faster reading and building.** Sources are scanned as raw text, and only mapped
  channels' programmes are parsed (a large US guide went from 70 s to about 8 s). Gzipped
  sources are unzipped alongside. Repeated sports matching is remembered between builds, so
  builds take about half as long, with an identical guide.
- New channels are mapped as soon as a source's channel list is read, so each download is read
  once.
- After channel or mapping changes, only the sources that gained a channel are read again.
- **Refresh all sources** moved from the Dashboard to the Sources page.
- The Formats page opens and switches between content types quicker, and stops showing
  remembered previews after ten minutes.

### Fixed

- Live games could land in **Classics** because of a category borrowed from another airing of
  the same title.
- Some EPGenius games had their matchup run into the description. It now becomes the subtitle
  when ESPN knows both teams.
- A channel mapped while its source was updating could go without programmes until the file
  changed.

## [0.1.0] - 2026-12-06

The first release: one accurate guide for your Dispatcharr channels, built from several XMLTV
sources.

### Added

- **Merges sources** by priority or by majority vote. Episode numbers, subtitles, descriptions
  and posters are filled in from the other sources, and the app keeps working from its last
  good copy when a source goes down.
- **Dispatcharr integration:** pick channels from Dispatcharr and map them to source channels,
  automatically or by hand. Optionally, the app adds itself as an EPG source and links every
  channel.
- **Formats you control:** content types (Games, Events, Replays, Classics, Movies, News, Kids,
  Series and your own), each with title, subtitle, description and artwork templates. They're
  edited with a live preview and saved in one go.
- **Sports:** leagues, teams, ranks and tournaments are read from listings and checked against
  ESPN, with [game-thumbs](https://github.com/sethwv/game-thumbs) matchup artwork.
- **TMDB** details for shows and movies, **backups** (export, import and a daily automatic
  copy), alerts, and a first-run setup wizard.

[Unreleased]: https://github.com/zwar098/EPG-Alligator/compare/v0.12.0...HEAD
[0.12.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.11.1...v0.12.0
[0.11.1]: https://github.com/zwar098/EPG-Alligator/compare/v0.11.0...v0.11.1
[0.11.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.8.3...v0.9.0
[0.8.3]: https://github.com/zwar098/EPG-Alligator/compare/v0.8.2...v0.8.3
[0.8.2]: https://github.com/zwar098/EPG-Alligator/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/zwar098/EPG-Alligator/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.3.7...v0.4.0
[0.3.7]: https://github.com/zwar098/EPG-Alligator/compare/v0.3.6...v0.3.7
[0.3.6]: https://github.com/zwar098/EPG-Alligator/compare/v0.3.5...v0.3.6
[0.3.5]: https://github.com/zwar098/EPG-Alligator/compare/v0.3.4...v0.3.5
[0.3.4]: https://github.com/zwar098/EPG-Alligator/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/zwar098/EPG-Alligator/compare/v0.3.2...v0.3.3
[0.3.2]: https://github.com/zwar098/EPG-Alligator/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/zwar098/EPG-Alligator/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/zwar098/EPG-Alligator/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/zwar098/EPG-Alligator/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/zwar098/EPG-Alligator/releases/tag/v0.1.0
