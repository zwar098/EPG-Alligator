// Every rule that can change a listing: what it does, how it decides, and what it did last build.
import { useEffect, useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Rule, RuleListings, RuleSettings, RulesData, api } from "../api";
import { UpdatingNote, useBuildFinished } from "../components/Activity";
import { Badge, ErrorNote, PageHeader, Toggle, fmtDateTime, useAction, useApi, useLeaveWarning } from "../components/ui";
import { ProgrammeModal } from "./Guide";

type Filter = "all" | "applied" | "switch" | "off" | "always";
type Draft = Record<string, unknown> & Partial<Omit<RuleSettings, "aired_earlier_hours" | "simulcast_minutes">>; // only what was edited; limits as typed
const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "applied", label: "Applied last time" },
  { value: "switch", label: "Can be changed here" },
  { value: "off", label: "Off" },
  { value: "always", label: "Always on" },
];
const TITLES = 20; // shown at first

const applied = (r: Rule) => r.count === null || r.count > 0;
const passes = (r: Rule, f: Filter) =>
  f === "all" || (f === "applied" ? applied(r) : f === "switch" ? !!r.switch : f === "off" ? r.on === false : !r.setting);
const plain = (v: unknown) => (Array.isArray(v) ? [...v].sort().join() : String(v));
const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

export default function Rules() {
  const data = useApi<RulesData>("/api/rules");
  useBuildFinished(() => {
    data.reload();
    setSavedNote(false); // the counts are up to date now
  });
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const [detail, setDetail] = useState<number | null>(null);
  const { hash, key } = useLocation();
  const target = hash.slice(1);
  const loaded = !!data.data;

  // Edits wait here until Save, so several rules can change in one rebuild.
  const [draft, setDraft] = useState<Draft>({});
  const save = useAction();
  const [savedNote, setSavedNote] = useState(false);
  const saved = data.data?.settings;
  const dirty = !!saved && Object.entries(draft).some(([k, v]) => plain(v) !== plain(saved[k as keyof RuleSettings]));
  useLeaveWarning(dirty, "rule");
  const change = (d: Draft) => {
    setSavedNote(false);
    setDraft((old) => ({ ...old, ...d }));
  };
  const onSave = () =>
    save.run(async () => {
      const body: Record<string, unknown> = { ...draft };
      for (const n of (data.data?.groups ?? []).flatMap((g) => g.rules.flatMap((r) => r.switch?.numbers ?? []))) {
        if (!(n.key in body)) continue;
        const typed = String(body[n.key]).trim();
        const v = Number(typed);
        if (!typed || !Number.isInteger(v) || v < n.min || v > n.max)
          throw new Error(`“${n.label} … ${n.unit}” must be a whole number from ${n.min} to ${n.max}`);
        body[n.key] = v;
      }
      await api.put("/api/rules", body);
      await data.reload();
      setDraft({});
      setSavedNote(true);
    });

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
                <RuleRow key={r.id} r={r} counted={!!data.data?.counted} target={r.id === target} build={data.data?.built ?? 0} onOpen={setDetail} settings={saved!} draft={draft} onChange={change} />
              ))}
            </div>
          </section>
        ))}
        {loaded && shown.length === 0 && <p className="muted">No rules match.</p>}
      </div>
      {(dirty || save.error || savedNote) && (
        <div className="save-bar" role="status">
          <ErrorNote error={save.error} />
          <div className="row gap wrap">
            {dirty ? (
              <>
                <span className="grow">Unsaved changes. Saving rebuilds the guide.</span>
                <button className="btn" disabled={save.busy} onClick={() => { setDraft({}); save.setError(null); }}>Discard</button>
                <button className="btn primary" disabled={save.busy} onClick={onSave}>{save.busy ? "Saving…" : "Save"}</button>
              </>
            ) : (
              <>
                <span className="grow">Saved. The guide is rebuilding with your changes; the counts here follow.</span>
                <button className="btn" onClick={() => { setSavedNote(false); save.setError(null); }}>Close</button>
              </>
            )}
          </div>
        </div>
      )}
      {detail !== null && <ProgrammeModal id={detail} onClose={() => setDetail(null)} />}
    </>
  );
}

type RowProps = {
  r: Rule;
  counted: boolean;
  target: boolean;
  build: number;
  onOpen: (id: number) => void;
  settings: RuleSettings;
  draft: Draft;
  onChange: (d: Draft) => void;
};

function RuleRow({ r, counted, target, build, onOpen, settings, draft, onChange }: RowProps) {
  const [how, setHow] = useState(target);
  const [list, setList] = useState(false);
  useEffect(() => {
    if (target) setHow(true);
  }, [target]);
  const off = draft.rules_off ?? settings.rules_off;
  const on = !off.includes(r.id);
  const explained = r.points.length > 0 || r.lists.length > 0;
  return (
    <div id={r.id} className={`rule ${target ? "target" : ""} ${counted && !applied(r) ? "idle" : ""}`}>
      <div className="row gap wrap">
        <strong>{r.name}</strong>
        {counted && (
          <span className="muted small">{r.count === null ? "Every listing" : r.count > 0 ? plural(r.count, "listing") : "Didn't apply in the last build"}</span>
        )}
        {r.switch ? null : r.setting ? (
          <Link className="small" to={r.setting.to}>{r.setting.label}</Link>
        ) : (
          <span className="muted small">Always on</span>
        )}
        {r.on === false && !r.switch && <Badge tone="warn">Off</Badge>}
        {r.switch && (
          <span className="rule-switch">
            <Toggle
              checked={on}
              onChange={(v) => onChange({ rules_off: (v ? off.filter((x) => x !== r.id) : [...off, r.id]).sort() })}
              label={on ? "On" : "Off"}
            />
          </span>
        )}
      </div>
      <div className="small">{r.about}</div>
      <div className="row gap wrap">
        {(explained || r.switch) && (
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
      {how && (explained || r.switch) && (
        <div className="rule-how small">
          {r.switch && <p><span className="muted">With this off:</span> {r.switch.off}</p>}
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
          {r.switch && <Limits r={r} settings={settings} draft={draft} onChange={onChange} />}
        </div>
      )}
      {list && !!r.count && <Listings key={build} rule={r.id} onOpen={onOpen} />}
    </div>
  );
}

// What a rule goes by, where that can be edited: numbers and the taped shows.
function Limits({ r, settings, draft, onChange }: Pick<RowProps, "r" | "settings" | "draft" | "onChange">) {
  const { numbers, text } = r.switch!;
  const taped = draft.taped_shows ?? settings.taped_shows;
  return (
    <>
      {numbers.map((n) => {
        const value = String(draft[n.key] ?? settings[n.key]);
        return (
          <label key={n.key} className="row gap wrap rule-limit">
            {n.label}
            <input type="number" min={n.min} max={n.max} value={value} onChange={(e) => onChange({ [n.key]: e.target.value })} />
            {n.unit}
            {value !== String(n.default) && (
              <button type="button" className="link-btn small" onClick={() => onChange({ [n.key]: String(n.default) })}>Reset to {n.default}</button>
            )}
          </label>
        );
      })}
      {text && (
        <div className="field rule-limit">
          <label className="field-label" htmlFor="taped-shows">{text.label}</label>
          <textarea id="taped-shows" rows={8} value={taped} onChange={(e) => onChange({ taped_shows: e.target.value })} />
          <span className="field-hint">{text.hint}</span>
          {taped !== text.default && (
            <button type="button" className="link-btn small" onClick={() => onChange({ taped_shows: text.default })}>Reset to default</button>
          )}
        </div>
      )}
    </>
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
