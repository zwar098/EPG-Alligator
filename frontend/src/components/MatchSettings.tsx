// How auto-mapping matches channels, and how alike names must be, with what another number would do.
import { useState } from "react";
import { MatchPreview, Settings, api } from "../api";
import { ErrorNote, useAction, useApi, useDebounced } from "./ui";

const DEFAULT = 88;
const LISTED = 30;

export default function MatchSettings() {
  const settings = useApi<Settings>("/api/settings");
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState<string | null>(null); // null: as saved
  const saved = settings.data?.auto_map_threshold;
  const value = typed ?? String(saved ?? "");
  const n = Number(value);
  const ok = value.trim() !== "" && Number.isInteger(n) && n >= 50 && n <= 100;
  const asked = useDebounced(ok ? n : null);
  const { data: p, error, loading } = useApi<MatchPreview>(open && asked !== null ? `/api/channels/automap/preview?threshold=${asked}` : null);
  const save = useAction();
  const dirty = saved !== undefined && value !== String(saved);
  const submit = () =>
    save.run(async () => {
      await api.put("/api/settings", { auto_map_threshold: n });
      await settings.reload();
      setTyped(null);
    });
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
      <summary>How auto-mapping matches channels</summary>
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
            <input type="number" min={50} max={100} value={value} disabled={!settings.data} onChange={(e) => setTyped(e.target.value)} />%
          </label>
          {ok && n !== DEFAULT && <button className="link-btn small" onClick={() => setTyped(String(DEFAULT))}>Reset to {DEFAULT}</button>}
          {dirty && (
            <>
              <button className="btn small" disabled={save.busy} onClick={() => setTyped(null)}>Discard</button>
              <button className="btn small primary" disabled={save.busy || !ok} onClick={submit}>{save.busy ? "Saving…" : "Save"}</button>
            </>
          )}
        </div>
        {!ok && settings.data && <p className="warn-text">Use a whole number from 50 to 100.</p>}
        <ErrorNote error={save.error || settings.error || error} />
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
