import { FormEvent, ReactNode, useEffect, useState } from "react";
import { api, Settings, Source } from "../api";
import { BackupImport } from "../components/Backup";
import ChannelManager from "../components/ChannelManager";
import DispatcharrForm from "../components/DispatcharrForm";
import DispatcharrImport from "../components/DispatcharrImport";
import SourceForm from "../components/SourceForm";
import { SortHandle, moved, useSortable } from "../components/Sortable";
import { AddressCheck, AddressProblem, AssignSettings, GuideSettings, MergeSettings, checkAddress, cronProblem, settingsProblems } from "../components/SettingsSections";
import { ErrorNote, Field, Modal, SourceStatus, Toggle, useAction, useApi } from "../components/ui";
import Logo from "../components/Logo";

const STEPS = ["Welcome", "Dispatcharr", "Guide", "Sources", "Channels", "Merging", "Finish"];
const PROGRESS_KEY = "epgagg.setup";

// Remember how far the wizard got, so a reload doesn't send you back to the start.
function savedProgress(): { step: number; reached: number } {
  try {
    const p = JSON.parse(localStorage.getItem(PROGRESS_KEY) ?? "{}");
    const clamp = (n: unknown) => Math.min(Math.max(Number(n) || 0, 0), STEPS.length - 1);
    return { step: clamp(p.step), reached: Math.max(clamp(p.reached), clamp(p.step)) };
  } catch {
    return { step: 0, reached: 0 };
  }
}

export default function Setup({ onDone }: { onDone: () => void }) {
  const [{ step, reached }, setProgress] = useState(savedProgress);
  const [restoring, setRestoring] = useState(false);
  const settings = useApi<Settings>("/api/settings");
  const [unsaved, setUnsaved] = useState(false); // channels whose sources were changed and not saved
  const go = (to: number) => {
    if (unsaved && !window.confirm("You have unsaved channel changes. Leave this step without saving them?")) return;
    setUnsaved(false);
    setProgress((p) => ({ step: to, reached: Math.max(p.reached, to) }));
  };
  const next = () => go(Math.min(step + 1, STEPS.length - 1));
  const back = () => go(Math.max(step - 1, 0));
  const finish = () => {
    localStorage.removeItem(PROGRESS_KEY);
    onDone();
  };
  useEffect(() => localStorage.setItem(PROGRESS_KEY, JSON.stringify({ step, reached })), [step, reached]);

  if (!settings.data) return <div className="center muted">{settings.error ?? "Loading…"}</div>;

  return (
    <div className="setup">
      <div className="setup-head">
        <div className="brand">
          <Logo /> EPG Alligator
        </div>
        <ol className="steps">
          {STEPS.map((name, i) => (
            <li
              key={name}
              className={`${i === step ? "current" : i <= reached ? "done" : ""} ${i <= reached && i !== step ? "clickable" : ""}`}
              onClick={i <= reached && i !== step ? () => go(i) : undefined}
            >
              {i <= reached && i !== step ? <button type="button" className="row-name">{name}</button> : name}
            </li>
          ))}
        </ol>
      </div>
      <div className="setup-card">
        {restoring && <RestoreStep settings={settings.data} onSaved={settings.setData} onBack={() => setRestoring(false)} onDone={finish} />}
        {!restoring && step === 0 && <WelcomeStep settings={settings.data} onNext={next} onRestore={() => setRestoring(true)} />}
        {!restoring && step === 1 && (
          <StepFrame title="Connect to Dispatcharr" text="The app lists your Dispatcharr channels so you can choose which ones get a guide." onBack={back}>
            <DispatcharrForm settings={settings.data} saveLabel="Save and continue" onSaved={(s) => (settings.setData(s), next())} />
            <button className="link-btn" onClick={next}>Skip for now</button>
          </StepFrame>
        )}
        {!restoring && step === 2 && <SettingsStep title="Guide window" text="How much guide data to build, and when. You can change this later." settings={settings.data} onSaved={settings.setData} onBack={back} onNext={next} render={(s, set) => <GuideSettings s={s} set={set} />} />}
        {!restoring && step === 3 && <SourcesStep onBack={back} onNext={next} />}
        {!restoring && step === 4 && (
          <StepFrame title="Choose channels" text="Turn on the Dispatcharr channels that should get a guide. Matching source channels are found automatically; click a channel to check or change them." onBack={back} onNext={next} wide>
            <ChannelManager compact autoSync onDirty={setUnsaved} />
          </StepFrame>
        )}
        {!restoring && step === 5 && (
          <MergingStep settings={settings.data} onSaved={settings.setData} onBack={back} onNext={next} />
        )}
        {!restoring && step === 6 && <FinishStep onBack={back} onDone={finish} />}
      </div>
    </div>
  );
}

function StepFrame({ title, text, children, onBack, onNext, wide }: { title: string; text: string; children: ReactNode; onBack?: () => void; onNext?: () => void; wide?: boolean }) {
  return (
    <div className={`stack-lg ${wide ? "wide" : ""}`}>
      <div>
        <h2>{title}</h2>
        <p className="muted">{text}</p>
      </div>
      {children}
      {(onBack || onNext) && (
        <div className="row gap between">
          {onBack ? <button className="btn" onClick={onBack}>Back</button> : <span />}
          {onNext && <button className="btn primary" onClick={onNext}>Continue</button>}
        </div>
      )}
    </div>
  );
}

function WelcomeStep({ settings, onNext, onRestore }: { settings: Settings; onNext: () => void; onRestore: () => void }) {
  const [enabled, setEnabled] = useState(settings.auth_enabled);
  const [username, setUsername] = useState(settings.auth_username || "admin");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const { busy, error, setError, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (enabled && password !== confirm) return setError("The passwords do not match");
    run(async () => {
      await api.post("/api/auth/configure", { enabled, username, password });
      onNext();
    });
  };

  return (
    <StepFrame title="Welcome" text="This sets up the app in a few steps: Dispatcharr, guide window, EPG sources, channels and merging. Everything can be changed later.">
      <form className="stack" onSubmit={submit}>
      <Toggle checked={enabled} onChange={setEnabled} label="Require a login for the web UI" hint="The guide file itself stays reachable without a login so Dispatcharr can read it." />
      {enabled && (
        <div className="grid-3">
          <Field label="Username">
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" spellCheck={false} />
          </Field>
          <Field label="Password" hint="At least 8 characters.">
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          </Field>
          <Field label="Confirm password">
            <input type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" />
          </Field>
        </div>
      )}
      <ErrorNote error={error} />
      <div className="row end">
        <button className="btn primary" disabled={busy}>
          Continue
        </button>
      </div>
      </form>
      <div className="panel row gap between">
        <span>
          <strong>Moving from another install?</strong> <span className="muted small">Restore a setup file exported from Settings › Backup instead of going through these steps.</span>
        </span>
        <button className="btn" onClick={onRestore}>
          Restore a backup
        </button>
      </div>
    </StepFrame>
  );
}

function RestoreStep({ settings, onSaved, onBack, onDone }: { settings: Settings; onSaved: (s: Settings) => void; onBack: () => void; onDone: () => void }) {
  const [refresh, setRefresh] = useState(0);
  return (
    <StepFrame
      title="Restore a backup"
      text="Pick a setup file exported from Settings › Backup. You'll see what it holds before anything changes. Importing finishes setup: the sources download and the first guide is built."
      onBack={onBack}
    >
      <BackupImport
        fixedMode="replace"
        finishSetup
        refresh={refresh}
        onImported={onDone}
        extra={(p) =>
          !p.dispatcharr.reachable && p.channels.unmatched.length > 0 ? (
            <div className="panel stack">
              <p className="small">
                The file doesn't carry the Dispatcharr {p.dispatcharr.auth_mode === "password" ? "password" : "API key"}, so its channels can't be found. Enter it to
                connect first, or import without them and choose channels later.
              </p>
              <DispatcharrForm
                key={p.dispatcharr.url}
                settings={{
                  ...settings,
                  // The file's address and account: only the key or password is left to enter.
                  dispatcharr_url: settings.dispatcharr_url || p.dispatcharr.url,
                  dispatcharr_auth_mode: settings.dispatcharr_url ? settings.dispatcharr_auth_mode : p.dispatcharr.auth_mode,
                  dispatcharr_username: settings.dispatcharr_username || p.dispatcharr.username,
                }}
                saveLabel="Save connection"
                onSaved={(s) => (onSaved(s), setRefresh((n) => n + 1))}
              />
            </div>
          ) : null
        }
      />
    </StepFrame>
  );
}

/** Merging, and this app's address: filled in with one that leads here, and tried before it's saved. */
function MergingStep({ settings, onSaved, onBack, onNext }: { settings: Settings; onSaved: (s: Settings) => void; onBack: () => void; onNext: () => void }) {
  const [address, setAddress] = useState(settings.public_base_url);
  useEffect(() => {
    if (address) return;
    const here = window.location.origin;
    checkAddress().then((r) => setAddress(r.suggestion ?? here), () => setAddress(here));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!address) return <p className="muted">Finding this app's address…</p>;
  return (
    <SettingsStep
      title="Merging and Dispatcharr"
      text="How sources are combined, and whether the finished guide is linked to your channels in Dispatcharr."
      settings={settings}
      onSaved={onSaved}
      onBack={onBack}
      onNext={onNext}
      prefill={{ public_base_url: address }}
      checkFirst={async (s) => (s.auto_assign_enabled ? checkAddress(s.public_base_url || window.location.origin) : null)}
      render={(s, set) => (
        <div className="stack-lg">
          <MergeSettings s={s} set={set} />
          <AssignSettings s={s} set={set} />
        </div>
      )}
    />
  );
}

function SettingsStep({ title, text, settings, onSaved, onBack, onNext, render, prefill, checkFirst }: {
  title: string;
  text: string;
  settings: Settings;
  onSaved: (s: Settings) => void;
  onBack: () => void;
  onNext: () => void;
  render: (s: Settings, set: (p: Partial<Settings>) => void) => ReactNode;
  prefill?: Partial<Settings>;
  checkFirst?: (s: Settings) => Promise<AddressCheck | null>;
}) {
  const [draft, setDraft] = useState<Settings>({ ...settings, ...prefill });
  const { busy, error, run } = useAction();
  const [bad, setBad] = useState<AddressCheck | null>(null); // the address didn't work; it can still be saved
  const set = (p: Partial<Settings>) => (setBad(null), setDraft((d) => ({ ...d, ...p })));
  const save = (check: boolean) =>
    run(async () => {
      setBad(null);
      const found = check && checkFirst ? await checkFirst(draft) : null;
      if (found?.problem) return setBad(found);
      const changed = Object.fromEntries(Object.entries(draft).filter(([k, v]) => !k.startsWith("has_") && k !== "auto_assign_last" && settings[k] !== v));
      const s = await api.put<Settings>("/api/settings", changed);
      onSaved(s);
      onNext();
    });
  const problems = settingsProblems(draft).map((p) => p.text);
  const schedule = cronProblem(draft.build_cron); // said beside the schedule already
  return (
    <StepFrame title={title} text={text}>
      {render(draft, set)}
      {problems.filter((p) => p !== schedule).map((p) => <span key={p} className="error-text small">{p}</span>)}
      <ErrorNote error={error} />
      {bad && <AddressProblem check={bad} onUse={(url) => set({ public_base_url: url })} />}
      <div className="row gap between">
        <button className="btn" onClick={onBack}>Back</button>
        <span className="row gap">
          {bad && <button className="btn" disabled={busy} onClick={() => save(false)}>Save anyway</button>}
          <button className="btn primary" disabled={busy || problems.length > 0} onClick={() => save(true)}>
            Save and continue
          </button>
        </span>
      </div>
    </StepFrame>
  );
}

function SourcesStep({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const sources = useApi<Source[]>("/api/sources", 3000);
  const [editing, setEditing] = useState<Source | null>(null);
  const [deleting, setDeleting] = useState<Source | null>(null);
  const [removed, setRemoved] = useState(0); // one deleted can be imported again: look again
  const action = useAction();
  const list = sources.data ?? [];
  const act = (fn: () => Promise<unknown>) => action.run(async () => (await fn(), sources.reload()));
  const sortable = useSortable(list.length, (from, to) => {
    const next = moved(list, from, to);
    sources.setData(next);
    act(() => api.post("/api/sources/reorder", { ids: next.map((s) => s.id) }));
  });
  return (
    <StepFrame title="Add EPG sources" text="Add every XMLTV source you have. With two or more, the guide keeps working when one goes down. Sources start downloading as soon as you add them." onBack={onBack} onNext={onNext}>
      {list.length > 0 && (
        <div className="stack-sm">
          {list.length > 1 && <p className="small">Best source first: the top one decides the schedule and the others fill in. Drag to reorder.</p>}
          <ul className="plain-list setup-sources">
            {sortable.arrange(list).map(({ item: s, index: i }) => (
              <li key={s.id} {...sortable.row(i, "row gap wrap")}>
                <SortHandle {...sortable.handle(i, s.name)} />
                <span className="grow" style={{ minWidth: 170 }}>
                  <strong>{s.name}</strong> <SourceStatus status={s.status} stale={s.stale} enabled={s.enabled} />
                  <div className="muted small ellipsis" title={s.location}>{s.channel_count ? `${s.channel_count} channels` : s.location}</div>
                  {s.status === "error" && s.last_error && <div className="error-text small">{s.last_error}</div>}
                </span>
                <span className="row gap-sm">
                  {s.status === "error" && (
                    <button className="btn small" disabled={action.busy} onClick={() => act(() => api.post(`/api/sources/${s.id}/refresh`))}>Try again</button>
                  )}
                  <button className="btn small" onClick={() => setEditing(s)}>Edit</button>
                  <button className="btn small danger" onClick={() => setDeleting(s)}>Delete</button>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <ErrorNote error={action.error || sources.error} />
      <div className="panel">
        <h3>Import from Dispatcharr</h3>
        <p className="muted small">The XMLTV sources Dispatcharr already has. Channels are mapped to them once you pick channels.</p>
        <DispatcharrImport key={removed} setup onDone={() => sources.reload()} />
      </div>
      <div className="panel">
        <h3>Or add one by URL or file</h3>
        <SourceForm onSaved={() => sources.reload()} />
      </div>
      {editing && (
        <Modal title={`Edit ${editing.name}`} onClose={() => setEditing(null)}>
          <SourceForm source={editing} onCancel={() => setEditing(null)} onSaved={() => (setEditing(null), sources.reload())} />
        </Modal>
      )}
      {deleting && (
        <Modal title={`Delete ${deleting.name}?`} onClose={() => setDeleting(null)}>
          <p>The source and what it downloaded are removed. You can add it again.</p>
          <div className="row gap end">
            <button className="btn" onClick={() => setDeleting(null)}>Cancel</button>
            <button className="btn danger" disabled={action.busy} onClick={() => act(() => api.del(`/api/sources/${deleting.id}`)).then(() => (setDeleting(null), setRemoved((n) => n + 1)))}>
              Delete source
            </button>
          </div>
        </Modal>
      )}
    </StepFrame>
  );
}

function FinishStep({ onBack, onDone }: { onBack: () => void; onDone: () => void }) {
  const { busy, error, run } = useAction();
  const finish = () =>
    run(async () => {
      await api.post("/api/setup/complete");
      onDone();
    });
  return (
    <StepFrame title="All set" text="Finishing starts a refresh of every source, then the first guide build. You can follow it on the dashboard.">
      <ErrorNote error={error} />
      <div className="row gap between">
        <button className="btn" onClick={onBack}>Back</button>
        <button className="btn primary" disabled={busy} onClick={finish}>
          Finish setup
        </button>
      </div>
    </StepFrame>
  );
}
