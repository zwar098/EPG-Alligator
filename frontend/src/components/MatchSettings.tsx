// How auto-mapping matches channels, and how alike names must be, with what another number would do.
import { useState } from "react";
import { MatchPreview } from "../api";
import { DirtyDot, ErrorNote, useApi, useDebounced } from "./ui";

const DEFAULT = 88;
const LISTED = 30;

/** The number typed, or null when it can't be used. */
export function matchNumber(typed: string): number | null {
  const n = Number(typed);
  return typed.trim() !== "" && Number.isInteger(n) && n >= 50 && n <= 100 ? n : null;
}

/** `value`: as typed; the page saves it. Null until the settings are loaded. */
export default function MatchSettings({ value, edited, onChange }: { value: string | null; edited: boolean; onChange: (typed: string) => void }) {
  const [open, setOpen] = useState(false);
  const n = matchNumber(value ?? "");
  const ok = n !== null;
  const asked = useDebounced(n);
  const { data: p, error, loading } = useApi<MatchPreview>(open && asked !== null ? `/api/channels/automap/preview?threshold=${asked}` : null);
  const list = (rows: MatchPreview["added"]) => (
    <ul>
      {rows.slice(0, LISTED).map((r, i) => (
        <li key={i}>
          {r.channel} <span className="muted">→ {r.name}, {r.source}{r.score !== null && ` · ${r.score}% alike`}</span>
        </li>
      ))}
      {rows.length > LISTED && <li className="muted">and {rows.length - LISTED} more</li>}
    </ul>
  );

  return (
    <details className="match-settings small" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>How auto-mapping matches channels{edited && <DirtyDot />}</summary>
      <div className="stack-sm">
        <p>For each channel, every source is searched in this order, and the first that fits is used:</p>
        <ol>
          <li>The same id: the guide entry Dispatcharr had for the channel, or its tvg-id.</li>
          <li>The station inside the id: “MLBNetwork(MLBN).us” for MLB Network, “KGO(ABC)(KGO).us” for a channel named “(KGO)”.</li>
          <li>The name: a call sign in it, such as WFXT, or names alike enough. Quality words such as HD don't count.</li>
        </ol>
        <p>Another country's channel, or a different number, is never matched. If two fit equally well, neither is used. Click a channel to see what decided it.</p>
        <div className="row gap wrap">
          <label className="row gap">
            How alike names must be
            <input type="number" min={50} max={100} value={value ?? ""} disabled={value === null} onChange={(e) => onChange(e.target.value)} />%
          </label>
          {ok && n !== DEFAULT && <button className="link-btn small" onClick={() => onChange(String(DEFAULT))}>Reset to {DEFAULT}</button>}
        </div>
        {!ok && value !== null && <p className="warn-text">Use a whole number from 50 to 100.</p>}
        <ErrorNote error={error} />
        {ok && loading && <p className="muted">Working out what it would match…</p>}
        {ok && p && !loading && asked === n && (
          <>
            <p className="muted">
              {p.names > 0 && `${p.names} ${p.names === 1 ? "match" : "matches"} made by name now, the least alike ${p.lowest}%. `}
              {!p.added.length && !p.lost.length && `At ${n}%, auto-mapping would add and drop nothing.`}
            </p>
            {p.added.length > 0 && <div>At {n}%, Run Auto-Mapping would add {p.added.length}:{list(p.added)}</div>}
            {p.lost.length > 0 && <div>At {n}%, it wouldn't make {p.lost.length} of the matches you have now. They stay unless you remove them:{list(p.lost)}</div>}
          </>
        )}
      </div>
    </details>
  );
}
