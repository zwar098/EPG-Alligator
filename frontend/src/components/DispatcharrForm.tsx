import { useState } from "react";
import { api, Settings } from "../api";
import { Choice, ErrorNote, Field, useAction } from "./ui";

const KEYS = ["dispatcharr_url", "dispatcharr_auth_mode", "dispatcharr_api_key", "dispatcharr_username", "dispatcharr_password"] as const;
const text = (v: unknown) => (typeof v === "string" ? v : "");

/** The connection's settings, trimmed. The key and password are blank unless typed, which keeps the saved ones. */
const connection = (s: Settings) => Object.fromEntries(KEYS.map((k) => [k, k === "dispatcharr_api_key" || k === "dispatcharr_password" ? text(s[k]) : text(s[k]).trim()]));

/** How to reach Dispatcharr, with a test of what's typed. */
export function ConnectionSettings({ s, set }: { s: Settings; set: (patch: Partial<Settings>) => void }) {
  const [tested, setTested] = useState<string | null>(null);
  const test = useAction();
  const change = (patch: Partial<Settings>) => (setTested(null), set(patch));
  const runTest = () =>
    test.run(async () => {
      setTested(null);
      const r = await api.post<{ channels: number }>("/api/dispatcharr/test", connection(s));
      setTested(`Connected. Dispatcharr has ${r.channels} channels.`);
    });
  const mode = s.dispatcharr_auth_mode;
  return (
    <div className="stack">
      <Field label="Dispatcharr URL" hint="The address this container uses to reach Dispatcharr.">
        <input value={s.dispatcharr_url} onChange={(e) => change({ dispatcharr_url: e.target.value })} placeholder="http://dispatcharr:9191" spellCheck={false} />
      </Field>
      <Choice
        value={mode}
        onChange={(v) => change({ dispatcharr_auth_mode: v })}
        options={[
          { value: "api_key", label: "API key", hint: "Create one in Dispatcharr under your user settings." },
          { value: "password", label: "Username and password", hint: "An admin account." },
        ]}
      />
      {mode === "api_key" ? (
        <Field label="API key">
          <input type="password" value={text(s.dispatcharr_api_key)} onChange={(e) => change({ dispatcharr_api_key: e.target.value })} placeholder={s.has_dispatcharr_api_key ? "Saved (leave blank to keep)" : ""} autoComplete="off" />
        </Field>
      ) : (
        <div className="grid-2">
          <Field label="Username">
            <input value={s.dispatcharr_username} onChange={(e) => change({ dispatcharr_username: e.target.value })} autoComplete="off" spellCheck={false} />
          </Field>
          <Field label="Password">
            <input type="password" value={text(s.dispatcharr_password)} onChange={(e) => change({ dispatcharr_password: e.target.value })} placeholder={s.has_dispatcharr_password ? "Saved (leave blank to keep)" : ""} autoComplete="new-password" />
          </Field>
        </div>
      )}
      <div className="row gap wrap">
        <button type="button" className="btn" onClick={runTest} disabled={test.busy || !s.dispatcharr_url.trim()}>
          {test.busy ? "Testing…" : "Test connection"}
        </button>
        {tested && <span className="ok-text small">{tested}</span>}
      </div>
      <ErrorNote error={test.error} />
    </div>
  );
}

/** The connection on its own, for the setup wizard. */
export default function DispatcharrForm({ settings, onSaved, saveLabel = "Save" }: { settings: Settings; onSaved: (s: Settings) => void; saveLabel?: string }) {
  const [draft, setDraft] = useState(settings);
  const save = useAction();
  const runSave = () => save.run(async () => onSaved(await api.put<Settings>("/api/settings", connection(draft))));
  return (
    <div className="stack">
      <ConnectionSettings s={draft} set={(p) => setDraft((d) => ({ ...d, ...p }))} />
      <ErrorNote error={save.error} />
      <div className="row gap end">
        <button className="btn primary" onClick={runSave} disabled={save.busy || !draft.dispatcharr_url.trim()}>
          {save.busy ? "Saving…" : saveLabel}
        </button>
      </div>
    </div>
  );
}
