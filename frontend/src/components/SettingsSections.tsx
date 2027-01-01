// Controlled setting groups shared by the first-run wizard and the Settings page.
import { Link } from "react-router-dom";
import { useEffect, useState } from "react";
import cronstrue from "cronstrue";
import { Settings, api } from "../api";
import { Choice, ErrorNote, Field, NumberInput, Toggle, fmtShortDate, fmtTime, useAction } from "./ui";

type Props = { s: Settings; set: (patch: Partial<Settings>) => void; advanced?: boolean };

export function GuideSettings({ s, set }: Props) {
  return (
    <div className="stack">
      <div className="grid-3">
        <Field label="Days ahead" hint="How far ahead the guide reaches (1–21).">
          <NumberInput min={1} max={21} value={s.guide_days} onChange={(v) => set({ guide_days: v })} />
        </Field>
        <Field label="Past hours to keep" hint="Lets players show what is already on (0–48).">
          <NumberInput min={0} max={48} value={s.guide_past_hours} onChange={(v) => set({ guide_past_hours: v })} />
        </Field>
        <Field label="Time zone" hint="For rebuild times, which day a game counts as, and times in the guide and in alerts. For example, America/New_York.">
          <input value={s.timezone} onChange={(e) => set({ timezone: e.target.value })} placeholder="UTC" spellCheck={false} />
        </Field>
      </div>
      <RebuildSchedule s={s} set={set} />
    </div>
  );
}

export function LogoSettings({ s, set }: Props) {
  return (
    <div className="stack">
      <p className="muted small">For channels set to Automatic. Logos you picked on the Guide or Channels page don't change.</p>
      <Field label="Prefer logos for" hint="Match your player's background.">
        <select value={s.logo_background} onChange={(e) => set({ logo_background: e.target.value as Settings["logo_background"] })}>
          <option value="dark">Dark backgrounds</option>
          <option value="light">Light backgrounds</option>
        </select>
      </Field>
      <Toggle
        checked={s.logo_stations}
        onChange={(v) => set({ logo_stations: v })}
        label="Use local stations' own logos"
        hint="Shows “ABC 7” instead of the ABC logo for channels with a call sign in the name, like “(WABC)”. Uses the network's logo if none is found."
      />
      <Toggle
        checked={s.logo_newest_gracenote}
        onChange={(v) => set({ logo_newest_gracenote: v })}
        label="Use the newest Gracenote logos"
        hint="Replaces outdated Gracenote logos from your sources with the latest version."
      />
      <Toggle
        checked={s.logo_fill_iptv}
        onChange={(v) => set({ logo_fill_iptv: v })}
        label="Use iptv-org for missing logos"
        hint="When none of a channel's sources has a logo, uses the one from iptv-org, a free list downloaded daily."
      />
      <Toggle
        checked={s.logo_prefer_iptv}
        onChange={(v) => set({ logo_prefer_iptv: v })}
        label="Use iptv-org before your sources"
        hint="Uses iptv-org's logo even when a source has one, except for Gracenote logos."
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

/** What must be fixed before saving, each with the Settings section it's in. */
export function settingsProblems(s: Settings): { section: string; text: string }[] {
  const found: [string, string | null][] = [
    ["dispatcharr", s.dispatcharr_sync_minutes !== undefined && !between(s.dispatcharr_sync_minutes, 5, WEEK) ? `Check for channel changes is every 5 to ${WEEK} minutes.` : null],
    ["guide", s.guide_days !== undefined && !between(s.guide_days, 1, 21) ? "Days ahead is from 1 to 21." : null],
    ["guide", s.guide_past_hours !== undefined && !between(s.guide_past_hours, 0, 48) ? "Past hours to keep is from 0 to 48." : null],
    ["guide", s.build_cron !== undefined ? cronProblem(s.build_cron) : null],
    ["merging", matchingProblem(s)],
    ["notifications", alertProblem(s)],
    ["backup", s.auto_backup && !s.backup_time ? "Choose a time for the automatic backups." : null],
    ["backup", s.backup_keep !== undefined && !between(s.backup_keep, 1, 30) ? "How many backups to keep is from 1 to 30." : null],
  ];
  return found.flatMap(([section, text]) => (text ? [{ section, text }] : []));
}

const between = (v: number, low: number, high: number) => v >= low && v <= high;

const WEEK = 7 * 24 * 60; // minutes, as the server (system.NUMBER_LIMITS)
const TWO_WEEKS = 24 * 14; // the most, as the server (system.ALERT_LIMITS)
function alertProblem(s: Settings): string | null {
  if (s.alert_down_hours !== undefined && !between(s.alert_down_hours, 0.25, TWO_WEEKS)) return `Alert after a source is down for: from 0.25 to ${TWO_WEEKS} hours.`;
  if (s.alert_guide_left_hours !== undefined && !between(s.alert_guide_left_hours, 1, TWO_WEEKS)) return `Alert when guide data left is under: from 1 to ${TWO_WEEKS} hours.`;
  if (s.alert_reminder_hours !== undefined && !between(s.alert_reminder_hours, 0, TWO_WEEKS)) return `Remind every: from 0 to ${TWO_WEEKS} hours.`;
  return null;
}

function matchingProblem(s: Settings): string | null {
  if (s.title_similarity !== undefined && !between(s.title_similarity, 1, 100)) return "How alike titles must be is from 1 to 100%.";
  if (s.min_overlap !== undefined && !between(s.min_overlap, 0.01, 1)) return "How much times must overlap is from 1 to 100%.";
  if (s.min_gap_fill_minutes !== undefined && !between(s.min_gap_fill_minutes, 1, 240)) return "Smallest gap to fill is from 1 to 240 minutes.";
  return null;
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
      <div className="field">
        <span className="field-label">Rebuild the guide</span>
        <div className="row wrap gap">
          {SCHEDULE_PRESETS.map(([label, value]) => (
            <button key={value} type="button" className={`btn small${tidy === value ? " active" : ""}`} onClick={() => set({ build_cron: value })}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <Field
        label="Or a schedule of your own (cron)"
        hint={`Minute, hour, day of the month, month, day of the week, in the time zone above (${s.timezone || "UTC"}). The guide also rebuilds after source updates.`}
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
      <Toggle
        checked={s.skip_build_if_recent}
        onChange={(v) => set({ skip_build_if_recent: v })}
        label="Skip if the guide was just rebuilt"
        hint="Skips a scheduled rebuild if one is running or finished in the last 15 minutes."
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
            hint: "Where most sources agree on a show and its times, that wins. With no majority it falls back to priority order.",
          },
        ]}
      />
      <div className="grid-2">
        <Field label="Which description to use">
          <select value={s.description_strategy} onChange={(e) => set({ description_strategy: e.target.value as Settings["description_strategy"] })}>
            <option value="priority">From the highest-priority source that has one</option>
            <option value="longest">The longest one from any matching source</option>
          </select>
        </Field>
        <Field label="When to mark New, Live or Premiere" hint="When one source says Live and another says Repeat, the higher-priority source decides.">
          <select value={s.flag_strategy} onChange={(e) => set({ flag_strategy: e.target.value as Settings["flag_strategy"] })}>
            <option value="any">Set when any matching source sets it</option>
            <option value="priority">Only from the top matching source</option>
          </select>
        </Field>
      </div>
      {advanced && (
        <p className="muted small">
          Whether Live and Premiere replace New, and how old a film can be and keep Premiere, are on the <Link to="/rules#live_replaces_new">Rules page</Link>.
        </p>
      )}
      {advanced && (
        <div className="grid-3">
          <Field label="How alike titles must be (%)" hint="For two listings to count as the same show.">
            <NumberInput min={1} max={100} value={s.title_similarity} onChange={(v) => set({ title_similarity: v })} />
          </Field>
          <Field label="How much times must overlap (%)" hint="Of the shorter listing.">
            <NumberInput min={1} max={100} step={5} value={Math.round(s.min_overlap * 100)} onChange={(v) => set({ min_overlap: v / 100 })} />
          </Field>
          <Field label="Smallest gap to fill (minutes)" hint="Shorter gaps in the top source stay empty.">
            <NumberInput min={1} max={240} value={s.min_gap_fill_minutes} onChange={(v) => set({ min_gap_fill_minutes: v })} />
          </Field>
        </div>
      )}
      {advanced && matchingProblem(s) && <span className="error-text small">{matchingProblem(s)}</span>}
    </div>
  );
}

/** `advanced`: also how often channels sync (Settings, not the wizard). */
export type AddressCheck = { problem: string | null; suggestion: string | null };
/** Whether an address leads to this app, or with none given, one that does. */
export const checkAddress = (url = "") => api.post<AddressCheck>("/api/address/check", { url, origin: window.location.origin });

/** What's wrong with this app's address, and a button for one that works. */
export function AddressProblem({ check, onUse }: { check: AddressCheck; onUse: (url: string) => void }) {
  return (
    <div className="note note-error stack-sm">
      <span>{check.problem}</span>
      {check.suggestion && (
        <button type="button" className="btn small" style={{ alignSelf: "flex-start" }} onClick={() => onUse(check.suggestion!)}>
          Use {check.suggestion}
        </button>
      )}
    </div>
  );
}

export function AssignSettings({ s, set, advanced }: Props) {
  const [checked, setChecked] = useState<AddressCheck | null>(null);
  const checking = useAction();
  const setAddress = (url: string) => (setChecked(null), checking.setError(null), set({ public_base_url: url }));
  const check = () => checking.run(async () => (setChecked(null), setChecked(await checkAddress(s.public_base_url))));
  return (
    <div className="stack">
      {advanced && (
        <Field label="Check for channel changes every (minutes)" hint="Picks up channels you add, rename or remove in Dispatcharr. At least 5.">
          <NumberInput min={5} max={WEEK} value={s.dispatcharr_sync_minutes} onChange={(v) => set({ dispatcharr_sync_minutes: v })} />
        </Field>
      )}
      <Field label="This app's address, as Dispatcharr sees it" hint={<>Dispatcharr downloads the guide from <code>{(s.public_base_url || "…").replace(/\/$/, "")}/epg.xml</code>.</>}>
        <input value={s.public_base_url} onChange={(e) => setAddress(e.target.value)} placeholder="http://epg-alligator:8080" spellCheck={false} />
      </Field>
      <div className="row gap wrap">
        <button type="button" className="btn" onClick={check} disabled={checking.busy || !s.public_base_url.trim()}>
          {checking.busy ? "Checking…" : "Check address"}
        </button>
        {checked && !checked.problem && <span className="ok-text small">This address leads here.</span>}
      </div>
      <ErrorNote error={checking.error} />
      {checked?.problem && <AddressProblem check={checked} onUse={setAddress} />}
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
