// Controlled setting groups shared by the first-run wizard and the Settings page.
import { useEffect, useState } from "react";
import cronstrue from "cronstrue";
import { Settings, api } from "../api";
import { Choice, Field, Toggle, fmtShortDate, fmtTime } from "./ui";

type Props = { s: Settings; set: (patch: Partial<Settings>) => void; advanced?: boolean };

export function GuideSettings({ s, set, advanced }: Props) {
  return (
    <div className="stack">
    <div className="grid-2">
      <Field label="Days of guide data" hint="How far ahead the output reaches (1–21).">
        <input type="number" min={1} max={21} value={s.guide_days} onChange={(e) => set({ guide_days: Number(e.target.value) })} />
      </Field>
      <Field label="Hours of past programmes to keep" hint="Lets players show what is already on.">
        <input type="number" min={0} max={48} value={s.guide_past_hours} onChange={(e) => set({ guide_past_hours: Number(e.target.value) })} />
      </Field>
      <Field label="Sync Dispatcharr channels every (minutes)">
        <input type="number" min={5} value={s.dispatcharr_sync_minutes} onChange={(e) => set({ dispatcharr_sync_minutes: Number(e.target.value) })} />
      </Field>
      {advanced && (
        <Field
          label="Sources to download at once"
          hint="Used by Refresh all sources (1–10). Each download is still read and saved one at a time, so more mostly uses more bandwidth and temporary disk space."
        >
          <input type="number" min={1} max={10} value={s.max_parallel_downloads} onChange={(e) => set({ max_parallel_downloads: Number(e.target.value) })} />
        </Field>
      )}
    </div>
    <RebuildSchedule s={s} set={set} />
    <Toggle
      checked={s.logo_fill_iptv}
      onChange={(v) => set({ logo_fill_iptv: v })}
      label="Fill in missing logos from iptv-org"
      hint="A channel none of whose sources has a logo gets iptv-org's (a free, public-domain list, downloaded once a day). Pick or upload logos on the Channels page."
    />
    <Toggle
      checked={s.logo_newest_gracenote}
      onChange={(v) => set({ logo_newest_gracenote: v })}
      label="Use the newest Gracenote logos"
      hint="Sources often give an older version of a channel's Gracenote logo (tmsimg.com) after the channel's look has changed. With this on, channels on Automatic get the newest version Gracenote has. Logos you picked stay as they are."
    />
    <Toggle
      checked={s.logo_prefer_iptv}
      onChange={(v) => set({ logo_prefer_iptv: v })}
      label="Prefer iptv-org's logos"
      hint="For channels on Automatic, iptv-org's logo comes before the sources' own, except Gracenote's. iptv-org's list is kept up to date by its community; the sources' other logos may be older."
    />
    </div>
  );
}

// ------------------------------------------------------------------ rebuild schedule

const SCHEDULE_PRESETS: [string, string][] = [
  ["Every hour", "0 * * * *"],
  ["Every 2 hours", "0 */2 * * *"],
  ["Every 4 hours", "0 */4 * * *"],
  ["Every 6 hours", "0 */6 * * *"],
  ["Daily at midnight", "0 0 * * *"],
  ["Daily at 6 AM", "0 6 * * *"],
];
const MIN_GAP_MINUTES = 5; // as the server (cron.py)

const cronParts = (expr: string) => expr.trim().split(/\s+/).filter(Boolean);

/** The values a cron field allows ("*\/15", "1-5", "0,30"), or null if it can't be read. */
function expand(field: string, low: number, high: number): number[] | null {
  const out = new Set<number>();
  for (const part of field.split(",")) {
    const m = /^(\*|\d+(?:-\d+)?)(?:\/(\d+))?$/.exec(part);
    if (!m) return null;
    const step = Number(m[2] ?? 1);
    let [a, b] = m[1] === "*" ? [low, high] : m[1].split("-").map(Number);
    if (b === undefined) b = m[2] ? high : a;
    if (step < 1 || a < low || b > high || a > b) return null;
    for (let v = a; v <= b; v += step) out.add(v);
  }
  return [...out].sort((x, y) => x - y);
}

/** The shortest time between two runs within a day, in minutes (null: can't tell here). */
function shortestGap(parts: string[]): number | null {
  const minutes = expand(parts[0], 0, 59);
  const hours = expand(parts[1], 0, 23);
  if (!minutes || !hours) return null;
  const times = hours.flatMap((h) => minutes.map((m) => h * 60 + m));
  let gap = Infinity;
  for (let i = 1; i < times.length; i++) gap = Math.min(gap, times[i] - times[i - 1]);
  if (parts.slice(2).every((p) => p === "*")) gap = Math.min(gap, 1440 - times[times.length - 1] + times[0]); // into the next day
  return gap;
}

/** What's wrong with a rebuild schedule, as far as the page can tell (the server checks it too). */
export function cronProblem(expr: string): string | null {
  const parts = cronParts(expr);
  if (parts.length !== 5) return "A cron expression has five parts: minute, hour, day of the month, month and day of the week, such as “0 * * * *”";
  try {
    cronstrue.toString(expr, { throwExceptionOnParseError: true });
  } catch (e) {
    return String(e).replace(/^Error:\s*/, "");
  }
  if (!["*", "?"].includes(parts[2]) && !["*", "?"].includes(parts[4])) return "Set the day of the month or the day of the week, not both";
  const gap = shortestGap(parts);
  if (gap !== null && gap < MIN_GAP_MINUTES) return `Rebuilding more often than every ${MIN_GAP_MINUTES} minutes isn't allowed`;
  return null;
}

/** What keeps these settings from being saved, if anything (Save is greyed out with it). */
export function settingsProblem(s: Settings): string | null {
  return s.build_cron !== undefined ? cronProblem(s.build_cron) : null;
}

function fmtRun(epoch: number): string {
  const sameDay = new Date(epoch * 1000).toDateString() === new Date().toDateString();
  return sameDay ? fmtTime(epoch) : `${fmtShortDate(epoch)}, ${fmtTime(epoch)}`;
}

function RebuildSchedule({ s, set }: Props) {
  const expr = s.build_cron ?? "";
  const local = cronProblem(expr);
  const [server, setServer] = useState<{ expr: string; error: string | null; next: number[] } | null>(null);
  useEffect(() => {
    if (local) return;
    let cancelled = false;
    const t = window.setTimeout(() => {
      const q = `expr=${encodeURIComponent(expr)}&tz=${encodeURIComponent(s.timezone || "")}`;
      api.get<{ ok: boolean; error: string | null; next: number[] }>(`/api/settings/cron?${q}`).then(
        (r) => !cancelled && setServer({ expr, error: r.error, next: r.next }),
        () => undefined,
      );
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(t);
    };
  }, [expr, s.timezone, local]);
  const checked = server && server.expr === expr ? server : null;
  const problem = local ?? checked?.error ?? null;
  const words = local ? null : cronstrue.toString(expr, { verbose: true });
  const tidy = cronParts(expr).join(" ");
  return (
    <div className="stack-sm">
      <Field
        label="Rebuild schedule (cron)"
        hint={`Minute, hour, day of the month, month, day of the week, in the guide's time zone (${s.timezone || "UTC"}). Builds also run after source updates.`}
      >
        <input className="mono" value={expr} spellCheck={false} onChange={(e) => set({ build_cron: e.target.value })} />
      </Field>
      {problem ? (
        <span className="error-text small">{problem}</span>
      ) : (
        <span className="muted small">
          {words}
          {checked && checked.next.length > 0 && <> · Next: {checked.next.map(fmtRun).join(", ")}</>}
        </span>
      )}
      <div className="row wrap gap schedule-presets">
        {SCHEDULE_PRESETS.map(([label, value]) => (
          <button key={value} type="button" className={`btn small${tidy === value ? " active" : ""}`} onClick={() => set({ build_cron: value })}>
            {label}
          </button>
        ))}
      </div>
      <Toggle
        checked={s.skip_build_if_recent}
        onChange={(v) => set({ skip_build_if_recent: v })}
        label="Skip a scheduled build right after another"
        hint="When a build finished in the last 15 minutes (after a source update, say) or is running, the scheduled one is skipped. Off: it always builds on schedule."
      />
    </div>
  );
}

export function MergeSettings({ s, set, advanced }: Props) {
  return (
    <div className="stack">
      <Choice
        value={s.merge_mode}
        onChange={(v) => set({ merge_mode: v })}
        options={[
          { value: "priority", label: "Priority order", hint: "Your top source decides the schedule. Others fill gaps and add missing details." },
          {
            value: "majority",
            label: "Majority vote",
            hint: "Where most sources agree on a programme and its times, that wins. With no majority it falls back to priority order.",
          },
        ]}
      />
      <div className="grid-2">
        <Field label="Description">
          <select value={s.description_strategy} onChange={(e) => set({ description_strategy: e.target.value as Settings["description_strategy"] })}>
            <option value="priority">From the highest-priority source that has one</option>
            <option value="longest">The longest one from any matching source</option>
          </select>
        </Field>
        <Field label="New / Live / Premiere flags">
          <select value={s.flag_strategy} onChange={(e) => set({ flag_strategy: e.target.value as Settings["flag_strategy"] })}>
            <option value="any">Set when any matching source sets it</option>
            <option value="priority">Only from the top matching source</option>
          </select>
        </Field>
      </div>
      <Toggle
        checked={s.live_replaces_new}
        onChange={(v) => set({ live_replaces_new: v })}
        label="Live replaces New"
        hint="A listing marked Live isn't also marked New in the guide: live already means new, and one badge is less clutter."
      />
      <Toggle
        checked={s.premiere_replaces_new}
        onChange={(v) => set({ premiere_replaces_new: v })}
        label="Premiere replaces New"
        hint="A listing marked Premiere isn't also marked New in the guide: a premiere is new already, and one badge is less clutter."
      />
      {advanced && (
        <div className="grid-2">
          <Field
            label="Films count as new for (years)"
            hint="Sources mark a film's first showing on a channel as a premiere, even a decades-old one. Premiere is kept only on films released this many years before the showing or since (0: this year only). Series premieres aren't affected."
          >
            <input type="number" min={0} max={100} value={s.new_film_years} onChange={(e) => set({ new_film_years: Number(e.target.value) })} />
          </Field>
        </div>
      )}
      {advanced && (
        <div className="grid-2">
          <Field label="Title similarity (0–100)" hint="How alike two titles must be to count as the same programme.">
            <input type="number" min={0} max={100} value={s.title_similarity} onChange={(e) => set({ title_similarity: Number(e.target.value) })} />
          </Field>
          <Field label="Minimum time overlap (0–1)" hint="Share of the shorter programme that must overlap.">
            <input type="number" min={0.1} max={1} step={0.05} value={s.min_overlap} onChange={(e) => set({ min_overlap: Number(e.target.value) })} />
          </Field>
          <Field label="Smallest gap to fill (minutes)">
            <input type="number" min={1} value={s.min_gap_fill_minutes} onChange={(e) => set({ min_gap_fill_minutes: Number(e.target.value) })} />
          </Field>
          <Field label="Auto-map match threshold (0–100)" hint="How closely a source channel name must match to be mapped automatically.">
            <input type="number" min={50} max={100} value={s.auto_map_threshold} onChange={(e) => set({ auto_map_threshold: Number(e.target.value) })} />
          </Field>
        </div>
      )}
    </div>
  );
}

export function IgnoreSettings({ s, set }: Props) {
  return (
    <div className="stack">
      <Toggle
        checked={s.ignore_teamarr_created}
        onChange={(v) => set({ ignore_teamarr_created: v })}
        label="Ignore channels Teamarr created"
        hint="Teamarr's event channels (tvg_id teamarr-event-…) already get their guide from Teamarr. They're hidden from the channel list, left out of the guide, and never touched by auto-assign."
      />
      <Toggle
        checked={s.ignore_teamarr_guides}
        onChange={(v) => set({ ignore_teamarr_guides: v })}
        label="Also ignore channels whose guide comes from Teamarr"
        hint="For example team channels you made yourself and pointed at Teamarr's EPG in Dispatcharr."
      />
    </div>
  );
}

export function AssignSettings({ s, set }: Props) {
  return (
    <div className="stack">
      <Field label="This app's address, as Dispatcharr sees it" hint={<>Dispatcharr downloads the guide from <code>{(s.public_base_url || "…").replace(/\/$/, "")}/epg.xml</code>.</>}>
        <input value={s.public_base_url} onChange={(e) => set({ public_base_url: e.target.value })} placeholder="http://epg-alligator:8080" />
      </Field>
      <Toggle
        checked={s.auto_assign_enabled}
        onChange={(v) => set({ auto_assign_enabled: v })}
        label="Auto-assign the guide in Dispatcharr"
        hint="Adds this app as an EPG source in Dispatcharr and links every selected channel to its guide after each build."
      />
      {s.auto_assign_enabled && (
        <>
          <Toggle
            checked={s.auto_assign_overwrite}
            onChange={(v) => set({ auto_assign_overwrite: v })}
            label="Overwrite existing assignments"
            hint="Off: channels that already have a guide in Dispatcharr are left alone. On: they are switched to this guide; each one's previous guide is remembered so it can be put back."
          />
          <Field label="EPG source name in Dispatcharr">
            <input value={s.dispatcharr_epg_source_name} onChange={(e) => set({ dispatcharr_epg_source_name: e.target.value })} />
          </Field>
        </>
      )}
    </div>
  );
}
