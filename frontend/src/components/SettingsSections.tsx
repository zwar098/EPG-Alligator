// Controlled setting groups shared by the first-run wizard and the Settings page.
import { Settings } from "../api";
import { Choice, Field, Toggle } from "./ui";

type Props = { s: Settings; set: (patch: Partial<Settings>) => void; advanced?: boolean };

export function GuideSettings({ s, set, advanced }: Props) {
  return (
    <div className="grid-2">
      <Field label="Days of guide data" hint="How far ahead the output reaches (1–21).">
        <input type="number" min={1} max={21} value={s.guide_days} onChange={(e) => set({ guide_days: Number(e.target.value) })} />
      </Field>
      <Field label="Hours of past programmes to keep" hint="Lets players show what is already on.">
        <input type="number" min={0} max={48} value={s.guide_past_hours} onChange={(e) => set({ guide_past_hours: Number(e.target.value) })} />
      </Field>
      <Field label="Rebuild the guide every (minutes)" hint="Builds also run after each source refresh.">
        <input type="number" min={5} value={s.build_interval_minutes} onChange={(e) => set({ build_interval_minutes: Number(e.target.value) })} />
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
