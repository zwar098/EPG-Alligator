// "Try it": what unsaved rule changes, or a fix, would do to the guide.
import { useState } from "react";
import { RuleTrial, TriedListing } from "../api";
import { Change, Value } from "./ListingHistory";
import { Modal, fmtDateTime, fmtTime, plural } from "./ui";

export const FIELD_LABELS: Record<string, string> = {
  title: "Title", sub_title: "Subtitle", desc: "Description", season: "Season", episode: "Episode", part: "Part",
  original_air_date: "Original air date", year: "Year", categories: "Categories", keywords: "Keywords", icon: "Poster",
  rating: "Rating", star_rating: "Star rating", is_new: "New", is_live: "Live", is_premiere: "Premiere",
  previously_shown: "Repeat", previously_shown_date: "First shown", credits: "Credits", country: "Country",
  language: "Language", onscreen: "Episode (as listed)", xmltv_ns: "Episode (xmltv_ns)", dd_progid: "Programme id",
  rating_system: "Rating system",
};

const TRIED_LABELS: Record<string, string> = { ...FIELD_LABELS, type: "Content type", icon: "Picture", picture_unsure: "Picture may change" };

// What the unsaved changes would do: the same change to many listings is one line.
export function Tried({ result, old, onClose }: { result: RuleTrial; old: boolean; onClose?: () => void }) {
  const [shown, setShown] = useState<TriedListing | null>(null);
  return (
    <div className="tried">
      <div className="row gap">
        <strong className="grow">
          {result.changed ? `${result.changed.toLocaleString()} of ${plural(result.listings, "listing")} would change` : "No listings would change"}
          {old && <span className="muted"> · Out of date: you've changed something since</span>}
        </strong>
        {onClose && <button className="icon-btn" aria-label="Close the results" onClick={onClose}>×</button>}
      </div>
      {!result.changed && <p className="muted small">With today's guide, that is. A rule or name can still matter for later listings.</p>}
      <div className="tried-fields small">
        {result.fields.map((f) => (
          <div key={f.field}>
            <div className="tried-field">
              {TRIED_LABELS[f.field] ?? f.field} <span className="muted">{f.count.toLocaleString()}</span>
            </div>
            {f.values.map((v, i) => (
              <details key={i}>
                <summary>
                  {f.field === "picture_unsure" ? "Depends on answers game-thumbs gives at the next build" : <Change field={f.field} before={v.before} after={v.after} />}
                  <span className="muted"> · {plural(v.count, "listing")}</span>
                </summary>
                <ul className="rule-airings">
                  {v.at.map((n) => {
                    const x = result.changes[n];
                    return (
                      <li key={n}>
                        <button className="link-btn small" onClick={() => setShown(x)}>{fmtDateTime(x.start)} · {x.channel}</button>
                        <span className="muted"> {[x.title, x.sub_title].filter(Boolean).join(" · ")}</span>
                      </li>
                    );
                  })}
                  {v.count > v.at.length && <li className="muted">and {(v.count - v.at.length).toLocaleString()} more</li>}
                </ul>
              </details>
            ))}
            {f.more > 0 && <div className="muted">and {plural(f.more, "other change")}</div>}
          </div>
        ))}
      </div>
      {shown && (
        <Modal title={shown.title ?? "Programme"} onClose={() => setShown(null)} wide>
          <div className="stack">
            <p className="muted">{shown.channel} · {fmtDateTime(shown.start)} – {fmtTime(shown.stop)}</p>
            <table className="table compact">
              <thead><tr><th>Field</th><th>Now</th><th>With your changes</th></tr></thead>
              <tbody>
                {shown.changes.map((c) => (
                  <tr key={c.field}>
                    <td className="muted nowrap">{TRIED_LABELS[c.field] ?? c.field}</td>
                    {c.field === "picture_unsure" ? <td colSpan={2}>Depends on answers game-thumbs gives at the next build</td> : (
                      <><td><Value field={c.field} value={c.before} /></td><td><Value field={c.field} value={c.after} /></td></>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Modal>
      )}
    </div>
  );
}
