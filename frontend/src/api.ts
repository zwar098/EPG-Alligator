// Thin fetch wrapper plus the shapes the backend returns.

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// Requests that never start background work.
const QUIET_PATHS = ["/api/formats/preview", "/api/formats/check", "/api/backup/preview", "/api/auth/", "/api/dispatcharr/test", "/api/address/", "/api/alerts/"];

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, credentials: "same-origin", headers: { "X-EPG-Alligator": "1" } }; // says it's this app's page (guard.py)
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  const res = await fetch(path, init);
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    // A web page or plain text, as from a proxy: the status says what happened.
    if (res.ok) throw new ApiError(res.status, "The app gave an answer this page can't read");
  }
  if (!res.ok) {
    const detail = data?.detail;
    const msg = typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map((d) => d.msg).join("; ") : res.statusText;
    if (res.status === 401 && path !== "/api/auth/login") window.dispatchEvent(new Event("epgagg:unauthorized"));
    throw new ApiError(res.status, msg || `Request failed (${res.status})`);
  }
  // A change may have queued background work; let the activity indicator look right away.
  if (method !== "GET" && !QUIET_PATHS.some((p) => path.startsWith(p))) window.dispatchEvent(new Event("epgagg:changed"));
  return data as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
};

export type Status = { version: string; setup_complete: boolean; auth_enabled: boolean; authenticated: boolean; tmdb_enabled: boolean; espn_enabled: boolean; logo_background: LogoBackground };

export type EspnGame = {
  id: string;
  league: string | null;
  home: string;
  away: string;
  start: number | null;
  note: string | null;
  url: string | null;
};

export type EspnListing = {
  id: number;
  channel: string;
  number: string | null;
  start: number;
  stop: number;
  kind: "teams" | "encore" | "replay" | "live" | "college" | "unchanged";
  college: string | null;
  title: string | null;
  sub_title: string | null;
  before: { title: string | null; sub_title: string | null } | null;
  after: { title: string | null; sub_title: string | null } | null;
  changed: string[];
  original_air_date: string | null;
  year: string | null;
  game: EspnGame | null;
  encore_of: number | null;
  reasons: { check: "tba" | "replay"; code: string; text: string }[];
};

export type TmdbTitle = {
  key: string;
  title: string;
  media: "tv" | "movie";
  status: "matched" | "not_found" | "skipped" | "error" | "pending";
  pinned: boolean;
  tmdb_id: number | null;
  tmdb_name: string | null;
  tmdb_year: number | null;
  poster: string | null;
  url: string | null;
  listings: number;
  types: string[];
  seen_at: number;
};

export type TmdbResult = {
  id: number;
  media: "tv" | "movie";
  name: string;
  year: number | null;
  overview: string;
  countries: string[];
  poster: string | null;
  url: string;
};

export type Settings = {
  auth_enabled: boolean;
  auth_username: string;
  dispatcharr_url: string;
  dispatcharr_auth_mode: "api_key" | "password";
  dispatcharr_username: string;
  has_dispatcharr_api_key: boolean;
  has_dispatcharr_password: boolean;
  dispatcharr_sync_minutes: number;
  guide_days: number;
  guide_past_hours: number;
  build_cron: string;
  skip_build_if_recent: boolean;
  logo_fill_iptv: boolean;
  logo_newest_gracenote: boolean;
  logo_prefer_iptv: boolean;
  logo_stations: boolean;
  auto_backup: boolean;
  backup_day: string; // "daily", or the day of a weekly one: "sun" … "sat"
  backup_time: string; // "03:00"
  backup_keep: number;
  backup_secrets: boolean;
  update_copy_days: number; // 0: never deleted
  logo_background: LogoBackground;
  max_parallel_downloads: number;
  merge_mode: "priority" | "majority";
  title_similarity: number;
  min_overlap: number;
  min_gap_fill_minutes: number;
  description_strategy: "priority" | "longest";
  flag_strategy: "any" | "priority";
  auto_map_threshold: number;
  public_base_url: string;
  auto_assign_enabled: boolean;
  auto_assign_overwrite: boolean;
  ignore_teamarr_created: boolean;
  ignore_teamarr_guides: boolean;
  dispatcharr_epg_source_name: string;
  auto_assign_last?: AutoAssignResult | null;
  /** Dispatcharr channel id -> the guide entry it had before auto-assign relinked it. */
  auto_assign_previous?: Record<string, number | null>;
  gamethumbs_base_url: string;
  matchup_style: "listing" | "sport";
  rank_style: "hash" | "no";
  sport_naming: "viewer" | "league";
  tmdb_enabled: boolean;
  has_tmdb_api_key: boolean;
  tmdb_language: string;
  tmdb_types: string[];
  tmdb_artwork: "poster" | "landscape" | "none";
  tmdb_always_artwork: boolean;
  tmdb_prefer_details: boolean;
  timezone: string;
  has_notify_urls: boolean;
  alert_down_hours: number;
  alert_guide_left_hours: number;
  alert_reminder_hours: number;
  [key: string]: unknown;
};

export type AlertsInfo = {
  urls: number;
  services: string[];
  last: { at: number; ok: boolean; message: string } | null;
};

export type AutoAssignResult = {
  at: number;
  assigned?: number;
  already_linked?: number;
  skipped_existing?: number;
  not_in_dispatcharr_guide?: number;
  /** Set when it was undone instead: how many channels got their previous guide back. */
  restored?: number;
  error?: string;
};

export type Source = {
  id: number;
  name: string;
  kind: "url" | "file";
  location: string;
  enabled: boolean;
  priority: number;
  refresh_hours: number;
  stale_after_hours: number;
  time_offset_minutes: number;
  user_agent: string | null;
  status: string;
  stale: boolean;
  last_attempt_at: number | null;
  last_success_at: number | null;
  last_error: string | null;
  channel_count: number;
  programme_count: number;
  data_start: number | null;
  data_end: number | null;
  content_changed_at: number | null;
  failing_since: number | null; // the current outage's start
  fail_count: number;
  retry_at: number | null; // next early retry after a failure
  next_check_at: number | null; // by its schedule, or that retry if sooner
  acknowledged: boolean; // the user acknowledged the outage: no reminders
  /** Channels in the guide with it first in their list, and with it lower (only from the list of sources). */
  used_by?: { first: number; backup: number };
  // Set when the source is linked to a Dispatcharr EPG source.
  dispatcharr: { linked: boolean; notice: null | "url_changed" | "gone"; new_url?: string; dispatcharr_name?: string } | null;
};

export type Mapping = {
  source_id: number;
  source_name: string;
  xmltv_id: string;
  names: string[];
  rank: number;
  auto: boolean;
};

export type Channel = {
  id: number;
  dispatcharr_id: number;
  name: string;
  number: number | null;
  group: string | null;
  tvg_id: string | null;
  epg_data_id: number | null;
  selected: boolean;
  output_id: string;
  ignored: string | null;
  /** Mapped by hand: background auto-mapping and source reordering leave it alone. */
  manual: boolean;
  mappings: Mapping[];
  logo?: ChannelLogo;
};

/** A channel's logo choice (see backend logos.py); null is automatic. */
/** Why a channel is mapped to a source, or isn't. */
export type MappingWhy = {
  source_id: number;
  source_name: string;
  xmltv_id: string | null; // what it's mapped to; null: not mapped to this source
  text: string;
  build: string | null; // why the last build didn't use it
  candidates: { source_id: number; xmltv_id: string; names: string[]; icon: string | null }[]; // what it could be, when not mapped
};

/** What another match threshold would do. */
type NameMatch = { channel: string; source: string; name: string; xmltv_id: string; score: number | null };
export type MatchPreview = { names: number; lowest: number | null; added: NameMatch[]; lost: NameMatch[] };

export type LogoChoice =
  | { kind: "source"; source_id: number; xmltv_id: string; twin?: LogoTwin }
  | { kind: "upload"; file: string }
  | { kind: "url" | "iptv"; url: string }
  | { kind: "none" };

/** The logo the guide gives a channel, and how it got it. */
export type LogoVia = "newest" | "newest_dark" | "newest_light" | "station" | "prefer_iptv" | "fill" | null;

/** The player's guide the logos are for. */
export type LogoBackground = "dark" | "light";

/** A Gracenote logo's version for dark backgrounds (true) or light ones. */
export type LogoTwin = boolean | "light";

export type ChannelLogo = {
  url: string | null;
  how: "auto" | "source" | "upload" | "url" | "iptv" | "fill" | "none" | "missing";
  note: string | null;
  /** The logo setting that gave it in place of its sources' own. */
  via: LogoVia;
  choice: LogoChoice | null;
};

/** What checking a logo found: whether it loads, and whether it's hard to see on a dark guide, or a light one. */
export type LogoCheck = { ok: boolean; dark: boolean | null; light?: boolean | null; at: number } | null;

export type IptvLogo = { url: string; width: number | null; height: number | null; format: string | null; feed: string | null; channel: string; name: string; match: "id" | "name"; check: LogoCheck; why: string | null };

export type LogoChoices = {
  choice: LogoChoice | null;
  current: ChannelLogo;
  /** What automatic gives it. */
  auto: ChannelLogo;
  /** One per image, best-ranked first, naming every source that has it; `twin`: a Gracenote logo's version for
   * the guide's background; `newest`: a Gracenote logo's newest version (with "Use the newest Gracenote logos" on). */
  sources: {
    url: string;
    source_id: number;
    xmltv_id: string;
    /** How it relates to the logo the source gives: that logo, its twin for the guide's background, Gracenote's newest
     * design, or the newest Gracenote made for dark (or light) backgrounds when that's an older design. */
    kind: "given" | "twin" | "newest" | "newest_dark" | "newest_light";
    twin: LogoTwin;
    newest: boolean;
    gracenote: boolean;
    /** When Gracenote uploaded it (Unix time); its series: made for dark ("d") or light ("l") backgrounds. */
    uploaded: number | null;
    series: "d" | "l" | null;
    why: string | null; // why automatic uses it, or not
    check: LogoCheck;
    sources: { id: number; name: string; rank: number; enabled: boolean }[];
  }[];
  unmapped: { source_id: number; name: string; rank: number }[];
  iptv: IptvLogo[];
  iptv_list: { channels: number; fetched_at: number | null };
  /** Its local station's own, from tv-logos; `name`: the call sign. */
  stations: { url: string; name: string; check: LogoCheck; why: string | null }[];
  background: LogoBackground;
  dispatcharr: string | null;
  fill: boolean;
  newest: boolean;
  prefer_iptv: boolean;
  has_address: boolean;
};

export type IgnoredSummary = { count: number; reasons: Record<string, number> };

export type DispatcharrSource = {
  id: number;
  name: string;
  source_type: string;
  url: string;
  is_active: boolean;
  refresh_interval: number;
  status: string;
  entries: number | null;
  file: boolean;
  importable: boolean;
  reason: string | null;
  source_id: number | null;
};

export type ImportMapping = "manual" | "unfilled" | "all";

export type SourceChannel = { source_id: number; xmltv_id: string; names: string[]; icon: string | null; score: number };

export type Build = {
  id: number;
  status: string;
  started_at: number;
  finished_at: number | null;
  channels: number;
  programmes: number;
  message: string | null;
  warnings: string[];
  /** What ESPN and TMDB filled in; a count is null when that lookup was turned off. */
  stats: { tba: number | null; college: number | null; replays: number | null; tmdb: number | null } | null;
};

export type Dashboard = {
  sources: Pick<Source, "id" | "name" | "enabled" | "status" | "stale" | "last_success_at" | "last_error" | "channel_count" | "failing_since" | "retry_at" | "acknowledged">[];
  builds: Build[];
  selected_channels: number;
  mapped_channels: number;
  activity: { job: string; since: number }[];
  output_url: string;
  auto_assign_enabled: boolean;
  auto_assign_last: AutoAssignResult | null;
  dispatcharr_last_sync: number | null;
  merge_mode: string;
  update_problem: { version: string; error: string } | null;
};

export type FormatType = {
  id: string;
  name: string;
  // Each type has only the rules it uses: sports types categories plus words (Events, Classics,
  // Sports Shows), a title pattern (Games) and a highlights length (Games, Events); Other only
  // categories (paid programming); every other type categories, title_pattern and has_episode.
  // The replays types have no rules; Classics also has its switch and age in seasons.
  rules: {
    categories?: string[];
    title_pattern?: string;
    has_episode?: boolean;
    words?: string[];
    short_minutes?: number;
    enabled?: boolean;
    seasons?: number;
  };
  templates: { title: string; sub_title: string; desc: string; icon: string };
  /** Games, Events and Classics: the game-thumbs URL builder's setup; null when the type writes its own Artwork URL. */
  art?: ArtSetup | null;
  /** Those types: whether game-thumbs artwork is used at all. Off keeps `art` and the Artwork URL for later. */
  thumbs?: boolean;
  options: Record<string, boolean>;
  extra_category: string;
};

export type ArtImage = "thumb" | "cover" | "logo";

export type ArtSetup = {
  image: ArtImage;
  /** League and teams checked with game-thumbs, as {thumb_path}. */
  auto: boolean;
  league: string;
  team1: string;
  team2: string;
  /** game-thumbs options; one left out uses game-thumbs' default. */
  params: Partial<{ aspect: string; style: number; logo: boolean; badge: string; mode: string; size: number; trim: boolean; variant: string; fallback: boolean }>;
};

export type Formats = { types: FormatType[] };

export type FormatsResponse = {
  formats: Formats;
  defaults: Formats;
  variables: Record<string, string>;
  /** The variables as the Formats page lists them; `artwork` ones are only for the Artwork URL. */
  variable_groups: { name: string; variables: string[]; artwork: boolean }[];
  filters: Record<string, string>;
  options: Record<string, string>;
  styles: FormatStyles;
};

/** Settings on the Formats page, saved with the formats. */
export type FormatStyles = Pick<Settings, "sport_naming" | "matchup_style" | "rank_style" | "gamethumbs_base_url">;

export type PreviewFields = { title?: string | null; sub_title?: string | null; desc?: string | null; icon?: string | null; categories?: string[] | null };

export type PreviewResponse = {
  counts: Record<string, number>;
  samples: {
    channel: string;
    start: number;
    stop: number;
    why?: string;
    before: PreviewFields;
    after: PreviewFields;
    variables: Record<string, unknown>;
    /** The game-thumbs URL the type's URL builder makes for this listing. */
    art?: string | null;
  }[];
  problems: string[];
  scanned?: number;
};

export type GuideProgramme = {
  id: number;
  start: number;
  stop: number;
  type: string | null;
  title: string | null;
  sub_title: string | null;
  season: number | null;
  episode: number | null;
  is_new: boolean | null;
  is_live: boolean | null;
  is_premiere: boolean | null;
  previously_shown: boolean | null;
  categories: string[] | null;
};

export type GuideData = {
  start: number;
  end: number;
  q_named: boolean; // the search names a channel; if not, all are here
  channels: { id: number; name: string; number: number | null; group: string | null; logo: string | null; logo_via: LogoVia; programmes: GuideProgramme[] }[];
};

/** Listings found by title or subtitle, soonest first (backend/app/search.py). */
export type GuideSearch = {
  q: string;
  total: number;
  rows: (Pick<GuideProgramme, "start" | "stop" | "title" | "sub_title" | "is_new" | "is_live" | "is_premiere" | "previously_shown"> & {
    channels: { id: number; channel_id: number; name: string; number: number | null }[]; // id: the listing's, on this channel
  })[];
};

/** One step in how a listing was made (backend/app/history.py). */
export type HistoryStep = {
  rule: string;
  label: string; // what it's about: "Replay"
  name: string; // the rule's, as on the Rules page
  text: string; // what it did
  note: string; // why, or where from; may be empty
  changes: { field: string; before: unknown; after: unknown }[];
  setting: { label: string; to: string } | null;
  skippable: boolean; // a fix can keep the rule off this show
  /** game-thumbs: league, team, the name asked for and its answer ("ok", "missing", "wrong"). */
  tried: [string, string, string, string | null][];
};

export type Rule = {
  id: string;
  name: string;
  about: string;
  setting: { label: string; to: string } | null; // null: always on
  on: boolean | null; // as last saved; null when nothing turns it off
  switch: RuleSwitch | null; // changed on the Rules page itself
  count: number | null; // listings in the last build; null: every listing
  points: string[];
  steps: string[]; // numbered, after the points
  lists: RuleList[];
};

export type RuleList = { label: string; items: string[]; groups?: { label: string; items: string[] }[] }; // the items again, in groups

export type RuleSwitch = {
  off: string | null; // what happens with it off; null: it has no switch
  sentence: string | null; // the rule in a sentence, with {key} where something can be edited
  numbers: { key: string; label: string; min: number; max: number; default: number }[];
  choices: { key: string; label: string; options: { value: string; label: string }[] }[];
  tables: { key: string; label: string; noun: string; hint: string }[]; // the league names
  texts: { key: string; label: string; noun: string; hint: string; example: string; default: string }[]; // lists, one entry per line
};

/** What the Rules page edits, by key: the rules switched off, the limits and choices, the leagues, and the lists as text. */
export type RuleSettings = { rules_off: string[]; league_names: LeagueRow[] } & Record<string, string | number | string[] | LeagueRow[]>;

/** A league changed on the Rules page: `name` is the user's ("" for its own), `sport` whether it goes after it. */
export type LeagueRow = { league: string; name: string; sport: boolean };

/** What a row makes the formats show. `sport`: the one that can be added; null when this league never has one. */
export type LeagueShows = { known: boolean; name: string | null; title: string | null; sport: string | null };

export type RulesData = {
  settings: RuleSettings;
  listings: number;
  built: number | null;
  counted: boolean; // false: built before listings kept their steps
  fixes: SavedFix[];
  types: { id: string; name: string }[];
  groups: { id: string; name: string; about: string; rules: Rule[] }[];
};

/** An exception for one show: always sorted as `type`, or the rule `skip` isn't used on it. */
export type Fix = {
  title: string;
  teams: [string, string] | null; // null: every listing with the title
  channel: { id: number; uuid: string | null; name: string } | null; // null: every channel
  type?: string;
  skip?: string;
};
export type SavedFix = Fix & { key: string; count: number }; // count: the guide's listings it's for

/** What a listing's fix window offers. */
export type FixOptions = {
  title: string;
  teams: [string, string] | null;
  channel: NonNullable<Fix["channel"]>;
  counts: { teams: boolean; channel: boolean; count: number }[];
  types: { id: string; name: string }[];
  type: string | null; // how it's sorted now
  rules: { id: string; name: string }[]; // applied to it, and can be skipped
  names: { league: string | null; teams: string[] };
  fixes: (Fix & { key: string })[]; // already made for it
};

/** What unsaved rule changes would do. "picture_unsure" isn't a change: game-thumbs hasn't been asked yet. */
export type FieldChange = { field: string; before: unknown; after: unknown };
export type TriedListing = { channel: string | null; start: number; stop: number; title: string | null; sub_title: string | null; changes: FieldChange[] };
export type RuleTrial = {
  listings: number;
  changed: number;
  fields: { field: string; count: number; more: number; values: { before: unknown; after: unknown; count: number; at: number[] }[] }[];
  changes: TriedListing[]; // "at" points into it
};

/** Leagues in the last build's guide, and the titles of its games without one. */
export type GuideLeagues = Record<"names" | "without", { name: string; count: number }[]>;

export type RuleListings = {
  titles: { title: string; count: number; airings: { id: number; channel: string; start: number; sub_title: string | null }[] }[];
};

export type SourceVersions = {
  newer: boolean; // a source updated after the last build
  rows: {
    source: string;
    used: boolean;
    state: "off" | "stale" | null;
    start: number | null;
    stop: number | null;
    title: string | null;
    sub_title: string | null;
    desc: string | null;
    is_new: boolean | null;
    is_live: boolean | null;
    is_premiere: boolean | null;
    previously_shown: boolean | null;
  }[];
};

export type ProgrammeDetail = {
  history: HistoryStep[] | null; // null: built before histories were kept
  checked: string[];
  versions: SourceVersions;
  id: number;
  start: number;
  stop: number;
  channel: string | null;
  data: Record<string, unknown>;
  output: PreviewFields;
  type: string | null;
  why?: string | null;
  provenance: Record<string, string>;
  sources: string[];
  method: string | null;
};

export type ActivityTask = {
  id: number;
  key: string;
  label: string;
  started_at: number;
  parent: string | null;
  stage: string;
  done: number | null;
  total: number | null;
  unit: string;
  finished_at: number | null;
  ok: boolean | null;
  message: string | null;
  warnings: number;
};

export type ActivityData = {
  now: number;
  running: ActivityTask[];
  recent: ActivityTask[];
  pending: { id: string; label: string; at: number | null }[]; // at: null while waiting for source updates
  next_build_at: number | null;
  last_build: {
    id: number;
    status: string;
    finished_at: number | null;
    channels: number;
    programmes: number;
    message: string | null;
    warnings: number;
  } | null;
};
