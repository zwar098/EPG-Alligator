// Every rule that can change a listing: what it does, how it decides, and what it did last build.
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { GuideLeagues, LeagueRow, Rule, RuleList, RuleListings, RuleSettings, RuleTrial, RulesData, api } from "../api";
import { UpdatingNote, useBuildFinished } from "../components/Activity";
import EntryList, { Pair, Prefill } from "../components/EntryList";
import { FixWords, takeListLine } from "../components/FixListing";
import { LeagueTable, Suggestions, sameLeague } from "../components/LeagueTable";
import { Tried } from "../components/Tried";
import { ErrorNote, PageHeader, SaveBar, SearchInput, fmtDateTime, plural, useAction, useApi, useLeaveWarning } from "../components/ui";
import { ProgrammeModal } from "./Guide";

type Filter = "all" | "change" | "off";
type Draft = Record<string, string | string[] | LeagueRow[]> & { rules_off?: string[]; remove_fixes?: string[]; league_names?: LeagueRow[] }; // only what was edited; limits as typed
const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "change", label: "Can be changed" },
  { value: "off", label: "Off" },
];
const TITLES = 20; // shown at first
const LONG_LIST = 30; // items: longer lists open with a click
const listHas = (l: RuleList, words: string) => words.length > 1 && l.items.length > LONG_LIST && l.items.some((x) => x.toLowerCase().includes(words));

const applied = (r: Rule) => r.count === null || r.count > 0;
const changeable = (r: Rule) => !!r.setting; // here or on another page
const passes = (r: Rule, f: Filter) => f === "all" || (f === "off" ? r.on === false : changeable(r));
const plain = (v: unknown) => (Array.isArray(v) ? v.map((x) => (typeof x === "string" ? x : JSON.stringify(x))).sort().join() : String(v));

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
  // The draft with its limits as numbers; an error for one that can't be used.
  const edits = () => {
    const body: Record<string, unknown> = { ...draft };
    for (const n of (data.data?.groups ?? []).flatMap((g) => g.rules.flatMap((r) => r.switch?.numbers ?? []))) {
      if (!(n.key in body)) continue;
      const typed = String(body[n.key]).trim();
      const v = Number(typed);
      if (!typed || !Number.isInteger(v) || v < n.min || v > n.max)
        throw new Error(`${n.label} must be a whole number from ${n.min} to ${n.max}`);
      body[n.key] = v;
    }
    return body;
  };
  const onSave = () =>
    save.run(async () => {
      await api.put("/api/rules", edits());
      await data.reload();
      setDraft({});
      setTried(null);
      setSavedNote(true);
    });

  // What the edits would do, worked out without saving them.
  const [tried, setTried] = useState<{ result: RuleTrial; draft: Draft } | null>(null);
  const [trying, setTrying] = useState(false);
  const onTry = () =>
    save.run(async () => {
      setTrying(true);
      try {
        setTried({ result: await api.post<RuleTrial>("/api/rules/try", edits()), draft });
      } finally {
        setTrying(false);
      }
    });

  // Come here from a fix window, or closed one: the list of fixes may be longer now.
  const seen = useRef(key);
  useEffect(() => {
    if (seen.current !== key) data.reload();
    seen.current = key;
  }, [key]);

  // A name to add to a list, from a listing's fix window: it waits in the list's box for the rest.
  const [toList, setToList] = useState<ToList | null>(null);
  useEffect(() => {
    const add = saved && takeListLine();
    if (!add) return;
    if (add.list === "league_names") {
      const rows = draft.league_names ?? saved.league_names;
      if (!rows.some((r) => sameLeague(r.league, add.name))) change({ league_names: [...rows, { league: add.name, name: "", sport: true }] });
    }
    setToList((x) => ({ list: add.list, name: add.name, n: (x?.n ?? 0) + 1 }));
  }, [saved, key]);

  // "/rules#live_news", from a listing's history: show that rule, whatever was filtered.
  useEffect(() => {
    if (!target) return;
    setDetail(null);
    setFilter("all");
    setQ("");
  }, [target, key]);
  useEffect(() => {
    const row = loaded && target ? document.getElementById(target) : null;
    row?.scrollIntoView({ block: row.offsetHeight > window.innerHeight * 0.8 ? "start" : "center" }); // a long list opens at its top
  }, [loaded, target, key]);

  const groups = data.data?.groups ?? [];
  const all = useMemo(() => groups.flatMap((g) => g.rules), [groups]);
  const words = q.trim().toLowerCase();
  const found = (r: Rule) =>
    !words || [r.name, r.about, ...r.points, ...r.steps, ...r.lists.flatMap((l) => [l.label, ...l.items]), ...(r.switch?.texts ?? []).map((t) => saved?.[t.key]), ...(r.switch?.tables.length ? (saved?.league_names ?? []).flatMap((x) => [x.league, x.name]) : [])].join(" ").toLowerCase().includes(words);

  // Sections closed by a click on their name. A search opens them all, and a link its own; during the
  // render, so that what's linked to can be scrolled to.
  const [closed, setClosed] = useState<string[]>([]);
  const [showing, setShowing] = useState({ words, key });
  if (showing.words !== words || showing.key !== key) {
    const linked = target === "fixes" ? target : groups.find((g) => g.rules.some((r) => r.id === target))?.id;
    setShowing({ words, key });
    setClosed(words && showing.words !== words ? [] : closed.filter((id) => showing.key === key || id !== linked));
  }
  const section = (id: string) => ({
    open: !closed.includes(id),
    onToggle: () => setClosed((old) => (old.includes(id) ? old.filter((x) => x !== id) : [...old, id])),
  });
  const shown = groups.map((g) => ({ ...g, visible: g.rules.filter((r) => passes(r, filter) && found(r)) })).filter((g) => g.visible.length > 0);

  return (
    <>
      <PageHeader
        title="Rules"
        subtitle="Everything that can change a listing on its way into the guide, in the order it happens. Click a listing in the Guide to see which ones applied to it."
      />
      <ErrorNote error={data.error} />
      <UpdatingNote />
      {data.data && !data.data.counted && <div className="note">What each rule did shows here after the next guide build.</div>}
      <div className="toolbar">
        <SearchInput value={q} onChange={setQ} placeholder="Search rules, shows and leagues" />
        <div className="seg">
          {FILTERS.map((f) => (
            <button key={f.value} className={`seg-btn ${filter === f.value ? "active" : ""}`} onClick={() => setFilter(f.value)}>
              {f.label} <span className="muted small">{all.filter((r) => passes(r, f.value)).length}</span>
            </button>
          ))}
        </div>
      </div>
      {data.data?.built && (
        <p className="muted small">
          Counts are from the guide built {fmtDateTime(data.data.built)}, with {plural(data.data.listings, "listing")}.
        </p>
      )}
      {!data.data && !data.error && <p className="muted">Loading…</p>}
      <div className="stack-lg">
        {data.data && saved && !words && filter !== "off" && (data.data.fixes.length > 0 || target === "fixes") && (
          <YourFixes {...section("fixes")} data={data.data} removed={draft.remove_fixes ?? []} onChange={(remove_fixes) => change({ remove_fixes })} />
        )}
        {shown.map((g) => (
          <Section key={g.id} name={g.name} about={g.about} counted={data.data?.counted} {...section(g.id)}>
            <div className="rules">
              {g.visible.map((r) => (
                <RuleRow key={r.id} r={r} counted={!!data.data?.counted} target={r.id === target} visit={key} build={data.data?.built ?? 0} onOpen={setDetail} settings={saved!} draft={draft} onChange={change} toList={toList} words={words} />
              ))}
            </div>
          </Section>
        ))}
        {loaded && shown.length === 0 && <p className="muted">No rules match.</p>}
      </div>
      <SaveBar
        dirty={dirty}
        note={trying ? "Working out what would change. This takes some seconds…" : "Saving rebuilds the guide."}
        save={save}
        saving={save.busy && !trying}
        done={savedNote ? "Saved. The guide is rebuilding with your changes; the counts here follow." : null}
        onDone={() => setSavedNote(false)}
        onSave={onSave}
        onDiscard={() => { setDraft({}); setTried(null); }}
        actions={<button className="btn" disabled={save.busy} title="See what these changes would do to the guide, without saving them" onClick={onTry}>{trying ? "Trying…" : tried ? "Try again" : "Try it"}</button>}
      >
        {dirty && tried && <Tried result={tried.result} old={tried.draft !== draft} onClose={() => setTried(null)} />}
      </SaveBar>
      {detail !== null && <ProgrammeModal id={detail} onClose={() => { setDetail(null); data.reload(); }} />}
    </>
  );
}

type ToList = { list: string; name: string; n: number }; // a list to open and go to, with a name to add

type RowProps = {
  r: Rule;
  counted: boolean;
  target: boolean; // linked to: open, and highlighted for a moment
  words: string; // searched for
  visit: string; // changes each time a link is followed
  build: number;
  onOpen: (id: number) => void;
  settings: RuleSettings;
  draft: Draft;
  onChange: (d: Draft) => void;
  toList: ToList | null;
};

type SectionProps = { open: boolean; onToggle: () => void };

// A group of rules under a name that closes and opens it. Closed, it's only hidden, so what's typed in it stays.
function Section({ id, name, about, counted, open, onToggle, children }: SectionProps & { id?: string; name: string; about: string; counted?: boolean; children: ReactNode }) {
  return (
    <section className="panel rule-section" id={id}>
      <h3>
        <button className="section-name" aria-expanded={open} onClick={onToggle}>
          {name}
          <span className="rule-arrow" aria-hidden="true">{open ? "▾" : "▸"}</span>
        </button>
      </h3>
      <div hidden={!open}>
        <div className="rule-head muted small">
          <span>{about}</span>
          {counted && <span>Listings</span>}
        </div>
        {children}
      </div>
    </section>
  );
}

// Exceptions for one show, made from its listing. Removing one waits for Save, like any other edit.
function YourFixes({ data, removed, onChange, ...section }: SectionProps & { data: RulesData; removed: string[]; onChange: (keys: string[]) => void }) {
  const rules = Object.fromEntries(data.groups.flatMap((g) => g.rules.map((r) => [r.id, r.name])));
  const types = Object.fromEntries(data.types.map((t) => [t.id, t.name]));
  return (
    <Section id="fixes" name="Your fixes" about="Exceptions for one show. Add one with “Fix this listing” in a listing's details in the Guide. The whole title must match." {...section}>
      {data.fixes.length === 0 && <p className="muted small">None yet.</p>}
      <div className="rules">
        {data.fixes.map((f) => {
          const gone = removed.includes(f.key);
          return (
            <div key={f.key} className="rule fix-row">
              <div className={gone ? "fix-gone" : undefined}>
                <FixWords fix={f} rules={rules} types={types} />
                <div className="small muted">{f.count ? plural(f.count, "listing") : "Matches nothing in the guide now"}</div>
              </div>
              <button className="btn small" onClick={() => onChange(gone ? removed.filter((k) => k !== f.key) : [...removed, f.key].sort())}>
                {gone ? "Keep" : "Remove"}
              </button>
            </div>
          );
        })}
      </div>
    </Section>
  );
}

// One rule: its name and a sentence, how many listings it changed, and its switch or a link to its
// setting. Everything else opens below.
function RuleRow({ r, counted, target, visit, build, onOpen, settings, draft, onChange, toList, words }: RowProps) {
  const [open, setOpen] = useState(target);
  const [list, setList] = useState(false);
  const [prefill, setPrefill] = useState<Prefill & { key: string }>({ key: "", first: "", second: "", n: 0 });
  const [toText, setToText] = useState({ key: "", n: 0 }); // the list to go to; n: each click counts
  useEffect(() => {
    if (target) setOpen(true);
  }, [target]);
  // A name found in a folded list: open down to it.
  const inList = r.lists.some((l) => listHas(l, words));
  useEffect(() => {
    if (inList) setOpen(true);
  }, [inList]);
  useEffect(() => {
    if (!toList || ![...(r.switch?.texts ?? []), ...(r.switch?.tables ?? [])].some((t) => t.key === toList.list)) return;
    setOpen(true);
    if (toList.list === "league_names") setToText((x) => ({ key: toList.list, n: x.n + 1 }));
    else setPrefill((x) => ({ key: toList.list, first: toList.name, second: lineFor(value(toList.list), toList.name), n: x.n + 1 }));
  }, [toList]);
  const off = draft.rules_off ?? settings.rules_off;
  const on = !off.includes(r.id);
  const value = (key: string) => String(draft[key] ?? settings[key]);
  const leagues = draft.league_names ?? settings.league_names;

  // The sentence, with what can be edited in its place.
  const part = (key: string): ReactNode => {
    // "{other_…}": the option of a choice of two that isn't picked.
    const two = r.switch!.choices.find((x) => key === `other_${x.key}`);
    if (two) return two.options.find((o) => o.value !== value(two.key))?.label;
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
      const table = r.switch!.tables.find((x) => x.key === key);
      const box = table ?? r.switch!.texts.find((x) => x.key === key)!;
      const count = table ? leagues.length : value(key).split("\n").filter((t) => t.trim()).length;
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
        <button className="rule-name" aria-expanded={open} onClick={() => { setOpen(!open); setToText({ key: "", n: 0 }); setPrefill({ key: "", first: "", second: "", n: 0 }); }}>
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
           <>
            <ul>
              {r.points.map((p) => (
                <li key={p}>{p}</li>
              ))}
              {r.lists.map((l) => l.items.length > LONG_LIST ? <LongList key={l.label} list={l} words={words} /> : (
                <li key={l.label}>
                  <span className="muted">{l.label}:</span> {l.items.join(", ") || "none"}
                </li>
              ))}
            </ul>
            {r.steps.length > 0 && (
              <ol>
                {r.steps.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ol>
            )}
           </>
          )}
          {(r.switch?.tables ?? []).map((t) => (
            <LeagueTable
              key={t.key}
              label={t.label}
              hint={t.hint}
              rows={leagues}
              added={value("added_leagues")}
              build={build}
              onChange={(rows) => onChange({ [t.key]: rows })}
              go={toText.key === t.key ? toText.n : 0}
            />
          ))}
          {(r.switch?.texts ?? []).map((box) => box.key === "sponsors_to_drop" ? (
            <SponsorLists key={box.key} box={box} text={value(box.key)} saved={String(settings[box.key] ?? "")} go={toText.key === box.key ? toText.n : 0} onChange={(text) => onChange({ [box.key]: text })} />
          ) : (
            <EntryList
              key={box.key}
              label={box.label}
              hint={box.hint}
              one={box.noun}
              lines={toLines(value(box.key))}
              defaults={toLines(box.default)}
              onChange={(lines) => onChange({ [box.key]: lines.join("\n") })}
              example={box.example}
              go={toText.key === box.key ? toText.n : 0}
              prefill={prefill.key === box.key ? prefill : null}
              {...LISTS[box.key]}
            >
              {box.key in SUGGEST && (
                <Suggestions key={build} from={SUGGEST[box.key].from} label={SUGGEST[box.key].label} used={toLines(value(box.key)).map((t) => t.split("=")[0])} onAdd={(name) =>
                  setPrefill((x) => ({ key: box.key, first: name, second: name, n: x.n + 1 }))} />
              )}
            </EntryList>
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

// The sponsors are saved as one list; those to replace are the ones with "=".
function SponsorLists({ box, text, saved, go, onChange }: { box: { label: string; hint: string; noun: string; default: string }; text: string; saved: string; go: number; onChange: (text: string) => void }) {
  const [drop, swap] = [(t: string) => !t.includes("="), (t: string) => t.includes("=")];
  const lines = toLines(text);
  const defaults = toLines(box.default);
  // In the saved order, so a change taken back leaves nothing to save.
  const save = (next: string[]) => {
    const at = new Map(toLines(saved).map((t, i) => [t, i]));
    onChange(next.sort((a, b) => (at.get(a) ?? at.size) - (at.get(b) ?? at.size)).join("\n"));
  };
  return (
    <>
      <EntryList
        label={box.label}
        hint={box.hint}
        one={box.noun}
        exact
        lines={lines.filter(drop)}
        defaults={defaults.filter(drop)}
        // "A = B" typed here goes to the other list; an "=" with nothing after it is dropped.
        onChange={(next) => save([...new Set([...next.map((t) => t.replace(/^\s*=|=\s*$/g, "").trim()).filter(Boolean), ...lines.filter(swap)])])}
        go={go}
      />
      <EntryList
        label="Sponsored names to replace"
        hint="The name on the left becomes the one on the right."
        one="sponsored name"
        exact
        pair={{ first: "Sponsored name", second: "Replace with" }}
        lines={lines.filter(swap)}
        defaults={defaults.filter(swap)}
        onChange={(next) => save([...lines.filter(drop), ...next])}
      />
    </>
  );
}

// What the guide has that a list could use, to click into it.
const SUGGEST: Record<string, { from: keyof GuideLeagues; label: string }> = {
  added_leagues: { from: "without", label: "Games in your guide with no league. Click a title to use it, then shorten it:" },
};

// How each list is edited. The first added league that fits is used, so those keep their order.
const LISTS: Record<string, { one?: string; pair?: Pair; ordered?: boolean }> = {
  known_shows: { pair: { first: "Show", second: "Categories" } },
  added_leagues: { one: "league", pair: { first: "League", second: "Words that mean it" }, ordered: true },
  own_team_names: { pair: { first: "Name in listings", second: "Full name" } },
};
const toLines = (text: string) => text.split("\n").filter((t) => t.trim());
const lineFor = (text: string, name: string) => toLines(text).find((t) => sameLeague(t.split("=")[0], name))?.split("=").slice(1).join("=").trim() ?? "";

function LongList({ list, words }: { list: RuleList; words: string }) {
  const found = listHas(list, words);
  const [open, setOpen] = useState(found);
  useEffect(() => {
    if (found) setOpen(true);
  }, [found]);
  const names = (items: string[]) =>
    items.map((x, i) => (
      <span key={x}>
        {i > 0 && ", "}
        {found && x.toLowerCase().includes(words) ? <mark>{x}</mark> : x}
      </span>
    ));
  return (
    <li className="rule-list">
      <button type="button" className="rule-list-name" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="rule-arrow" aria-hidden="true">{open ? "▾" : "▸"}</span> {list.items.length} {list.label.toLowerCase()}
      </button>
      {open && (list.groups ? (
        <dl className="rule-groups">
          {list.groups.map((g) => (
            <div key={g.label}>
              <dt>{g.label}</dt>
              <dd>{names(g.items)}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <div>{names(list.items)}</div>
      ))}
    </li>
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
