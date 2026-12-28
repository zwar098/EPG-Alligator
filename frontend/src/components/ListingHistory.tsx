// How a listing was made, for the programme details: the steps from the sources to the guide, what
// was checked without changing anything, and what each source says.
import { Link } from "react-router-dom";
import { FieldChange, HistoryStep, SourceVersions } from "../api";
import { Badge, fmtTime } from "./ui";

const ANSWERS: Record<string, string> = { ok: "found", missing: "not found", wrong: "a different team" };

export function Value({ field, value }: { field: string; value: unknown }) {
  if (value === null || value === undefined) return <span className="muted">none</span>;
  if (value === true) return <>yes</>;
  if (field === "icon" && typeof value === "string") return <img className="step-pic" src={value} alt="" loading="lazy" />;
  if (Array.isArray(value)) return <>{value.join(", ")}</>;
  if (typeof value === "object") return <>{Object.values(value as Record<string, string[]>).flat().join(", ")}</>;
  return <>{String(value)}</>;
}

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

export function HistorySteps({ steps, checked, labels, onSkip }: { steps: HistoryStep[]; checked: string[]; labels: Record<string, string>; onSkip: (rule: string) => void }) {
  return (
    <div>
      <span className="sample-label">How this listing was made</span>
      <ol className="history">
        {steps.map((s, i) => (
          <li key={i}>
            <div className="row gap wrap">
              <strong>{s.title}</strong>
              {s.setting ? (
                <Link className="small" to={s.setting.to}>
                  {s.setting.label}
                </Link>
              ) : (
                <span className="muted small">Always on</span>
              )}
              {!s.setting?.to.startsWith("/rules") && (
                <Link className="small" to={`/rules#${s.rule}`} title={`How “${s.title}” decides`}>
                  About this rule
                </Link>
              )}
              {s.skippable && (
                <button className="link-btn small" title={`Don't use “${s.title}” on this show`} onClick={() => onSkip(s.rule)}>
                  Not for this show
                </button>
              )}
            </div>
            <div className="small">{s.text}</div>
            {s.changes.map((c) => (
              <div key={c.field} className="small step-change">
                <span className="muted">{labels[c.field] ?? c.field}:</span> <Change {...c} />
              </div>
            ))}
            {s.tried.length > 0 && (
              <div className="small step-change">
                <span className="muted">Names tried with game-thumbs:</span>{" "}
                {s.tried.map(([league, , name, answer]) => `${name} in ${league} (${answer ? (ANSWERS[answer] ?? answer) : "no answer yet"})`).join("; ")}
              </div>
            )}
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
