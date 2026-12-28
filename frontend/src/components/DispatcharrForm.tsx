import { useState } from "react";
import { api, Settings } from "../api";
import { Choice, ErrorNote, Field, useAction, useUnsaved } from "./ui";

type Props = { settings: Settings; onSaved: (s: Settings) => void; saveLabel?: string };

export default function DispatcharrForm({ settings, onSaved, saveLabel = "Save" }: Props) {
  const [url, setUrl] = useState(settings.dispatcharr_url);
  const [mode, setMode] = useState(settings.dispatcharr_auth_mode);
  const [apiKey, setApiKey] = useState("");
  const [username, setUsername] = useState(settings.dispatcharr_username);
  const [password, setPassword] = useState("");
  const [tested, setTested] = useState<string | null>(null);
  const test = useAction();
  const save = useAction();

  useUnsaved("connection", url !== settings.dispatcharr_url || mode !== settings.dispatcharr_auth_mode || apiKey !== "" ||
    username !== settings.dispatcharr_username || password !== "");

  const body = {
    dispatcharr_url: url.trim(),
    dispatcharr_auth_mode: mode,
    dispatcharr_api_key: apiKey,
    dispatcharr_username: username.trim(),
    dispatcharr_password: password,
  };

  const runTest = () =>
    test.run(async () => {
      setTested(null);
      const r = await api.post<{ channels: number }>("/api/dispatcharr/test", body);
      setTested(`Connected. Dispatcharr has ${r.channels} channels.`);
    });

  const runSave = () =>
    save.run(async () => {
      const s = await api.put<Settings>("/api/settings", body);
      setUrl(s.dispatcharr_url); // as saved
      setUsername(s.dispatcharr_username);
      setApiKey("");
      setPassword("");
      onSaved(s);
    });

  return (
    <div className="stack">
      <Field label="Dispatcharr URL" hint="The address this container uses to reach Dispatcharr.">
        <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="http://dispatcharr:9191" />
      </Field>
      <Choice
        value={mode}
        onChange={setMode}
        options={[
          { value: "api_key", label: "API key", hint: "Create one in Dispatcharr under your user settings." },
          { value: "password", label: "Username and password", hint: "An admin account." },
        ]}
      />
      {mode === "api_key" ? (
        <Field label="API key">
          <input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder={settings.has_dispatcharr_api_key ? "Saved (leave blank to keep)" : ""} autoComplete="off" />
        </Field>
      ) : (
        <div className="grid-2">
          <Field label="Username">
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" />
          </Field>
          <Field label="Password">
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder={settings.has_dispatcharr_password ? "Saved (leave blank to keep)" : ""} autoComplete="new-password" />
          </Field>
        </div>
      )}
      {tested && <div className="note note-ok">{tested}</div>}
      <ErrorNote error={test.error || save.error} />
      <div className="row gap end">
        <button className="btn" onClick={runTest} disabled={test.busy || !url}>
          {test.busy ? "Testing…" : "Test connection"}
        </button>
        <button className="btn primary" onClick={runSave} disabled={save.busy || !url}>
          {save.busy ? "Saving…" : saveLabel}
        </button>
      </div>
    </div>
  );
}
