// Every rule that can change a listing: what it does, how it decides, and what it did last build.
import { useEffect, useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Rule, RuleListings, RulesData } from "../api";
import { UpdatingNote, useBuildFinished } from "../components/Activity";
import { Badge, ErrorNote, PageHeader, fmtDateTime, useApi } from "../components/ui";
import { ProgrammeModal } from "./Guide";

type Filter = "all" | "applied" | "always";
const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "applied", label: "Applied last time" },
  { value: "always", label: "Always on" },
];
const TITLES = 20; // shown at first

const applied = (r: Rule) => r.count === null || r.count > 0;
const passes = (r: Rule, f: Filter) => f === "all" || (f === "applied" ? applied(r) : !r.setting);
const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

export default function Rules() {
  const data = useApi<RulesData>("/api/rules");
  useBuildFinished(data.reload);
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const [detail, setDetail] = useState<number | null>(null);
  const { hash, key } = useLocation();
  const target = hash.slice(1);
  const loaded = !!data.data;

  // "/rules#live_news", from a listing's history: show that rule, whatever was filtered.
  useEffect(() => {
    if (!target) return;
    setDetail(null);
    setFilter("all");
    setQ("");
  }, [target, key]);
  useEffect(() => {
    if (loaded && target) document.getElementById(target)?.scrollIntoView({ block: "center" });
  }, [loaded, target, key]);

  const groups = data.data?.groups ?? [];
  const all = useMemo(() => groups.flatMap((g) => g.rules), [groups]);
  const words = q.trim().toLowerCase();
  const found = (r: Rule) =>
    !words || [r.name, r.about, ...r.points, ...r.lists.flatMap((l) => [l.label, ...l.items])].join(" ").toLowerCase().includes(words);
  const shown = groups.map((g) => ({ ...g, visible: g.rules.filter((r) => passes(r, filter) && found(r)) })).filter((g) => g.visible.length > 0);

  return (
    <>
      <PageHeader
        title="Rules"
        subtitle="Everything that can change a listing on its way into the guide, in the order it happens. Click a programme in the Guide to see which ones applied to it."
      />
      <ErrorNote error={data.error} />
      <UpdatingNote />
      {data.data && !data.data.counted && <div className="note">What each rule did shows here after the next guide build.</div>}
      <div className="row gap wrap">
        <div className="seg">
          {FILTERS.map((f) => (
            <button key={f.value} className={`seg-btn ${filter === f.value ? "active" : ""}`} onClick={() => setFilter(f.value)}>
              {f.label} <span className="muted small">{all.filter((r) => passes(r, f.value)).length}</span>
            </button>
          ))}
        </div>
        <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search rules, shows and leagues" aria-label="Search rules" />
      </div>
      {data.data?.built && (
        <p className="muted small">
          Counts are from the guide built {fmtDateTime(data.data.built)}, with {plural(data.data.listings, "listing")}.
        </p>
      )}
      {!data.data && !data.error && <p className="muted">Loading…</p>}
      <div className="stack-lg">
        {shown.map((g) => (
          <section key={g.id} className="panel">
            <h3>{g.name}</h3>
            <p className="muted small">
              {g.about} {data.data?.counted && `${g.rules.filter(applied).length} of ${g.rules.length} applied in the last build.`}
            </p>
            <div className="rules">
              {g.visible.map((r) => (
                <RuleRow key={r.id} r={r} counted={!!data.data?.counted} target={r.id === target} build={data.data?.built ?? 0} onOpen={setDetail} />
              ))}
            </div>
          </section>
        ))}
        {loaded && shown.length === 0 && <p className="muted">No rules match.</p>}
      </div>
      {detail !== null && <ProgrammeModal id={detail} onClose={() => setDetail(null)} />}
    </>
  );
}

function RuleRow({ r, counted, target, build, onOpen }: { r: Rule; counted: boolean; target: boolean; build: number; onOpen: (id: number) => void }) {
  const [how, setHow] = useState(target);
  const [list, setList] = useState(false);
  useEffect(() => {
    if (target) setHow(true);
  }, [target]);
  const explained = r.points.length > 0 || r.lists.length > 0;
  return (
    <div id={r.id} className={`rule ${target ? "target" : ""} ${counted && !applied(r) ? "idle" : ""}`}>
      <div className="row gap wrap">
        <strong>{r.name}</strong>
        {counted && (
          <span className="muted small">{r.count === null ? "Every listing" : r.count > 0 ? plural(r.count, "listing") : "Didn't apply in the last build"}</span>
        )}
        {r.setting ? (
          <Link className="small" to={r.setting.to}>{r.setting.label}</Link>
        ) : (
          <span className="muted small">Always on</span>
        )}
        {r.on === false && <Badge tone="warn">Off</Badge>}
      </div>
      <div className="small">{r.about}</div>
      <div className="row gap wrap">
        {explained && (
          <button className="link-btn small" aria-expanded={how} onClick={() => setHow(!how)}>
            {how ? "▾" : "▸"} How it decides
          </button>
        )}
        {!!r.count && (
          <button className="link-btn small" aria-expanded={list} onClick={() => setList(!list)}>
            {list ? "▾" : "▸"} {list ? "Hide" : "Show"} the listings
          </button>
        )}
      </div>
      {how && explained && (
        <div className="rule-how small">
          {r.points.length > 0 && (
            <ul>
              {r.points.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          )}
          {r.lists.map((l) => (
            <p key={l.label}>
              <span className="muted">{l.label}:</span> {l.items.join(", ") || "none"}
            </p>
          ))}
        </div>
      )}
      {list && !!r.count && <Listings key={build} rule={r.id} onOpen={onOpen} />}
    </div>
  );
}

function Listings({ rule, onOpen }: { rule: string; onOpen: (id: number) => void }) {
  const { data, error } = useApi<RuleListings>(`/api/rules/${rule}/listings`);
  const [all, setAll] = useState(false);
  if (!data) return error ? <ErrorNote error={error} /> : <p className="muted small">Loading…</p>;
  const titles = all ? data.titles : data.titles.slice(0, TITLES);
  return (
    <div className="rule-how small">
      {titles.map((t) => (
        <details key={t.title}>
          <summary>
            {t.title} <span className="muted">({t.count.toLocaleString()})</span>
          </summary>
          <ul className="rule-airings">
            {t.airings.map((a) => (
              <li key={a.id}>
                <button className="link-btn small" onClick={() => onOpen(a.id)}>
                  {fmtDateTime(a.start)} · {a.channel}
                </button>
                {a.sub_title && <span className="muted"> {a.sub_title}</span>}
              </li>
            ))}
            {t.count > t.airings.length && <li className="muted">and {(t.count - t.airings.length).toLocaleString()} more</li>}
          </ul>
        </details>
      ))}
      {data.titles.length > titles.length && (
        <button className="btn small" onClick={() => setAll(true)}>
          Show {data.titles.length - titles.length} more titles
        </button>
      )}
    </div>
  );
}
