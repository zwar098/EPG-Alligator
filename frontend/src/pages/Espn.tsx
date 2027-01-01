import { Fragment, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { EspnGame, EspnListing, Status } from "../api";
import { useBuildFinished } from "../components/Activity";
import { Badge, ErrorNote, PageHeader, SearchInput, fmtTime, useApi } from "../components/ui";
import { ProgrammeModal } from "./Guide";

// What ESPN did in the last build: games it filled in, replays and live games it marked, college games it
// recognised, and the games it checked but left alone. Read-only: it reflects the last build.

type Filter = "changed" | "teams" | "replay" | "live" | "college" | "unchanged";
const FILTERS: { value: Filter; label: string }[] = [
  { value: "changed", label: "All changes" },
  { value: "teams", label: "Teams filled" },
  { value: "replay", label: "Replays" },
  { value: "live", label: "Live" },
  { value: "college", label: "College" },
  { value: "unchanged", label: "Not changed" },
];
const PAGE = 150;

function matches(l: EspnListing, f: Filter): boolean {
  switch (f) {
    case "changed":
      return l.kind !== "unchanged";
    case "teams":
      return l.kind === "teams" || l.kind === "encore";
    case "replay":
      return l.kind === "replay";
    case "live":
      return l.kind === "live" || l.changed.includes("is_live");
    case "college":
      return !!l.college;
    case "unchanged":
      return l.kind === "unchanged";
  }
}

/** A row of the table: one listing, or the airings of one ESPN game (in order, the first airing first). */
type Row = { key: string; listings: EspnListing[] };

export default function Espn() {
  const status = useApi<Status>("/api/status");
  const data = useApi<{ listings: EspnListing[] }>("/api/espn/listings");
  useBuildFinished(data.reload);
  const [filter, setFilter] = useState<Filter>("changed");
  const [channel, setChannel] = useState("");
  const [reason, setReason] = useState("");
  const [q, setQ] = useState("");
  const [group, setGroup] = useState(true);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [limit, setLimit] = useState(PAGE);
  const [detail, setDetail] = useState<number | null>(null);

  const all = data.data?.listings ?? [];
  const channels = useMemo(() => [...new Set(all.map((l) => l.channel))].sort((a, b) => a.localeCompare(b)), [all]);
  const reasons = useMemo(() => {
    const seen = new Map<string, number>();
    for (const l of all) for (const r of l.reasons) if (l.kind === "unchanged") seen.set(r.text, (seen.get(r.text) ?? 0) + 1);
    return [...seen.entries()].sort((a, b) => b[1] - a[1]);
  }, [all]);

  const shown = all.filter(
    (l) =>
      matches(l, filter) &&
      (!channel || l.channel === channel) &&
      (filter !== "unchanged" || !reason || l.reasons.some((r) => r.text === reason)) &&
      (!q || searchText(l).includes(q.toLowerCase())),
  );
  const rows: Row[] = useMemo(() => {
    const out: Row[] = [];
    const byGame = new Map<string, Row>();
    for (const l of shown) {
      // Listings come in airing order, so a game's row sits where its first airing would.
      const id = group && l.game?.id;
      if (!id) {
        out.push({ key: `p${l.id}`, listings: [l] });
        continue;
      }
      const row = byGame.get(id);
      if (row) row.listings.push(l);
      else {
        const r = { key: `g${id}`, listings: [l] };
        byGame.set(id, r);
        out.push(r);
      }
    }
    return out;
  }, [shown, group]);

  const ready = !!data.data; // until then there's nothing to count
  const count = (f: Filter) => (ready ? all.filter((l) => matches(l, f)).length : "–");
  const replays = all.filter((l) => l.kind === "replay");
  const games = new Set(replays.map((l) => l.game?.id).filter(Boolean)).size;
  const encores = all.filter((l) => l.kind === "encore").length;
  const pick = (f: Filter) => (setFilter(f), setLimit(PAGE), setReason(""));
  const toggle = (key: string) =>
    setOpen((s) => {
      const n = new Set(s);
      n.has(key) ? n.delete(key) : n.add(key);
      return n;
    });

  return (
    <>
      <PageHeader
        title="ESPN"
        subtitle="What ESPN changed in the last guide build. Click a listing for details."
      />
      <ErrorNote error={data.error} />
      {status.data && !status.data.espn_enabled && (
        <div className="note">
          ESPN lookups are turned off, so builds don't check games. Turn them on in <Link to="/rules#espn_teams">Rules</Link>.
        </div>
      )}

      <div className="cards">
        <div className="card">
          <span className="card-label">Teams filled in</span>
          <span className="card-value">{count("teams")}</span>
          <span className="muted small">games listed as “Teams TBA” that now show their teams{encores ? `, ${encores} of them repeats` : ""}</span>
        </div>
        <div className="card">
          <span className="card-label">Replays marked</span>
          <span className="card-value">{ready ? replays.length : "–"}</span>
          <span className="muted small">
            listings ESPN identified as replays{ready && `, from ${games} game${games === 1 ? "" : "s"}`}
          </span>
        </div>
        <div className="card">
          <span className="card-label">Live games marked</span>
          <span className="card-value">{count("live")}</span>
          <span className="muted small">listings matched to a live game on ESPN's schedule</span>
        </div>
        <div className="card">
          <span className="card-label">College leagues added</span>
          <span className="card-value">{count("college")}</span>
          <span className="muted small">listings missing a league that ESPN filled in</span>
        </div>
        <div className="card">
          <span className="card-label">Not changed</span>
          <span className="card-value">{count("unchanged")}</span>
          <span className="muted small">no change needed, or no clear match</span>
        </div>
      </div>

      <div className="toolbar">
        <SearchInput value={q} onChange={(v) => (setQ(v), setLimit(PAGE))} placeholder="Search listings and teams" />
        <div className="seg">
          {FILTERS.map((f) => (
            <button key={f.value} className={`seg-btn ${filter === f.value ? "active" : ""}`} onClick={() => pick(f.value)}>
              {f.label} <span className="muted small">{count(f.value)}</span>
            </button>
          ))}
        </div>
        <select value={channel} onChange={(e) => (setChannel(e.target.value), setLimit(PAGE))}>
          <option value="">All channels</option>
          {channels.map((c) => (
            <option key={c} value={c}>{c}</option>
          ))}
        </select>
        {filter === "unchanged" && (
          <select value={reason} onChange={(e) => (setReason(e.target.value), setLimit(PAGE))}>
            <option value="">Any reason</option>
            {reasons.map(([r, n]) => (
              <option key={r} value={r}>
                {r} ({n})
              </option>
            ))}
          </select>
        )}
        {filter !== "unchanged" && (
          <label className="row gap-sm small nowrap">
            <input type="checkbox" checked={group} onChange={(e) => setGroup(e.target.checked)} /> Group by ESPN game
          </label>
        )}
      </div>

      <div className="table-wrap">
        <table className="table espn-table">
          <thead>
            <tr>
              <th style={{ width: 210 }}>When</th>
              {filter !== "unchanged" && <th>ESPN game</th>}
              <th>Listing</th>
              <th>{filter === "unchanged" ? "Why nothing changed" : "What changed"}</th>
              <th aria-label="Details" />
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, limit).map((row) =>
              row.listings.length > 1 ? (
                <Fragment key={row.key}>
                  <tr className="espn-group" onClick={() => toggle(row.key)} title="Show or hide each airing">
                    <td>
                      <Airings listings={row.listings} open={open.has(row.key)} />
                    </td>
                    <td>
                      <Game game={row.listings[0].game} />
                    </td>
                    <td>
                      <Listing l={row.listings[0]} />
                    </td>
                    <td>
                      <ChangeBadges badges={unique(row.listings.flatMap((l) => changeBadges(l)))} />
                    </td>
                    <td />
                  </tr>
                  {open.has(row.key) && (
                    <tr className="espn-airings-row">
                      <td colSpan={filter === "unchanged" ? 4 : 5}>
                        <AiringCards listings={row.listings} onOpen={setDetail} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ) : (
                <ListingRow key={row.key} l={row.listings[0]} showGame={filter !== "unchanged"} onOpen={setDetail} />
              ),
            )}
          </tbody>
        </table>
        {data.data && rows.length === 0 && (
          <p className="muted" style={{ padding: 12 }}>
            {!ready ? (data.error ? "" : "Loading…") : all.length === 0 ? "Nothing from ESPN yet. Listings appear here after a guide build with ESPN lookups turned on." : "No listings match."}
          </p>
        )}
        {rows.length > limit && (
          <p style={{ padding: 12 }}>
            <button className="btn small" onClick={() => setLimit((n) => n + PAGE)}>
              Show more ({rows.length - limit} left)
            </button>
          </p>
        )}
      </div>
      <p className="muted small">Game data from ESPN's public scoreboards. Not affiliated with or endorsed by ESPN.</p>

      {detail !== null && <ProgrammeModal id={detail} onClose={() => setDetail(null)} />}
    </>
  );
}

/** When a listing airs, and where: the same two lines for every row. */
function When({ l }: { l: EspnListing }) {
  return (
    <>
      <span className="nowrap">
        {whenOf(l.start)}
      </span>
      <div className="muted small">
        {l.number && `${l.number} `}
        {l.channel}
      </div>
    </>
  );
}


const DAY = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const DAY_AND_YEAR = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" });

/** "Jan 1": this page's dates go without the weekday. */
const dayOf = (epoch: number) => DAY.format(new Date(epoch * 1000));
const whenOf = (epoch: number) => `${dayOf(epoch)} at ${fmtTime(epoch)}`;

/** The day a game was played, with the year unless it's this one: a replay can be of any. */
function gameDay(epoch: number): string {
  const day = new Date(epoch * 1000);
  return day.getFullYear() === new Date().getFullYear() ? DAY.format(day) : DAY_AND_YEAR.format(day);
}

/** The days a game's airings span ("Dec 6 – 13", or "Dec 6" for one day), where they are
 * (the channel, or how many), and how many airings, to open them. Nothing that holds for only some. */
function Airings({ listings, open }: { listings: EspnListing[]; open: boolean }) {
  const first = listings[0];
  const last = listings[listings.length - 1];
  const oneDay = dayOf(first.start) === dayOf(last.start);
  const channels = new Set(listings.map((l) => l.channel)).size;
  return (
    <>
      <span className="nowrap">
        {oneDay ? dayOf(first.start) : DAY.formatRange(new Date(first.start * 1000), new Date(last.start * 1000))}
      </span>
      <div className="muted small">{channels > 1 ? `${channels} channels` : `${first.number ? `${first.number} ` : ""}${first.channel}`}</div>
      <button type="button" className="link-btn small espn-airings" aria-expanded={open}>
        {open ? "▾" : "▸"} {listings.length} airings
      </button>
    </>
  );
}

function searchText(l: EspnListing): string {
  const g = l.game;
  return [l.title, l.sub_title, l.before?.sub_title, l.before?.title, l.channel, g?.home, g?.away, g?.league, g?.note, l.college]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

/** The airings of a game opened in the table, each card as wide as the widest. What they're called is on
 * all of them where one isn't called what the game's row (the first listing) says, and on none otherwise. */
function AiringCards({ listings, onOpen }: { listings: EspnListing[]; onOpen: (id: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const main = listings[0];
  const named = listings.some((l) => l !== main && ((l.before && l.after) || l.title !== main.title || l.sub_title !== main.sub_title));

  // CSS can't size wrapping cards by the widest, so measure them, again whenever there's more or less room.
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    let room = -1;
    const fit = () => {
      if (el.clientWidth === room) return;
      room = el.clientWidth;
      el.style.removeProperty("--card");
      const widest = Math.max(...Array.from(el.children, (c) => c.getBoundingClientRect().width));
      el.style.setProperty("--card", `${widest}px`);
    };
    fit();
    const watch = new ResizeObserver(fit);
    watch.observe(el);
    return () => watch.disconnect();
  }, [listings]);

  return (
    <div className="airing-cards" ref={box}>
      {listings.map((l) => (
        <AiringCard key={l.id} l={l} named={named} onOpen={onOpen} />
      ))}
    </div>
  );
}

/** One airing: when, where and what changed, and what it's called if `named`. */
function AiringCard({ l, named, onOpen }: { l: EspnListing; named: boolean; onOpen: (id: number) => void }) {
  return (
    <button
      type="button"
      className="airing-card"
      onClick={() => onOpen(l.id)}
      title="Show the listing's details"
      aria-label={`View listing: ${l.sub_title || l.title}, ${dayOf(l.start)}, ${fmtTime(l.start)}, ${l.channel}`}
    >
      <div>
        <When l={l} />
      </div>
      {named && (
        <div>
          <Listing l={l} />
        </div>
      )}
      <Changes l={l} />
    </button>
  );
}

function ListingRow({ l, showGame, onOpen }: { l: EspnListing; showGame: boolean; onOpen: (id: number) => void }) {
  return (
    <tr className="espn-row" onClick={() => onOpen(l.id)} title="Show the listing's details">
      <td>
        <When l={l} />
      </td>
      {showGame && <td><Game game={l.game} /></td>}
      <td>
        <Listing l={l} />
      </td>
      <td>
        <Changes l={l} />
      </td>
      <td className="espn-view">
        {/* The click reaches the row, which opens the listing. */}
        <button type="button" className="link-btn small nowrap" aria-label={`View listing: ${l.sub_title || l.title}, ${dayOf(l.start)}, ${fmtTime(l.start)}`}>
          <span className="espn-view-words">View listing </span>›
        </button>
      </td>
    </tr>
  );
}

function Listing({ l }: { l: EspnListing }) {
  if (l.before && l.after) {
    const field = l.before.sub_title !== l.after.sub_title ? "sub_title" : "title";
    return (
      <>
        <span>{field === "title" ? l.after.title : l.title}</span>
        <div className="small">
          <s className="muted">{l.before[field]}</s> → {l.after[field]}
        </div>
      </>
    );
  }
  return (
    <>
      <span>{l.title}</span>
      {l.sub_title && <div className="small">{l.sub_title}</div>}
    </>
  );
}

function Game({ game }: { game: EspnGame | null }) {
  if (!game) return <span className="muted small">—</span>;
  const name = `${game.away} at ${game.home}`;
  return (
    <>
      {game.url ? (
        <a href={game.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
          {name}
        </a>
      ) : (
        name
      )}
      <div className="muted small">
        {[game.league, game.note, game.start ? `${gameDay(game.start)} at ${fmtTime(game.start)}` : null].filter(Boolean).join(" · ")}
      </div>
    </>
  );
}

function aired(day: string): string {
  return new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

type ChangeBadge = { text: string; tone: "ok" | "info" | "muted"; title?: string };

/** What ESPN changed on a listing, as badges. */
function changeBadges(l: EspnListing): ChangeBadge[] {
  const live = l.kind === "live" || l.changed.includes("is_live");
  const out: ChangeBadge[] = [];
  if (l.kind === "teams") out.push({ text: "Teams", tone: "ok" });
  if (l.kind === "encore")
    out.push({
      text: "Teams, from the earlier airing",
      tone: "ok",
      title: l.encore_of ? `Repeats the airing on ${whenOf(l.encore_of)}` : undefined,
    });
  if (live) out.push({ text: `Live${l.changed.includes("is_new") ? ", New" : ""}`, tone: "ok" });
  if (live && l.changed.includes("previously_shown")) out.push({ text: "Repeat flag removed", tone: "muted" });
  if (l.kind === "replay" || (!live && l.changed.includes("previously_shown"))) out.push({ text: "Repeat", tone: "info" });
  if (l.original_air_date) out.push({ text: `First aired ${aired(l.original_air_date)}`, tone: "info" });
  else if (l.kind === "replay" && l.year) out.push({ text: `From ${l.year}`, tone: "info" });
  if (l.college) out.push({ text: `College: ${l.college}`, tone: "muted" });
  return out;
}

/** Each badge once, in the order first seen: a game's row sums up its airings. */
function unique(badges: ChangeBadge[]): ChangeBadge[] {
  const seen = new Set<string>();
  return badges.filter((b) => !seen.has(b.text) && (seen.add(b.text), true));
}

function ChangeBadges({ badges }: { badges: ChangeBadge[] }) {
  return (
    <span className="row gap-sm wrap">
      {badges.map((b) =>
        b.title ? (
          <span key={b.text} title={b.title}>
            <Badge tone={b.tone}>{b.text}</Badge>
          </span>
        ) : (
          <Badge key={b.text} tone={b.tone}>{b.text}</Badge>
        ),
      )}
    </span>
  );
}

function Changes({ l }: { l: EspnListing }) {
  if (l.kind === "unchanged")
    return (
      <span className="small">
        {l.reasons.map((r) => (
          <div key={r.check}>
            {l.reasons.length > 1 && <span className="muted">{r.check === "tba" ? "Teams: " : "Replay: "}</span>}
            {r.text}
          </div>
        ))}
        {l.college && <Badge tone="muted">College: {l.college}</Badge>}
      </span>
    );
  return <ChangeBadges badges={changeBadges(l)} />;
}
