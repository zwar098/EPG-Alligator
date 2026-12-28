// Which Dispatcharr channels are left out (Teamarr's), on the Channels page.
import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { IgnoredSummary, Settings, api } from "../api";
import { ErrorNote, Toggle, plural, useAction, useApi } from "./ui";

type Rules = Pick<Settings, "ignore_teamarr_created" | "ignore_teamarr_guides">;

export function ignoredWhy(summary: IgnoredSummary): string {
  return Object.entries(summary.reasons)
    .map(([why, n]) => `${plural(n, "channel")} hidden: ${why[0].toLowerCase()}${why.slice(1)}`)
    .join("; ");
}

/** `onSaved`: the channel list may have changed. */
export default function IgnoredChannels({ summary, onSaved }: { summary: IgnoredSummary | null; onSaved: () => void }) {
  const settings = useApi<Settings>("/api/settings");
  const [draft, setDraft] = useState<Partial<Rules>>({});
  const save = useAction();
  const { hash } = useLocation();
  const [open, setOpen] = useState(hash === "#ignored");
  useEffect(() => {
    if (hash === "#ignored") setOpen(true);
  }, [hash]);
  const s = settings.data;
  const now = s && { ignore_teamarr_created: s.ignore_teamarr_created, ignore_teamarr_guides: s.ignore_teamarr_guides, ...draft };
  const dirty = !!s && !!now && (now.ignore_teamarr_created !== s.ignore_teamarr_created || now.ignore_teamarr_guides !== s.ignore_teamarr_guides);
  const submit = () =>
    save.run(async () => {
      settings.setData(await api.put<Settings>("/api/settings", now));
      setDraft({});
      onSaved();
    });
  return (
    <details className="match-settings small" id="ignored" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        Ignored channels{!!summary?.count && <span className="muted"> · {summary.count} hidden</span>}
      </summary>
      <div className="stack-sm">
        {!!summary?.count && <p className="muted">{ignoredWhy(summary)}.</p>}
        {now && (
          <>
            <Toggle
              checked={now.ignore_teamarr_created}
              onChange={(v) => setDraft((d) => ({ ...d, ignore_teamarr_created: v }))}
              label="Ignore channels Teamarr created"
              hint="Teamarr already gives its event channels a guide. They're hidden from this list, left out of the guide, and never touched by auto-assign."
            />
            <Toggle
              checked={now.ignore_teamarr_guides}
              onChange={(v) => setDraft((d) => ({ ...d, ignore_teamarr_guides: v }))}
              label="Also ignore channels whose guide comes from Teamarr"
              hint="For example, team channels you made yourself and pointed at Teamarr's EPG in Dispatcharr."
            />
          </>
        )}
        {dirty && (
          <div className="row gap">
            <button className="btn small" disabled={save.busy} onClick={() => setDraft({})}>Discard</button>
            <button className="btn small primary" disabled={save.busy} onClick={submit}>{save.busy ? "Saving…" : "Save"}</button>
          </div>
        )}
        <ErrorNote error={save.error || settings.error} />
      </div>
    </details>
  );
}
