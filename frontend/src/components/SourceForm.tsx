import { FormEvent, useState } from "react";
import { api, ApiError, Source } from "../api";
import { ErrorNote, Field, NumberInput, Toggle, useAction } from "./ui";

type Draft = Pick<Source, "name" | "kind" | "location" | "enabled" | "refresh_hours" | "stale_after_hours" | "time_offset_minutes"> & {
  user_agent: string;
};

const EMPTY: Draft = {
  name: "",
  kind: "url",
  location: "",
  enabled: true,
  refresh_hours: 12,
  stale_after_hours: 48,
  time_offset_minutes: 0,
  user_agent: "",
};

// As the server (sources.SourceBody).
function numberProblem(d: Draft): string | null {
  const between = (v: number, low: number, high: number) => v >= low && v <= high;
  if (!between(d.refresh_hours, 0.25, 336)) return "Check every is from 0.25 to 336 hours.";
  if (!between(d.stale_after_hours, 1, 1440)) return "Consider outdated after is from 1 to 1,440 hours.";
  if (!between(d.time_offset_minutes, -1440, 1440)) return "Time correction is from -1,440 to 1,440 minutes; 0 for none.";
  return null;
}

export default function SourceForm({ source, onSaved, onCancel }: { source?: Source; onSaved: (s: Source) => void; onCancel?: () => void }) {
  const [d, setD] = useState<Draft>(source ? { ...source, user_agent: source.user_agent ?? "" } : EMPTY);
  const [advanced, setAdvanced] = useState(false);
  const [same, setSame] = useState(false); // another source has this address, which may be meant
  const { busy, error, setError, run } = useAction();
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => (setSame(false), setD((prev) => ({ ...prev, [k]: v })));

  const upload = (file: File) =>
    run(async () => {
      const form = new FormData();
      form.append("file", file);
      const r = await api.post<{ path: string }>("/api/sources/upload", form);
      set("location", r.path);
      if (!d.name) set("name", file.name.replace(/\.(xml|gz|xmltv)+$/i, ""));
    });

  const submit = (e: FormEvent) => (e.preventDefault(), save(false));
  const save = (sameAddress: boolean) => {
    const problem = numberProblem(d);
    if (problem) return setAdvanced(true), setError(problem);
    run(async () => {
      const body = { ...d, user_agent: d.user_agent.trim() || null, same_address: sameAddress };
      setSame(false);
      const saved = await (source ? api.put<Source>(`/api/sources/${source.id}`, body) : api.post<Source>("/api/sources", body)).catch((x) => {
        if (x instanceof ApiError && x.status === 409) setSame(true);
        throw x;
      });
      onSaved(saved);
      if (!source) setD(EMPTY);
    });
  };

  return (
    <form className="stack" onSubmit={submit}>
      <div className="grid-2">
        <Field label="Name">
          <input value={d.name} onChange={(e) => set("name", e.target.value)} placeholder="e.g. Provider A" required />
        </Field>
        <Field label="Type">
          <select value={d.kind} onChange={(e) => set("kind", e.target.value as Draft["kind"])}>
            <option value="url">XMLTV URL</option>
            <option value="file">XMLTV file</option>
          </select>
        </Field>
      </div>
      {d.kind === "url" ? (
        <Field label="URL" hint="Plain or gzipped XMLTV.">
          <input value={d.location} onChange={(e) => set("location", e.target.value)} placeholder="https://example.com/guide.xml.gz" spellCheck={false} required />
        </Field>
      ) : (
        <Field label="File" hint="Upload a file, or enter a path inside the container (for example a mounted folder).">
          <div className="row gap">
            <input className="grow" value={d.location} onChange={(e) => set("location", e.target.value)} placeholder="/config/uploads/guide.xml" spellCheck={false} required />
            <label className="btn">
              Upload
              <input type="file" hidden accept=".xml,.gz,.xmltv" onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = ""; // the same file can be picked again
                if (f) upload(f);
              }} />
            </label>
          </div>
        </Field>
      )}
      <div className="grid-2">
        <Field label="Check every (hours)" hint="How often to look for a newer guide.">
          <NumberInput min={0.25} step={0.25} max={336} value={d.refresh_hours} onChange={(v) => set("refresh_hours", v)} />
        </Field>
      </div>
      <Toggle checked={d.enabled} onChange={(v) => set("enabled", v)} label="Enabled" />
      <button type="button" className="link-btn" onClick={() => setAdvanced(!advanced)}>
        {advanced ? "Hide" : "Show"} advanced options
      </button>
      {advanced && (
        <div className="grid-2">
          <Field label="Consider outdated after (hours)" hint="Data older than this is only used when no up-to-date source has the channel.">
            <NumberInput min={1} max={1440} value={d.stale_after_hours} onChange={(v) => set("stale_after_hours", v)} />
          </Field>
          <Field label="Time correction (minutes)" hint="Shift every time in this source; for feeds with wrong time zones.">
            <NumberInput min={-1440} max={1440} value={d.time_offset_minutes} onChange={(v) => set("time_offset_minutes", v)} />
          </Field>
          <Field label="User agent" hint="Some providers require a specific one.">
            <input value={d.user_agent} onChange={(e) => set("user_agent", e.target.value)} placeholder="Default" spellCheck={false} />
          </Field>
        </div>
      )}
      <ErrorNote error={error} />
      <div className="row gap end">
        {onCancel && (
          <button type="button" className="btn" onClick={onCancel}>
            Cancel
          </button>
        )}
        {same && error && (
          <button type="button" className="btn" disabled={busy} onClick={() => save(true)}>
            {source ? "Save anyway" : "Add anyway"}
          </button>
        )}
        <button className="btn primary" disabled={busy}>
          {busy ? "Saving…" : source ? "Save source" : "Add source"}
        </button>
      </div>
    </form>
  );
}
