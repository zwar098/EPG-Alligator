import { PointerEvent as ReactPointerEvent, RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";
import { GuideData, GuideProgramme, GuideSearch, LogoVia, ProgrammeDetail, api } from "../api";
import { HistorySteps, SourcesSay } from "../components/ListingHistory";
import LogoPicker, { LogoMark, logoVia } from "../components/LogoPicker";
import { Badge, ErrorNote, Modal, PageHeader, fmtDateTime, fmtShortDate, fmtTime, plural, useApi, useDebounced } from "../components/ui";
import { UpdatingNote, useBuildFinished } from "../components/Activity";
import { FixListing } from "../components/FixListing";
import { FIELD_LABELS } from "../components/Tried";

const PX_PER_MIN = 4;
const SLOT = 1800;

const METHOD_LABELS: Record<string, string> = {
  primary: "From the top-priority source",
  gap: "Filled a gap in the top source",
  majority: "Sources agreed (majority vote)",
  fallback: "No majority; used priority order",
};

function nowSlot() {
  return Math.floor(Date.now() / 1000 / SLOT) * SLOT;
}

// Kept in this browser: the channel column's width and how far Earlier and Later move.
const CH_WIDTH_KEY = "epgagg.guide.channelWidth";
const PAN_KEY = "epgagg.guide.pan";
const CH_DEFAULT = 200;
const CH_MIN = 120;
const CH_MAX = 400;
const PANS: [number, string][] = [[30, "30 min"], [60, "1 hour"], [120, "2 hours"], [180, "3 hours"]];

function stored(key: string, fallback: number, ok: (n: number) => boolean): number {
  const n = Number(localStorage.getItem(key));
  return Number.isFinite(n) && ok(n) ? n : fallback;
}

/** The width of an element's content (not its scrollbar), kept up to date as the window changes. */
function useClientWidth<T extends HTMLElement>(): [RefObject<T>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => setW(el.clientWidth);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

export default function Guide() {
  const [start, setStart] = useState(nowSlot);
  const [chWidth, setChWidth] = useState(() => stored(CH_WIDTH_KEY, CH_DEFAULT, (n) => n >= CH_MIN && n <= CH_MAX));
  const [pan, setPan] = useState(() => stored(PAN_KEY, 30, (n) => PANS.some(([m]) => m === n)));
  const [boxRef, boxWidth] = useClientWidth<HTMLDivElement>();
  // As many minutes as fit beside the channel column, at the guide's scale (120px a half hour).
  const width = Math.max((boxWidth || window.innerWidth - 300) - chWidth, SLOT / 60 * PX_PER_MIN);
  const end = start + Math.round((width / PX_PER_MIN) * 60);
  const hours = Math.ceil((end - start) / 3600); // what to load: whole hours, so a resize rarely reloads
  const [q, setQ] = useState("");
  const [group, setGroup] = useState("");
  const [profile, setProfile] = useState("");
  const [found, setFound] = useState<number | null>(null); // a search result to show in the guide
  const toShow = useRef(false); // it isn't in view yet
  const [openId, setOpenId] = useState<number | null>(null);
  const [logoFor, setLogoFor] = useState<{ id: number; name: string } | null>(null); // the channel whose logo is being changed
  const [now, setNow] = useState(Date.now() / 1000);
  const params = new URLSearchParams({ start: String(start), hours: String(hours) });
  const asked = useDebounced(q.trim(), 200);
  if (asked) params.set("q", asked);
  if (group) params.set("group", group);
  if (profile) params.set("profile", profile);
  const guide = useApi<GuideData>(`/api/guide?${params}`, 60000);
  // Only groups with a channel in the chosen profile; a group that has none drops back to All groups.
  const groups = useApi<string[]>(`/api/channels/groups${profile ? `?${new URLSearchParams({ profile })}` : ""}`);
  useEffect(() => {
    if (group && groups.data && !groups.data.includes(group)) setGroup("");
  }, [groups.data, group]);
  const profiles = useApi<string[]>("/api/channels/profiles"); // Dispatcharr channel profiles
  const inFilters = new URLSearchParams({ q: asked, group, profile });
  const results = useApi<GuideSearch>(asked.length > 1 ? `/api/guide/search?${inFilters}` : null);
  useBuildFinished(() => {
    guide.reload();
    results.reload();
  });

  // "Show in guide": once the guide has the listing, bring it into view.
  useEffect(() => {
    const el = found !== null && toShow.current ? document.getElementById(`prog-${found}`) : null;
    if (!el) return;
    toShow.current = false; // once: a reload doesn't pull you back to it
    el.scrollIntoView({ block: "center" });
  }, [guide.data, found]);

  useEffect(() => {
    // On each new minute: the clock above the channels and the red line.
    let t = 0;
    const tick = () => {
      setNow(Date.now() / 1000);
      t = window.setTimeout(tick, 60000 - (Date.now() % 60000) + 50);
    };
    tick();
    return () => window.clearTimeout(t);
  }, []);

  const slots = Array.from({ length: Math.ceil((end - start) / SLOT) }, (_, i) => start + i * SLOT);
  const x = (t: number) => ((Math.min(Math.max(t, start), end) - start) / 60) * PX_PER_MIN;
  const goTo = (t: number) => {
    setFound(null);
    setStart(t);
  };
  const move = (minutes: number) => goTo(start + minutes * 60);
  const search = (text: string) => {
    setFound(null);
    setQ(text);
  };
  const showInGuide = (id: number, t: number) => {
    toShow.current = true;
    setQ("");
    setStart(Math.floor(t / SLOT) * SLOT);
    setFound(id);
  };
  const choosePan = (m: number) => {
    setPan(m);
    localStorage.setItem(PAN_KEY, String(m));
  };

  // Drag the channel column's edge to resize it; double-click to put it back.
  const resizeFrom = (e: ReactPointerEvent) => {
    e.preventDefault();
    const x0 = e.clientX;
    const w0 = chWidth;
    let w = w0;
    const onMove = (ev: PointerEvent) => {
      w = Math.min(CH_MAX, Math.max(CH_MIN, w0 + ev.clientX - x0));
      setChWidth(w);
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.classList.remove("col-resizing");
      localStorage.setItem(CH_WIDTH_KEY, String(w));
    };
    document.body.classList.add("col-resizing");
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };
  const resetWidth = () => {
    setChWidth(CH_DEFAULT);
    localStorage.removeItem(CH_WIDTH_KEY);
  };

  return (
    <>
      <PageHeader
        title="Guide"
        subtitle="The merged guide as it was last built."
        actions={
          <>
            <button className="btn" onClick={() => move(-pan)}>◀ Earlier</button>
            <button className="btn" onClick={() => goTo(nowSlot())}>Now</button>
            <button className="btn" onClick={() => move(pan)}>Later ▶</button>
            <select value={pan} onChange={(e) => choosePan(Number(e.target.value))} title="How far Earlier and Later move">
              {PANS.map(([m, label]) => (
                <option key={m} value={m}>{label}</option>
              ))}
            </select>
          </>
        }
      />
      <UpdatingNote what="the guide below" />
      <div className="toolbar">
        <input className="grow" type="search" placeholder="Search channels and listings" value={q} onChange={(e) => search(e.target.value)} />
        {(profiles.data ?? []).length > 0 && (
          <select value={profile} onChange={(e) => setProfile(e.target.value)} title="Dispatcharr channel profile">
            <option value="">All profiles</option>
            {(profiles.data ?? []).map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        )}
        <select value={group} onChange={(e) => setGroup(e.target.value)}>
          <option value="">All groups</option>
          {(groups.data ?? []).map((g) => (
            <option key={g}>{g}</option>
          ))}
        </select>
      </div>
      <ErrorNote error={guide.error || (asked.length > 1 ? results.error : null)} />
      {q.trim().length > 1 && asked.length > 1 && results.data && (
        <Results found={results.data} stale={results.data.q !== q.trim()} named={guide.data?.q_named ?? true} onOpen={setOpenId} onShow={showInGuide} />
      )}

      <div className="guide" ref={boxRef}>
        <div className="guide-inner" style={{ width: width + chWidth }}>
          <div className="guide-row guide-times">
            <div className="guide-ch guide-when" style={{ width: chWidth }}>
              <span className="guide-when-text">{fmtDateTime(now)}</span>
              <span
                className="col-resize"
                onPointerDown={resizeFrom}
                onDoubleClick={resetWidth}
                title="Drag to resize the channel column; double-click to reset"
              />
            </div>
            <div className="guide-track" style={{ width }}>
              {slots.map((t) => (
                <div key={t} className="guide-slot" style={{ left: x(t), width: Math.min(SLOT / 60 * PX_PER_MIN, x(end) - x(t)) }}>
                  {fmtTime(t)}
                </div>
              ))}
            </div>
          </div>
          {(guide.data?.channels ?? []).map((ch) => (
            <div key={ch.id} className="guide-row">
              <div className="guide-ch" style={{ width: chWidth }} title={ch.name}>
                <GuideLogo url={ch.logo} via={ch.logo_via} name={ch.name} onClick={() => setLogoFor(ch)} />
                <span className="guide-ch-text">
                  {ch.number != null && <span className="muted small">{ch.number}</span>}
                  <span className="guide-ch-name">{ch.name}</span>
                </span>
              </div>
              <div className="guide-track" style={{ width }}>
                {now > start && now < end && <div className="guide-now" style={{ left: x(now) }} />}
                {ch.programmes.length === 0 && <div className="guide-empty">No guide data</div>}
                {ch.programmes.filter((p) => p.start < end && p.stop > start).map((p) => (
                  <ProgrammeBlock key={p.id} p={p} left={x(p.start)} width={x(p.stop) - x(p.start)} live={now >= p.start && now < p.stop} found={p.id === found} onOpen={() => setOpenId(p.id)} />
                ))}
              </div>
            </div>
          ))}
          {guide.data && guide.data.channels.length === 0 && (
            <div className="empty">
              {group || profile ? "No channels match these filters." : "No selected channels. Choose some on the Channels page."}
            </div>
          )}
        </div>
      </div>
      {openId !== null && <ProgrammeModal id={openId} onClose={() => setOpenId(null)} />}
      {logoFor && <LogoPicker channel={logoFor} onClose={() => setLogoFor(null)} onSaved={guide.reload} />}
    </>
  );
}

/** The listings a search found, above the guide. */
function Results({ found, stale, named, onOpen, onShow }: { found: GuideSearch; stale: boolean; named: boolean; onOpen: (id: number) => void; onShow: (id: number, start: number) => void }) {
  const { q, total, rows } = found;
  if (!total)
    return <p className="muted small">{stale ? "Searching…" : named ? `No upcoming listings match “${q}”.` : `No channels or upcoming listings match “${q}”.`}</p>;
  return (
    <section className={`guide-results ${stale ? "stale" : ""}`}>
      <div className="muted small">
        {plural(total, "listing")} for “{q}”{total > rows.length && `, the next ${rows.length} shown`}
      </div>
      <ul>
        {rows.map((r) => (
          <li key={r.channels[0].id}>
            <button className="guide-result" onClick={() => onOpen(r.channels[0].id)} title="Open its details">
              <span className="guide-result-when">
                {fmtShortDate(r.start)}, {fmtTime(r.start)}
              </span>
              <span className="grow">
                <Flags p={r} />
                {r.title}
                {r.sub_title && <span className="muted"> · {r.sub_title}</span>}
              </span>
            </button>
            <span className="guide-result-on">
              {r.channels.map((c) => (
                <button key={c.id} className="link-btn small" onClick={() => onOpen(c.id)} title={`Open its details on ${c.name}`}>
                  {c.name}
                </button>
              ))}
            </span>
            <button className="btn small" onClick={() => onShow(r.channels[0].id, r.start)} title="Go to it in the guide below">
              Show in guide
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Flags({ p }: { p: Pick<GuideProgramme, "is_live" | "is_new" | "is_premiere" | "previously_shown"> }) {
  return (
    <>
      {p.is_live && <span className="tag tag-live">LIVE</span>}
      {p.is_new && <span className="tag tag-new">NEW</span>}
      {p.is_premiere && <span className="tag tag-premiere">PREMIERE</span>}
      {p.previously_shown && !p.is_new && !p.is_live && <span className="tag tag-repeat">REPEAT</span>}
    </>
  );
}

function ProgrammeBlock({ p, left, width, live, found, onOpen }: { p: GuideProgramme; left: number; width: number; live: boolean; found: boolean; onOpen: () => void }) {
  // Titles and subtitles come from the format templates, so show them exactly as the guide has them.
  const second = p.sub_title;
  return (
    <button id={`prog-${p.id}`} className={`guide-prog ${live ? "on-now" : ""} ${found ? "found" : ""}`} style={{ left, width: Math.max(width - 2, 2) }} onClick={onOpen} title={p.title ?? ""}>
      <span className="guide-title">
        <Flags p={p} />
        {p.title}
      </span>
      {second && <span className="guide-sub">{second}</span>}
      <span className="guide-time">
        {fmtTime(p.start)}–{fmtTime(p.stop)}
      </span>
    </button>
  );
}

export function ProgrammeModal({ id, onClose }: { id: number; onClose: () => void }) {
  const [d, setD] = useState<ProgrammeDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fixing, setFixing] = useState<{ rule?: string } | null>(null);
  useEffect(() => {
    api.get<ProgrammeDetail>(`/api/guide/programme/${id}`).then(setD, (e) => setError(e.message));
  }, [id]);

  const render = (k: string, v: unknown) => {
    if (typeof v === "boolean") return v ? "Yes" : "No";
    if (Array.isArray(v)) return v.join(", ");
    if (k === "icon" && typeof v === "string") return <img className="poster" src={v} alt="" />;
    if (k === "credits" && v && typeof v === "object")
      return Object.entries(v as Record<string, string[]>).map(([role, names]) => (
        <div key={role}>
          <span className="muted">{role}:</span> {names.join(", ")}
        </div>
      ));
    return String(v);
  };

  if (fixing) return <FixListing id={id} rule={fixing.rule} onBack={() => setFixing(null)} onClose={onClose} />;
  return (
    <Modal title={(d?.data.title as string) ?? "Programme"} onClose={onClose} wide>
      <ErrorNote error={error} />
      {d && (
        <div className="stack">
          <p className="muted">
            {d.channel} · {fmtDateTime(d.start)} – {fmtTime(d.stop)}
          </p>
          <div className="row gap wrap">
            {d.type && (
              <span title={d.why ? `Why: ${d.why}` : undefined}>
                <Badge tone="muted">{d.type}</Badge>
              </span>
            )}
            {/* The history says all this, once a build has kept one. */}
            {!d.history && d.why && <span className="muted small">{d.why}</span>}
            {!d.history && d.method && <Badge tone="info">{METHOD_LABELS[d.method] ?? d.method}</Badge>}
            {!d.history && <span className="muted small">Matched in: {d.sources.join(", ")}</span>}
            {d.history && <button className="btn small" onClick={() => setFixing({})}>Fix this listing</button>}
          </div>
          {d.output?.title && (
            <div className="output-box">
              {d.output.icon && <img src={d.output.icon} alt="" />}
              <div className="stack-sm">
                <span className="sample-label">In the guide</span>
                <strong>{d.output.title}</strong>
                {d.output.sub_title && <div>{d.output.sub_title}</div>}
                {d.output.desc && <div className="muted small">{d.output.desc}</div>}
                {d.output.categories && <div className="muted small">{d.output.categories.join(" · ")}</div>}
              </div>
            </div>
          )}
          {d.history ? (
            <HistorySteps steps={d.history} checked={d.checked} labels={FIELD_LABELS} onSkip={(rule) => setFixing({ rule })} />
          ) : (
            <p className="muted small">How this listing was made shows here after the next guide build.</p>
          )}
          <SourcesSay versions={d.versions} start={d.start} stop={d.stop} />
          <details className="history-more">
            <summary>Every detail before formatting, and where it came from</summary>
            <table className="table compact">
              <thead>
                <tr>
                  <th>Field</th>
                  <th>Value</th>
                  <th>From</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(d.data)
                  .filter(([, v]) => v !== null && v !== "" && v !== false)
                  .map(([k, v]) => (
                    <tr key={k}>
                      <td className="muted nowrap">{FIELD_LABELS[k] ?? k}</td>
                      <td>{render(k, v)}</td>
                      <td className="muted small nowrap">{d.provenance[k] ?? (k === "categories" || k === "keywords" ? "combined" : "")}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </details>
        </div>
      )}
    </Modal>
  );
}

/** A channel's logo beside its name, to click to change it; a blank tile when it has none or it doesn't load. */
function GuideLogo({ url, via, name, onClick }: { url: string | null; via: LogoVia; name: string; onClick: () => void }) {
  const [broken, setBroken] = useState(false);
  useEffect(() => setBroken(false), [url]);
  const why = logoVia(via);
  return (
    <button
      type="button"
      className="guide-logo"
      onClick={onClick}
      aria-label={`Change ${name}'s logo`}
      title={`${url && broken ? "This logo doesn't load. " : why ? `Logo: ${why}. ` : ""}Click to change it`}
    >
      {url && !broken && <img src={url} alt="" loading="lazy" onError={() => setBroken(true)} />}
      {url && via && <LogoMark />}
    </button>
  );
}
