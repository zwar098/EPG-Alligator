// Every rule that can change a listing: what it does, how it decides, and what it did last build.
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { GuideLeagues, Rule, RuleListings, RuleSettings, RulesData, api } from "../api";
import { UpdatingNote, useBuildFinished } from "../components/Activity";
import { ErrorNote, PageHeader, fmtDateTime, useAction, useApi, useLeaveWarning } from "../components/ui";
import { ProgrammeModal } from "./Guide";

type Filter = "all" | "change" | "off";
type Draft = Record<string, string | string[]> & { rules_off?: string[] }; // only what was edited; limits as typed
const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "change", label: "Can be changed" },
  { value: "off", label: "Off" },
];
const TITLES = 20; // shown at first
const SUGGESTED = 12; // too

const applied = (r: Rule) => r.count === null || r.count > 0;
const changeable = (r: Rule) => !!r.setting; // here or on another page
const passes = (r: Rule, f: Filter) => f === "all" || (f === "off" ? r.on === false : changeable(r));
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
  const dirty = !!saved && Object.entries(draft).some(([k, v]) => plain(v) !== plain(saved[k]));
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
          throw new Error(`${n.label} must be a whole number from ${n.min} to ${n.max}`);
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
    !words || [r.name, r.about, ...r.points, ...r.lists.flatMap((l) => [l.label, ...l.items]), ...(r.switch?.texts ?? []).map((t) => saved?.[t.key])].join(" ").toLowerCase().includes(words);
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
            <div className="rule-head muted small">
              <span>{g.about}</span>
              {data.data?.counted && <span>Listings</span>}
            </div>
            <RuleGroup
              rules={g.visible}
              foldable={filter === "all" && !words && !!data.data?.counted}
              target={target}
              row={(r) => (
                <RuleRow key={r.id} r={r} counted={!!data.data?.counted} target={r.id === target} visit={key} build={data.data?.built ?? 0} onOpen={setDetail} settings={saved!} draft={draft} onChange={change} />
              )}
            />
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
  target: boolean; // linked to: open, and highlighted for a moment
  visit: string; // changes each time a link is followed
  build: number;
  onOpen: (id: number) => void;
  settings: RuleSettings;
  draft: Draft;
  onChange: (d: Draft) => void;
};

// A group's rules. Those that can't be changed and changed nothing last time wait behind a button.
function RuleGroup({ rules, foldable, target, row }: { rules: Rule[]; foldable: boolean; target: string; row: (r: Rule) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const idle = foldable ? rules.filter((r) => !applied(r) && !changeable(r)) : [];
  const folded = idle.some((r) => r.id === target) ? [] : idle; // one linked to shows
  return (
    <div className="rules">
      {rules.filter((r) => open || !folded.includes(r)).map(row)}
      {folded.length > 0 && (
        <button className="link-btn small rule-fold" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide" : "Show"} {plural(folded.length, "rule")} that didn't apply last time
        </button>
      )}
    </div>
  );
}

// One rule: its name and a sentence, how many listings it changed, and its switch or a link to its
// setting. Everything else opens below.
function RuleRow({ r, counted, target, visit, build, onOpen, settings, draft, onChange }: RowProps) {
  const [open, setOpen] = useState(target);
  const [list, setList] = useState(false);
  const boxes = useRef<Record<string, HTMLTextAreaElement | null>>({});
  const [toText, setToText] = useState({ key: "", n: 0 }); // the list to go to; n: each click counts
  useEffect(() => {
    if (target) setOpen(true);
  }, [target]);
  useEffect(() => {
    if (toText.n) boxes.current[toText.key]?.focus();
  }, [toText]);
  const off = draft.rules_off ?? settings.rules_off;
  const on = !off.includes(r.id);
  const value = (key: string) => String(draft[key] ?? settings[key]);

  // The sentence, with what can be edited in its place.
  const part = (key: string) => {
    const choice = r.switch!.choices.find((x) => x.key === key);
    if (choice)
      return (
        <select key={key} value={value(key)} aria-label={choice.label} onChange={(e) => onChange({ [key]: e.target.value })}>
          {choice.options.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
      );
    const n = r.switch!.numbers.find((x) => x.key === key);
    if (!n) {
      const box = r.switch!.texts.find((x) => x.key === key)!;
      const count = value(key).split("\n").filter((t) => t.trim()).length;
      return (
        <button key={key} className="link-btn" title="Edit the list" onClick={() => { setOpen(true); setToText((x) => ({ key, n: x.n + 1 })); }}>
          {plural(count, box.noun)} ✎
        </button>
      );
    }
    return (
      <span key={key}>
        <input type="number" min={n.min} max={n.max} value={value(key)} aria-label={n.label} onChange={(e) => onChange({ [n.key]: e.target.value })} />
      </span>
    );
  };
  const resets = (r.switch?.numbers ?? []).filter((n) => value(n.key) !== String(n.default));

  return (
    <div id={r.id} className="rule">
      {target && <span key={visit} className="rule-mark" aria-hidden="true" />}
      <div className="rule-main">
        <button className="rule-name" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className="rule-arrow" aria-hidden="true">{open ? "▾" : "▸"}</span>
          {r.name}
        </button>
        <div className="rule-about small muted">
          {r.switch?.sentence ? r.switch.sentence.split(/\{(\w+)\}/).map((t, i) => (i % 2 ? part(t) : t)) : r.about}
          {resets.map((n) => (
            <button key={n.key} className="link-btn rule-reset" onClick={() => onChange({ [n.key]: String(n.default) })}>Reset to {n.default}</button>
          ))}
        </div>
      </div>
      <span className="rule-count small muted" title={counted && !applied(r) ? "Didn't apply in the last build" : undefined}>
        {!counted ? "" : r.count === null ? "All" : r.count > 0 ? r.count.toLocaleString() : "–"}
      </span>
      <span className="rule-control">
        {r.switch ? r.switch.off && (
          <label className="toggle" title={on ? "On" : "Off"}>
            <input
              type="checkbox"
              role="switch"
              aria-label={r.name}
              checked={on}
              onChange={(e) => onChange({ rules_off: (e.target.checked ? off.filter((x) => x !== r.id) : [...off, r.id]).sort() })}
            />
            <span className="toggle-track" aria-hidden="true" />
          </label>
        ) : r.setting ? (
          <Link className="small" to={r.setting.to} title={`Change it in ${r.setting.label}`} aria-label={`${r.name}: change it in ${r.setting.label}`}>
            {r.on === false ? "Off" : <Gear />}
          </Link>
        ) : null}
      </span>
      {open && (
        <div className="rule-how small">
          {(r.points.length > 0 || r.lists.length > 0) && (
            <ul>
              {r.points.map((p) => (
                <li key={p}>{p}</li>
              ))}
              {r.lists.map((l) => (
                <li key={l.label}>
                  <span className="muted">{l.label}:</span> {l.items.join(", ") || "none"}
                </li>
              ))}
            </ul>
          )}
          {(r.switch?.texts ?? []).map((box) => (
            <div key={box.key} className="field rule-text">
              <label className="field-label" htmlFor={`${box.key}-text`}>{box.label}</label>
              <textarea ref={(el) => { boxes.current[box.key] = el; }} id={`${box.key}-text`} rows={box.default ? 8 : 4} placeholder={box.example} value={value(box.key)} onChange={(e) => onChange({ [box.key]: e.target.value })} />
              <span className="field-hint">{box.hint}</span>
              {value(box.key) !== box.default && (
                <button type="button" className="link-btn small" onClick={() => onChange({ [box.key]: box.default })}>{box.default ? "Reset to default" : "Clear the list"}</button>
              )}
              {box.key in SUGGEST && (
                <Suggestions key={build} list={box.key} text={value(box.key)} onAdd={(line) => {
                  const now = value(box.key).trimEnd();
                  onChange({ [box.key]: now ? `${now}\n${line}` : line });
                  boxes.current[box.key]?.focus();
                }} />
              )}
            </div>
          ))}
          <p>
            {r.switch ? r.switch.off && (
              <><span className="muted">With this off:</span> {r.switch.off}</>
            ) : r.setting ? (
              <>Change it in <Link to={r.setting.to}>{r.setting.label}</Link>.</>
            ) : (
              <span className="muted">Always on.</span>
            )}
          </p>
          {!!r.count && (
            <button className="link-btn" aria-expanded={list} onClick={() => setList(!list)}>
              {list ? "Hide" : "Show"} the {plural(r.count, "listing")}
            </button>
          )}
          {list && !!r.count && <Listings key={build} rule={r.id} onOpen={onOpen} />}
        </div>
      )}
    </div>
  );
}

// What the guide has that a list could use, to click into it.
const SUGGEST: Record<string, { from: keyof GuideLeagues; label: string; line: (name: string) => string }> = {
  league_names: { from: "names", label: "Leagues in your guide. Click one to add it, then type your name for it:", line: (n) => `${n} = ` },
  added_leagues: { from: "without", label: "Games in your guide with no league. Click a title to add it, then shorten it:", line: (n) => `${n} = ${n}` },
};

function Suggestions({ list, text, onAdd }: { list: string; text: string; onAdd: (line: string) => void }) {
  const { data, error } = useApi<GuideLeagues>("/api/rules/leagues");
  const [all, setAll] = useState(false);
  const { from, label, line } = SUGGEST[list];
  const used = new Set(text.split("\n").map((t) => t.split("=")[0].trim().toLowerCase()));
  const found = (data?.[from] ?? []).filter((x) => !used.has(x.name.toLowerCase()));
  if (error) return <ErrorNote error={error} />;
  if (!found.length) return null;
  const some = all ? found : found.slice(0, SUGGESTED);
  return (
    <div className="rule-suggest">
      <span className="muted">{label}</span>
      <div className="row wrap">
        {some.map((x) => (
          <button key={x.name} type="button" className="btn small" onClick={() => onAdd(line(x.name))}>
            {x.name} <span className="muted">{x.count.toLocaleString()}</span>
          </button>
        ))}
        {found.length > some.length && (
          <button type="button" className="link-btn small" onClick={() => setAll(true)}>Show {found.length - some.length} more</button>
        )}
      </div>
    </div>
  );
}

const Gear = () => (
  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
    <circle cx="12" cy="12" r="7" />
    <circle cx="12" cy="12" r="2.5" />
    <path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.2 2.2M16.9 16.9l2.2 2.2M4.9 19.1l2.2-2.2M16.9 7.1l2.2-2.2" />
  </svg>
);

function Listings({ rule, onOpen }: { rule: string; onOpen: (id: number) => void }) {
  const { data, error } = useApi<RuleListings>(`/api/rules/${rule}/listings`);
  const [all, setAll] = useState(false);
  if (!data) return error ? <ErrorNote error={error} /> : <p className="muted small">Loading…</p>;
  const titles = all ? data.titles : data.titles.slice(0, TITLES);
  return (
    <div className="rule-titles">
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
