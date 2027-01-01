import { FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { api, Settings as SettingsData } from "../api";
import { useActivity } from "../components/Activity";
import { BackupSection } from "../components/Backup";
import { ConnectionSettings } from "../components/DispatcharrForm";
import NotificationSettings from "../components/NotificationSettings";
import TmdbSettings from "../components/TmdbSettings";
import { AssignSettings, GuideSettings, LogoSettings, MergeSettings, settingsProblems } from "../components/SettingsSections";
import { DirtyDot, ErrorNote, Field, PageHeader, SaveBar, Toggle, plural, timeAgo, useAction, useApi, useLeaveWarning } from "../components/ui";

const SECTIONS: [string, string][] = [
  ["dispatcharr", "Dispatcharr"], ["guide", "Guide"], ["merging", "Merging"], ["logos", "Logos"], ["tmdb", "TMDB"],
  ["notifications", "Notifications"], ["login", "Login"], ["backup", "Backup"],
];

// The section each setting is in, for saying where the unsaved changes are.
const sectionOf = (key: string) =>
  /^(dispatcharr_|auto_assign_|public_base_url)/.test(key) ? "dispatcharr"
  : /^(guide_|timezone|build_cron|skip_build)/.test(key) ? "guide"
  : /^logo_/.test(key) ? "logos"
  : /^tmdb_/.test(key) ? "tmdb"
  : /^(alert_|notify_)/.test(key) ? "notifications"
  : /^(auto_backup|backup_|update_copy_)/.test(key) ? "backup"
  : "merging";
const REBUILDS = /^(logo_|public_base_url)/; // as the server (system.put_settings)

// A setting as it's compared: a key typed and cleared again is as it was, and spaces around text don't count.
const tidy = (v: unknown) => (typeof v === "string" ? v.trim() : v ?? "");
const same = (a: unknown, b: unknown) => JSON.stringify(tidy(a)) === JSON.stringify(tidy(b));

export default function Settings() {
  const settings = useApi<SettingsData>("/api/settings");
  // "/settings#merging", from a listing's history or the links at the top: go to that section once
  // it's there. The key changes with every click, so the same link works twice.
  const { hash, key } = useLocation();
  const loaded = !!settings.data;
  useEffect(() => {
    if (loaded && hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [loaded, hash, key]);
  // Edits in every section wait here until Save. Login has its own button: a new password shouldn't
  // go along with something else.
  const [edits, setEdits] = useState<Partial<SettingsData>>({});
  const [loginEdited, setLoginEdited] = useState(false);
  const [imports, setImports] = useState(0); // an import can replace the login: its form starts over
  const save = useAction();
  const [done, setDone] = useState<string | null>(null);
  const saved = settings.data;
  const changed = Object.fromEntries(Object.entries(edits).filter(([k, v]) => !same(saved?.[k], v)).map(([k, v]) => [k, tidy(v)]));
  const keys = Object.keys(changed);
  const dirty = keys.length > 0;
  useLeaveWarning(dirty || loginEdited, "settings");
  if (!saved) return <div className="muted">{settings.error ?? "Loading…"}</div>;

  const s = { ...saved, ...edits } as SettingsData;
  const set = (p: Partial<SettingsData>) => setEdits((e) => ({ ...e, ...p }));
  const problems = settingsProblems(s);
  const edited = SECTIONS.filter(([id]) => keys.some((k) => sectionOf(k) === id));
  const link = (id: string) => <Link to={`#${id}`}>{SECTIONS.find(([x]) => x === id)![1]}</Link>;
  const onSave = () =>
    save.run(async () => {
      const now = await api.put<SettingsData>("/api/settings", changed);
      settings.setData(now);
      setEdits((e) => Object.fromEntries(Object.entries(e).filter(([k, v]) => v !== edits[k]))); // anything typed meanwhile stays
      window.dispatchEvent(new Event("epgagg:status"));
      const guide = edited.some(([id]) => ["guide", "merging", "tmdb"].includes(id));
      setDone(keys.some((k) => REBUILDS.test(k)) ? "Saved. The guide is rebuilding." : guide ? "Saved. The guide uses it from its next rebuild." : "Saved.");
    });
  const onImported = async () => {
    await settings.reload();
    setImports((n) => n + 1);
    window.dispatchEvent(new Event("epgagg:status"));
  };
  return (
    <>
      <PageHeader title="Settings" subtitle="Connections, the guide, alerts, login and backups." />
      <nav className="settings-nav" aria-label="Sections">
        {SECTIONS.map(([id, title]) => (
          <Link key={id} className="btn" to={`#${id}`}>
            {title}
            {problems.some((p) => p.section === id) ? (
              <span className="dirty-dot problem" title="Has a problem to fix before saving" aria-label="Has a problem" />
            ) : (
              (id === "login" ? loginEdited : edited.some(([x]) => x === id)) && <DirtyDot />
            )}
          </Link>
        ))}
      </nav>
      <div className="stack-lg settings">
        <Section id="dispatcharr">
          <div className="stack">
            <Part title="Connection" about="How this app reaches Dispatcharr.">
              <ConnectionSettings s={s} set={set} />
            </Part>
            <Part title="Channels and guide" about="What this app reads from Dispatcharr, and how the finished guide gets there.">
              <AssignSettings s={s} set={set} advanced />
              <AutoAssignNow settings={saved} reload={settings.reload} />
            </Part>
          </div>
        </Section>
        <Section id="guide"><GuideSettings s={s} set={set} /></Section>
        <Section id="merging"><MergeSettings s={s} set={set} advanced /></Section>
        <Section id="logos"><LogoSettings s={s} set={set} /></Section>
        <Section id="tmdb"><TmdbSettings s={s} set={set} /></Section>
        <Section id="notifications"><NotificationSettings s={s} set={set} settings={saved} onSaved={settings.setData} /></Section>
        <Section id="login"><LoginSettings key={imports} settings={saved} onSaved={settings.reload} onEdited={setLoginEdited} /></Section>
        <Section id="backup"><BackupSection s={s} set={set} saved={saved} onImported={onImported} /></Section>
        <SaveBar
          dirty={dirty}
          where={edited.map(([id]) => link(id))}
          problem={problems.length > 0 && problems.map((p) => <div key={p.text}>{link(p.section)}: {p.text}</div>)}
          save={save}
          done={done}
          onDone={() => setDone(null)}
          onSave={onSave}
          onDiscard={() => setEdits({})}
        />
      </div>
    </>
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
        {started ? "Running…" : last ? (last.restored !== undefined ? `Previous guides put back ${timeAgo(last.at)}: ${plural(last.restored, "channel")}` : last.error ? `Last run failed ${timeAgo(last.at)}: ${last.error}` : `Last run ${timeAgo(last.at)}: ${[
              last.assigned ? `${last.assigned} newly linked` : "",
              last.already_linked ? `${last.already_linked} already linked` : "",
              last.skipped_existing ? `${last.skipped_existing} kept their own guide` : "",
              last.not_in_dispatcharr_guide ? `${last.not_in_dispatcharr_guide} not in Dispatcharr's copy yet` : "",
            ].filter(Boolean).join(", ") || "nothing to link"}`) : ""}
      </span>
      {error && <span className="error-text small">{error}</span>}
    </span>
  );
}

function LoginSettings({ settings, onSaved, onEdited }: { settings: SettingsData; onSaved: () => Promise<void>; onEdited: (edited: boolean) => void }) {
  const [enabled, setEnabled] = useState(settings.auth_enabled);
  const [username, setUsername] = useState(settings.auth_username || "admin");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const { busy, error, setError, run } = useAction();
  const [done, setDone] = useState(false);
  const dirty = enabled !== settings.auth_enabled || (enabled && (password !== "" || username !== (settings.auth_username || "admin")));
  useEffect(() => {
    onEdited(dirty);
    if (dirty) setDone(false); // a new change: "Saved" no longer holds
  }, [dirty]);
  const save = (e: FormEvent) => {
    e.preventDefault();
    if (enabled && password !== confirm) return setError("The passwords do not match");
    run(async () => {
      await api.post("/api/auth/configure", { enabled, username, password });
      await onSaved();
      setPassword("");
      setConfirm("");
      setDone(true);
      window.dispatchEvent(new Event("epgagg:status")); // Log out comes or goes in the sidebar
    });
  };
  return (
    <form className="stack" onSubmit={save}>
      <Toggle checked={enabled} onChange={setEnabled} label="Require a login for the web UI" hint="The guide file stays public so Dispatcharr can read it." />
      {enabled && (
        <div className="grid-2">
          <Field label="Username">
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" spellCheck={false} />
          </Field>
          <Field label={settings.auth_enabled ? "New password" : "Password"} hint={settings.auth_enabled ? "Leave blank to keep the current one." : "At least 8 characters."}>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          </Field>
          {password !== "" && (
            <div className="second-column">
              <Field label="Confirm password">
                <input type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" />
              </Field>
            </div>
          )}
        </div>
      )}
      <ErrorNote error={error} />
      <div className="row gap end">
        {done && <span className="muted small">Saved</span>}
        <button className="btn primary" disabled={!dirty || busy}>
          Save login
        </button>
      </div>
    </form>
  );
}
