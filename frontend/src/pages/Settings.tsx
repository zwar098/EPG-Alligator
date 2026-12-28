import { ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { api, Settings as SettingsData } from "../api";
import { useActivity } from "../components/Activity";
import { BackupSection } from "../components/Backup";
import { ConnectionSettings } from "../components/DispatcharrForm";
import NotificationSettings from "../components/NotificationSettings";
import TmdbSettings from "../components/TmdbSettings";
import { AssignSettings, GuideSettings, LogoSettings, MergeSettings, settingsProblem } from "../components/SettingsSections";
import { ErrorNote, Field, PageHeader, Toggle, UnsavedContext, timeAgo, useAction, useApi, useLeaveWarning, useUnsaved } from "../components/ui";

const SECTIONS: [string, string][] = [
  ["dispatcharr", "Dispatcharr"], ["guide", "Guide"], ["merging", "Merging"], ["logos", "Logos"], ["tmdb", "TMDB"],
  ["notifications", "Notifications"], ["login", "Login"], ["backup", "Backup"],
];

export default function Settings() {
  const settings = useApi<SettingsData>("/api/settings");
  // "/settings#merging", from a listing's history or the links at the top: go to that section once
  // it's there. The key changes with every click, so the same link works twice.
  const { hash, key } = useLocation();
  const loaded = !!settings.data;
  useEffect(() => {
    if (loaded && hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [loaded, hash, key]);
  // The parts with edits not saved yet: one warning for all of them.
  const [unsaved, setUnsaved] = useState<string[]>([]);
  const report = useCallback((part: string, dirty: boolean) => setUnsaved((now) => (dirty === now.includes(part) ? now : dirty ? [...now, part] : now.filter((p) => p !== part))), []);
  useLeaveWarning(unsaved.length > 0, "settings");
  if (!settings.data) return <div className="muted">{settings.error ?? "Loading…"}</div>;
  const all = { settings: settings.data, onSaved: settings.setData };
  return (
    <UnsavedContext.Provider value={report}>
      <PageHeader title="Settings" subtitle="Each section has its own Save button. Changes apply only after you press it." />
      <nav className="settings-nav" aria-label="Sections">
        {SECTIONS.map(([id, title]) => (
          <Link key={id} className="btn" to={`#${id}`}>{title}</Link>
        ))}
      </nav>
      <div className="stack-lg settings">
        <Section id="dispatcharr">
          <DraftForm
            part="dispatcharr"
            {...all}
            render={(s, set) => (
              <>
                <Part title="Connection" about="How this app reaches Dispatcharr.">
                  <ConnectionSettings s={s} set={set} />
                </Part>
                <Part title="Channels and guide" about="What this app reads from Dispatcharr, and how the finished guide gets there.">
                  <AssignSettings s={s} set={set} advanced />
                  <AutoAssignNow settings={all.settings} reload={settings.reload} />
                </Part>
              </>
            )}
          />
        </Section>
        <Section id="guide">
          <DraftForm part="guide" {...all} render={(s, set) => <GuideSettings s={s} set={set} />} />
        </Section>
        <Section id="merging">
          <DraftForm part="merging" {...all} render={(s, set) => <MergeSettings s={s} set={set} advanced />} />
        </Section>
        <Section id="logos">
          <DraftForm part="logos" {...all} render={(s, set) => <LogoSettings s={s} set={set} />} />
        </Section>
        <Section id="tmdb">
          <DraftForm part="tmdb" {...all} render={(s, set) => <TmdbSettings s={s} set={set} />} />
        </Section>
        <Section id="notifications">
          <NotificationSettings {...all} />
        </Section>
        <Section id="login">
          <LoginSettings settings={settings.data} onSaved={settings.reload} />
        </Section>
        <Section id="backup">
          <BackupSection />
        </Section>
      </div>
    </UnsavedContext.Provider>
  );
}

function Section({ id, children }: { id: string; children: ReactNode }) {
  return (
    <section className="panel" id={id}>
      <h3>{SECTIONS.find(([s]) => s === id)![1]}</h3>
      {children}
    </section>
  );
}

/** One of a section's parts, under its own heading. */
function Part({ title, about, children }: { title: string; about: string; children: ReactNode }) {
  return (
    <div className="stack settings-part">
      <div>
        <h4>{title}</h4>
        <p className="muted small">{about}</p>
      </div>
      {children}
    </div>
  );
}

// A setting as it's compared: a key typed and cleared again is as it was, and spaces around text don't count.
const tidy = (v: unknown) => (typeof v === "string" ? v.trim() : v ?? "");
const same = (a: unknown, b: unknown) => JSON.stringify(tidy(a)) === JSON.stringify(tidy(b));

function DraftForm({ part, settings, onSaved, render }: {
  part: string;
  settings: SettingsData;
  onSaved: (s: SettingsData) => void;
  render: (s: SettingsData, set: (p: Partial<SettingsData>) => void) => ReactNode;
}) {
  const [draft, setDraft] = useState(settings);
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();
  // Saving another section brings new settings: this one's own edits stay.
  const before = useRef(settings);
  useEffect(() => {
    const old = before.current;
    before.current = settings;
    setDraft((d) => ({ ...settings, ...Object.fromEntries(Object.entries(d).filter(([k, v]) => !same(v, old[k]))) }));
  }, [settings]);
  const changed = Object.fromEntries(
    Object.entries(draft)
      .filter(([k, v]) => !k.startsWith("has_") && k !== "auto_assign_last" && k !== "auto_assign_previous" && !same(settings[k], v))
      .map(([k, v]) => [k, tidy(v)]),
  );
  const dirty = Object.keys(changed).length > 0;
  useUnsaved(part, dirty);
  const save = () =>
    run(async () => {
      const now = await api.put<SettingsData>("/api/settings", changed);
      setDraft(now); // as saved: a key goes blank again, an address may have been tidied
      onSaved(now);
      window.dispatchEvent(new Event("epgagg:status"));
      setSaved(true);
      window.setTimeout(() => setSaved(false), 2000);
    });
  return (
    <div className="stack">
      {render(draft, (p) => setDraft((d) => ({ ...d, ...p })))}
      <ErrorNote error={error} />
      <div className="row gap end">
        {saved && <span className="muted small">Saved</span>}
        <button className="btn primary" disabled={!dirty || busy || settingsProblem(draft) !== null} onClick={save}>
          Save
        </button>
      </div>
    </div>
  );
}

function AutoAssignNow({ settings, reload }: { settings: SettingsData; reload: () => void }) {
  const { busy, error, run } = useAction();
  const [started, setStarted] = useState(false);
  const [confirmRestore, setConfirmRestore] = useState(false);
  const last = settings.auto_assign_last;
  const previous = Object.keys(settings.auto_assign_previous ?? {}).length;

  // Show the outcome once an auto-assign or a restore finishes.
  const { data } = useActivity();
  const finished = data?.recent.find((t) => t.key === "auto-assign" || t.key === "restore-guides")?.id;
  const seen = useRef(finished);
  useEffect(() => {
    if (finished !== undefined && finished !== seen.current) {
      seen.current = finished;
      setStarted(false);
      reload();
    }
  }, [finished, reload]);

  if (confirmRestore) {
    return (
      <span className="row gap grow wrap">
        <span className="small">
          Turn auto-assign off and give {previous} channel{previous === 1 ? "" : "s"} back the guide they had in Dispatcharr before?
        </span>
        <button className="btn danger" disabled={busy} onClick={() => run(async () => (await api.post("/api/dispatcharr/restore-guides"), setConfirmRestore(false)))}>
          Put them back
        </button>
        <button className="btn" onClick={() => setConfirmRestore(false)}>Cancel</button>
      </span>
    );
  }
  return (
    <span className="row gap grow wrap">
      {settings.auto_assign_enabled && (
        <button className="btn" disabled={busy || started} onClick={() => run(async () => (await api.post("/api/dispatcharr/auto-assign"), setStarted(true)))}>
          Run auto-assign now
        </button>
      )}
      {previous > 0 && (
        <button className="btn" onClick={() => setConfirmRestore(true)} title="Undo auto-assign for every channel it relinked">
          Put back previous guides
        </button>
      )}
      <span className="muted small">
        {started ? "Running…" : last ? (last.error ? `Last run failed ${timeAgo(last.at)}: ${last.error}` : `Last run ${timeAgo(last.at)}: ${[
              last.assigned ? `${last.assigned} newly linked` : "",
              last.already_linked ? `${last.already_linked} already linked` : "",
              last.skipped_existing ? `${last.skipped_existing} kept their own guide` : "",
            ].filter(Boolean).join(", ") || "nothing to link"}`) : ""}
      </span>
      {error && <span className="error-text small">{error}</span>}
    </span>
  );
}

function LoginSettings({ settings, onSaved }: { settings: SettingsData; onSaved: () => void }) {
  const [enabled, setEnabled] = useState(settings.auth_enabled);
  const [username, setUsername] = useState(settings.auth_username || "admin");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();
  const [done, setDone] = useState(false);
  useUnsaved("login", enabled !== settings.auth_enabled || (enabled && (password !== "" || username !== (settings.auth_username || "admin"))));
  const save = () =>
    run(async () => {
      await api.post("/api/auth/configure", { enabled, username, password });
      setPassword("");
      setDone(true);
      onSaved();
    });
  return (
    <div className="stack">
      <Toggle checked={enabled} onChange={setEnabled} label="Require a login for the web UI" hint="The guide file stays public so Dispatcharr can read it." />
      {enabled && (
        <div className="grid-2">
          <Field label="Username">
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
          </Field>
          <Field label={settings.auth_enabled ? "New password" : "Password"} hint={settings.auth_enabled ? "Leave blank to keep the current one." : "At least 8 characters."}>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          </Field>
        </div>
      )}
      <ErrorNote error={error} />
      <div className="row gap end">
        {done && <span className="muted small">Saved</span>}
        <button className="btn primary" disabled={busy} onClick={save}>
          Save
        </button>
      </div>
    </div>
  );
}
