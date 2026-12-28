// How a listing was made, for the programme details: the steps from the sources to the guide, what
// was checked without changing anything, and what each source says.
import { useNavigate } from "react-router-dom";
import { FieldChange, HistoryStep, SourceVersions } from "../api";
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
  if (field === "original_air_date" && typeof value === "string") return <>{fmtDay(value)}</>;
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
    <div>
      <span className="sample-label">How this listing was made</span>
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
    </div>
  );
}

const SAYS: [keyof SourceVersions["rows"][number], string][] = [
  ["is_live", "Live"], ["is_new", "New"], ["is_premiere", "Premiere"], ["previously_shown", "Repeat"],
];

export function SourcesSay({ versions, start, stop }: { versions: SourceVersions; start: number; stop: number }) {
  if (versions.rows.length === 0) return null;
  return (
    <details className="history-more">
      <summary>What each source says</summary>
      <p className="muted small">
        Best source first, as downloaded.
        {versions.newer && " A source has updated since this guide was built, so this may be newer than what the build used."}
      </p>
      <table className="table compact">
        <thead>
          <tr>
            <th>Source</th>
            <th>Listing</th>
            <th>Times</th>
          </tr>
        </thead>
        <tbody>
          {versions.rows.map((r, i) => (
            <tr key={i}>
              <td>
                {r.source}
                <div className="muted small">
                  {r.used ? "Used" : r.state === "off" ? "Switched off" : r.state === "stale" ? "Outdated" : r.title ? "Didn't match" : "Nothing listed"}
                </div>
              </td>
              <td>
                {r.title ?? <span className="muted">–</span>}
                {r.sub_title && <div>{r.sub_title}</div>}
                {r.desc && <div className="muted small">{r.desc}</div>}
                <div className="row gap wrap">
                  {SAYS.filter(([k]) => r[k]).map(([k, label]) => (
                    <Badge key={k} tone="muted">{label}</Badge>
                  ))}
                </div>
              </td>
              <td className="muted small nowrap">
                {r.start && r.stop ? (r.start === start && r.stop === stop ? "Same" : `${fmtTime(r.start)} – ${fmtTime(r.stop)}`) : ""}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}
