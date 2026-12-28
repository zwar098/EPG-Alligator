// How a listing was made, for the programme details: the steps from the sources to the guide, what
// was checked without changing anything, what each source says, and the details used.
import { useNavigate } from "react-router-dom";
import { FieldChange, HistoryStep, ProgrammeDetail, SourceVersions } from "../api";
import { Badge, DotsMenu, fmtTime, MenuItem } from "./ui";

const ANSWERS: Record<string, string> = { ok: "found", missing: "not found", wrong: "a different team" };

/** "2026-12-27" as "Dec 27, 2026"; anything else as it is. */
function fmtDay(value: string): string {
  const day = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  return day ? new Date(+day[1], +day[2] - 1, +day[3]).toLocaleDateString(undefined, { dateStyle: "medium" }) : value;
}

export function Value({ field, value }: { field: string; value: unknown }) {
  if (value === null || value === undefined) return <span className="muted">none</span>;
  if (value === true) return <>yes</>;
  if (field === "icon" && typeof value === "string") return <img className="step-pic" src={value} alt="" loading="lazy" />;
  if ((field === "original_air_date" || field === "previously_shown_date") && typeof value === "string") return <>{fmtDay(value)}</>;
  if (Array.isArray(value)) return <>{value.join(", ")}</>;
  if (typeof value === "object") return <>{Object.values(value as Record<string, string[]>).flat().join(", ")}</>;
  return <>{String(value)}</>;
}

const FLAG_NAMES: Record<string, string> = { is_new: "New", is_live: "Live", is_premiere: "Premiere", previously_shown: "Repeat" };
const FLAGS = ["is_new", "is_live", "is_premiere", "previously_shown"];

/** "before → after" for one field. */
export function Change({ field, before, after }: FieldChange) {
  const flag = FLAGS.includes(field);
  return (
    <>
      {flag ? (before ? "yes" : "no") : <Value field={field} value={before} />}
      <span className="muted" aria-label="became"> → </span>
      {flag ? (after ? "yes" : "no") : <Value field={field} value={after} />}
    </>
  );
}

/** What a step changed: its flags on one line ("Live added · New removed"; not the flag the step is named after), then a line for each other field. */
function StepChanges({ step, changes, labels }: { step: string; changes: FieldChange[]; labels: Record<string, string> }) {
  const flags = changes.filter((c) => FLAGS.includes(c.field) && FLAG_NAMES[c.field] !== step);
  return (
    <>
      {flags.length > 0 && (
        <div className="step-change">{flags.map((c) => `${FLAG_NAMES[c.field]} ${c.after ? "added" : "removed"}`).join(" · ")}</div>
      )}
      {changes.filter((c) => !FLAGS.includes(c.field)).map((c) => {
        const label = labels[c.field] ?? c.field;
        const none = (v: unknown) => v === null || v === undefined;
        return (
          <div key={c.field} className="step-change">
            {none(c.before) ? (
              <>{label} added: <Value field={c.field} value={c.after} /></>
            ) : none(c.after) ? (
              <>{label} removed: <Value field={c.field} value={c.before} /></>
            ) : (
              <>{label}: <Change {...c} /></>
            )}
          </div>
        );
      })}
    </>
  );
}

export function HistorySteps({ steps, checked, labels, onSkip }: { steps: HistoryStep[]; checked: string[]; labels: Record<string, string>; onSkip: (rule: string) => void }) {
  const go = useNavigate();
  const choices = (s: HistoryStep): MenuItem[] => {
    const { setting } = s;
    const own = setting?.to.startsWith("/rules");
    return [
      ...(s.skippable ? [{ label: "Turn off for this show", onClick: () => onSkip(s.rule) }] : []),
      ...(setting ? [{ label: own ? setting.label : `Open ${setting.label}`, onClick: () => go(setting.to) }] : []),
      ...(own ? [] : [{ label: "About this rule", onClick: () => go(`/rules#${s.rule}`) }]),
    ];
  };
  return (
    <details className="history-more" open>
      <summary>How this listing was made</summary>
      <ol className="history">
        {steps.map((s, i) => (
          <li key={i}>
            <strong>{s.label}</strong>
            <div className="step-body">
              <div>{s.text}</div>
              {s.note && <div className="step-change">{s.note}</div>}
              <StepChanges step={s.label} changes={s.changes} labels={labels} />
              {s.tried.length > 0 && (
                <div className="step-change">
                  Names tried with game-thumbs:{" "}
                  {s.tried.map(([league, , name, answer]) => `${name} in ${league} (${answer ? (ANSWERS[answer] ?? answer) : "no answer yet"})`).join("; ")}
                </div>
              )}
            </div>
            <DotsMenu label={`Options for “${s.name}”`} items={choices(s)} />
          </li>
        ))}
      </ol>
      {checked.length > 0 && (
        <p className="muted small">
          Also checked, no change: {checked.join(". ")}.
        </p>
      )}
    </details>
  );
}

const SAYS: [keyof SourceVersions["rows"][number], string][] = [
  ["is_live", "Live"], ["is_new", "New"], ["is_premiere", "Premiere"], ["previously_shown", "Repeat"],
];

type SourceRow = SourceVersions["rows"][number];

/** "title", "title and subtitle", "title, subtitle and times" */
const listed = (words: string[]) => (words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`);

const timesOf = (r: SourceRow) => (r.start && r.stop ? `${fmtTime(r.start)} – ${fmtTime(r.stop)}` : null);
const PARTS: [string, (r: SourceRow) => string | null][] = [
  ["title", (r) => r.title], ["subtitle", (r) => r.sub_title], ["description", (r) => r.desc], ["times", timesOf],
];

/** A source below the best one (`above[0]`): the parts it has of its own, then which are the same as which source's. */
function Compared({ row, above }: { row: SourceRow; above: SourceRow[] }) {
  const best = above[0];
  const same = new Map<string, string[]>(); // source -> the parts that are the same as its
  const own: [string, string][] = [];
  const notes: string[] = [];
  for (const [part, of] of PARTS) {
    const value = of(row);
    if (!value) {
      if (of(best)) notes.push(`No ${part}`);
      continue;
    }
    const twin = above.find((r) => of(r) === value);
    // Some sources end their descriptions with the genres and date: only that ending is worth showing.
    const start = twin || part !== "description" ? undefined : above.find((r) => r.desc && value.startsWith(r.desc));
    const match = twin ?? start;
    if (match) same.set(match.source, [...(same.get(match.source) ?? []), part]);
    else own.push([part, value]);
    if (start?.desc) notes.push(`Description also ends with “${value.slice(start.desc.length).trim()}”`);
  }
  const unmarked = SAYS.filter(([k]) => best[k] && !row[k]).map(([, label]) => label);
  if (unmarked.length) notes.push(`Not marked ${unmarked.join(" or ")}`);
  return (
    <>
      {own.map(([part, value]) => (
        <div key={part} className={part === "title" || part === "subtitle" ? undefined : "step-change"}>
          <span className="muted">{part[0].toUpperCase() + part.slice(1)}:</span> {value}
        </div>
      ))}
      {[...same].map(([source, parts]) => (
        <div key={source} className="step-change">Same {listed(parts)} as {source}</div>
      ))}
      {notes.length > 0 && <div className="step-change">{notes.join(" · ")}</div>}
    </>
  );
}

export function SourcesSay({ versions, start, stop }: { versions: SourceVersions; start: number; stop: number }) {
  const { rows } = versions;
  if (rows.length === 0) return null;
  const withListing = rows.filter((r) => r.title);
  return (
    <details className="history-more">
      <summary>What each source says</summary>
      <p className="muted small">
        {withListing.length > 1 ? "Best source first. The others are compared with the ones above them." : "As downloaded."}
        {versions.newer && " A source has updated since this guide was built, so this may be newer than what the build used."}
      </p>
      <ol className="history said">
        {rows.map((r, i) => {
          const above = rows.slice(0, i).filter((x) => x.title);
          const state = r.used ? null : r.state === "off" ? "Switched off" : r.state === "stale" ? "Outdated" : r.title ? "Didn't match" : null;
          return (
            <li key={i}>
              <div>
                <strong>{r.source}</strong>
                {state && <div className="muted small">{state}</div>}
              </div>
              <div className="step-body">
                {!r.title ? (
                  <div className="step-change">Nothing listed</div>
                ) : above.length > 0 ? (
                  <Compared row={r} above={above} />
                ) : (
                  <>
                    <div>{r.title}</div>
                    {r.sub_title && <div>{r.sub_title}</div>}
                    {r.desc && <div className="step-change">{r.desc}</div>}
                    {(r.start !== start || r.stop !== stop) && <div className="step-change">Times: {timesOf(r)}</div>}
                  </>
                )}
              </div>
              <div className="row gap wrap top">
                {SAYS.filter(([k]) => r[k]).map(([k, label]) => (
                  <Badge key={k} tone="muted">{label}</Badge>
                ))}
              </div>
            </li>
          );
        })}
      </ol>
    </details>
  );
}

// The order details are shown in; any not named here come last.
const DETAILS = [
  "title", "sub_title", "desc", "season", "episode", "part", "categories", "keywords", "is_live", "is_new", "is_premiere",
  "previously_shown", "original_air_date", "previously_shown_date", "year", "rating", "rating_system", "star_rating",
  "credits", "country", "language", "icon", "onscreen", "xmltv_ns", "dd_progid",
];

/** Where a detail came from: a source, ESPN, TMDB, or a guess. */
function cameFrom(d: ProgrammeDetail, field: string): string | null {
  const from = d.provenance[field];
  if (from) return from;
  if (field === "rating_system") return d.provenance.rating ?? null;
  if (field !== "categories" && field !== "keywords") return null;
  // Put together from every source the listing uses.
  if (d.sources.length < 2) return d.sources[0] ?? null;
  return d.sources.length === d.versions.rows.length ? "All sources" : d.sources.join(" + ");
}

export function DetailsUsed({ d, labels }: { d: ProgrammeDetail; labels: Record<string, string> }) {
  const place = (k: string) => (DETAILS.includes(k) ? DETAILS.indexOf(k) : DETAILS.length);
  const fields = Object.entries(d.data)
    .filter(([k, v]) => v !== null && v !== "" && v !== false && !(k === "previously_shown_date" && v === d.data.original_air_date))
    .sort(([a], [b]) => place(a) - place(b));
  const main = d.sources[0] ?? null; // the best source; only details from elsewhere say so
  return (
    <details className="history-more">
      <summary>Details used</summary>
      <p className="muted small">Before formatting.{main && ` From ${main} unless noted.`}</p>
      <ol className="history said">
        {fields.map(([k, v]) => {
          const from = cameFrom(d, k);
          return (
            <li key={k}>
              <strong>{labels[k] ?? k}</strong>
              <div className="step-body">
                {v === true ? (
                  "Yes"
                ) : k === "credits" && typeof v === "object" ? (
                  Object.entries(v as Record<string, string[]>).map(([role, names]) => (
                    <div key={role}>
                      <span className="muted">{role}:</span> {names.join(", ")}
                    </div>
                  ))
                ) : (
                  <Value field={k} value={v} />
                )}
              </div>
              <div className="muted small">{from !== main && from}</div>
            </li>
          );
        })}
      </ol>
    </details>
  );
}
