// Which Dispatcharr channels are left out (Teamarr's), on the Channels page.
import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { IgnoredSummary, Settings } from "../api";
import { DirtyDot, Toggle, plural } from "./ui";

export type IgnoreRules = Pick<Settings, "ignore_teamarr_created" | "ignore_teamarr_guides">;

export function ignoredWhy(summary: IgnoredSummary): string {
  return Object.entries(summary.reasons)
    .map(([why, n]) => `${plural(n, "channel")} hidden: ${why[0].toLowerCase()}${why.slice(1)}`)
    .join("; ");
}

/** `rules`: as edited; the page saves them. */
export default function IgnoredChannels({ summary, rules: now, edited, onChange }: {
  summary: IgnoredSummary | null;
  rules: IgnoreRules | null;
  edited: boolean;
  onChange: (p: Partial<IgnoreRules>) => void;
}) {
  const { hash } = useLocation();
  const [open, setOpen] = useState(hash === "#ignored");
  useEffect(() => {
    if (hash === "#ignored") setOpen(true);
  }, [hash]);
  return (
    <details className="match-settings small" id="ignored" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        Ignored channels{edited && <DirtyDot />}{!!summary?.count && <span className="muted"> · {summary.count} hidden</span>}
      </summary>
      <div className="stack-sm">
        {!!summary?.count && <p className="muted">{ignoredWhy(summary)}.</p>}
        {now && (
          <>
            <Toggle
              checked={now.ignore_teamarr_created}
              onChange={(v) => onChange({ ignore_teamarr_created: v })}
              label="Ignore channels Teamarr created"
              hint="Teamarr already gives its event channels a guide. They're hidden from this list, left out of the guide, and never touched by auto-assign."
            />
            <Toggle
              checked={now.ignore_teamarr_guides}
              onChange={(v) => onChange({ ignore_teamarr_guides: v })}
              label="Also ignore channels whose guide comes from Teamarr"
              hint="For example, team channels you made yourself and pointed at Teamarr's EPG in Dispatcharr."
            />
          </>
        )}
      </div>
    </details>
  );
}
