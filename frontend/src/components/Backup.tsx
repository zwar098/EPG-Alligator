import { ReactNode, useEffect, useRef, useState } from "react";
import { Settings, api } from "../api";
import { ErrorNote, Field, Modal, NumberInput, Toggle, fmtDateTime, fmtShortDate, useAction, useApi } from "./ui";

export type ImportMode = "replace" | "merge";

export type ImportSummary = {
  mode: ImportMode;
  warnings: string[];
  settings: { changed: number; formats: boolean; secrets: number; login: boolean };
  sources: { added: string[]; updated: string[]; removed: string[] };
  channels: { matched: number; selected: number; mappings: number; unmatched: string[]; cleared: number; in_app: number };
  tmdb: { fixes: number; changed: number; cleared: number };
};

export type ImportPreview = ImportSummary & {
  dispatcharr: { reachable: boolean; url: string; auth_mode: "api_key" | "password"; username: string };
  secrets_included: boolean;
  exported_at: string | null;
  from_version: string | null;
};

type BackupFile = {
  name: string;
  kind: "auto" | "before-import" | "before-update";
  size: number;
  created: number;
  secrets?: boolean; // saved with passwords and keys
  version?: string | null; // before-update: the version it's for, null if unknown
  updated_to?: string;
};
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
// A file picked in the browser, or a backup in the app's folder, which the app reads itself.
type Loaded = { label: string } & ({ data: Record<string, unknown> } | { file: string });
const contents = (l: Loaded) => ("file" in l ? { file: l.file } : { data: l.data });

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const names = (list: string[]) => (list.length > 4 ? `${list.slice(0, 4).join(", ")} and ${list.length - 4} more` : list.join(", "));

/** Settings › Backup: export, import a file, and the automatic backups. `s` is `saved` with the page's
 * unsaved changes; `onImported`: the setup changed. */
export function BackupSection({ s, set, saved, onImported }: { s: Settings; set: (p: Partial<Settings>) => void; saved: Settings; onImported: () => void }) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const files = useApi<BackupFile[]>("/api/backup/files");
  const importPart = useRef<HTMLDivElement>(null);
  const wasOn = useRef(saved.auto_backup);
  useEffect(() => {
    if (saved.auto_backup && !wasOn.current) files.reload(); // turning them on can save one
    wasOn.current = saved.auto_backup;
  }, [saved.auto_backup]);
  const restore = (l: Loaded) => {
    setLoaded(l);
    importPart.current?.scrollIntoView({ behavior: "smooth" });
  };
  return (
    <div className="stack-lg">
      <BackupExport login={saved.auth_enabled} />
      <div className="stack scroll-to" ref={importPart}>
        <h4>Import</h4>
        <BackupImport loaded={loaded} onLoaded={setLoaded} onImported={() => (files.reload(), onImported())} />
      </div>
      <BackupFiles files={files} onRestore={restore} on={saved.auto_backup}>
        <Toggle
          checked={s.auto_backup}
          onChange={(v) => set({ auto_backup: v })}
          label="Back up the setup automatically"
          hint="Saved to the backups folder in /config. Turned off, the ones already saved stay."
        />
        {s.auto_backup && (
          <div className="grid-3">
            <Field label="How often">
              <select value={s.backup_day} onChange={(e) => set({ backup_day: e.target.value })}>
                <option value="daily">Every day</option>
                {DAYS.map((d) => (
                  <option key={d} value={d.slice(0, 3).toLowerCase()}>
                    Every {d}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="At" hint={`In the time zone set under Guide (${s.timezone || "UTC"}). One missed while the computer is off is made once it's back.`}>
              <input type="time" value={s.backup_time} onChange={(e) => set({ backup_time: e.target.value })} />
            </Field>
            <Field label="How many to keep" hint="1 to 30. Older ones are deleted when the next one is made.">
              <NumberInput min={1} max={30} value={s.backup_keep} onChange={(v) => set({ backup_keep: v })} />
            </Field>
          </div>
        )}
        <Toggle
          checked={s.backup_secrets}
          onChange={(v) => set({ backup_secrets: v })}
          label="Include passwords and keys in new backups"
          hint="The same ones as in an export. Without them, restoring a backup keeps whatever is already set. Backups already saved don't change."
        />
        {s.backup_secrets && !saved.auth_enabled && (
          <div className="note">
            No login is on, so a backup you download here leaves them out. Restore still uses them. To download them too, turn on a login in{" "}
            <a href="#login">Settings › Login</a>.
          </div>
        )}
      </BackupFiles>
      <UpdateCopies files={files} s={s} set={set} saved={saved} />
    </div>
  );
}

function BackupExport({ login }: { login: boolean }) {
  const [wanted, setSecrets] = useState(false);
  const secrets = wanted && login;
  return (
    <div className="stack">
      <h4>Export</h4>
      <p className="muted small">
        One file with everything you've set up: settings, rules, formats, sources, channels with their mappings and logos, and TMDB fixes. Downloaded guide data and caches
        aren't included; they're rebuilt.
      </p>
      <Toggle
        checked={secrets}
        onChange={setSecrets}
        disabled={!login}
        label="Include passwords and keys"
        hint="The Dispatcharr API key or password, the TMDB key, notification URLs, the login and passwords in sources' addresses. Without them, an import keeps whatever is already set."
      />
      {!login && (
        <p className="muted small">
          To include them, turn on a login in <a href="#login">Settings › Login</a> first. Without one, anyone who can open the app could download them.
        </p>
      )}
      {secrets && <div className="note">This file will hold your passwords and keys. Keep it somewhere private.</div>}
      <div className="row end">
        <a className="btn primary" href={`/api/backup/export${secrets ? "?secrets=true" : ""}`} download>
          Export setup
        </a>
      </div>
    </div>
  );
}

function BackupFiles({ files, onRestore, on, children }: {
  files: ReturnType<typeof useApi<BackupFile[]>>;
  onRestore: (l: Loaded) => void;
  on: boolean;
  children: ReactNode;
}) {
  const restore = (f: BackupFile) => onRestore({ label: `${f.kind === "auto" ? "Automatic backup" : "Before an import"}, ${fmtDateTime(f.created)}`, file: f.name });
  const list = (files.data ?? []).filter((f) => f.kind !== "before-update");
  return (
    <div className="stack">
      <h4>Automatic backups</h4>
      {children}
      <p className="muted small">
        A backup is also saved before every import (the last 5), whether or not automatic backups are on.
      </p>
      <ErrorNote error={files.error} />
      {list.length === 0 ? (
        <p className="muted small">{on ? "None yet. The first is saved a few minutes after setup is finished." : "None yet. Automatic backups are off."}</p>
      ) : (
        <div className="table-wrap backup-list">
          <table className="table compact">
            <tbody>
              {list.map((f) => (
                <tr key={f.name}>
                  <td>{f.kind === "auto" ? "Automatic" : "Before an import"}</td>
                  <td className="muted">
                    {fmtDateTime(f.created)}
                    {f.secrets && <div className="small">With passwords and keys</div>}
                  </td>
                  <td className="muted small">{Math.max(1, Math.round(f.size / 1024))} KB</td>
                  <td>
                    <div className="row gap end wrap">
                      <a className="btn small" href={`/api/backup/files/${encodeURIComponent(f.name)}`} download>
                        Download
                      </a>
                      <button className="btn small" onClick={() => restore(f)}>
                        Restore…
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

const COPY_DAYS = [7, 14, 30, 90];

/** The database copies from before updates: they hold passwords and keys, so they can be deleted, and are after a while. */
function UpdateCopies({ files, s, set, saved }: {
  files: ReturnType<typeof useApi<BackupFile[]>>;
  s: Settings;
  set: (p: Partial<Settings>) => void;
  saved: Settings;
}) {
  const { busy, error, run } = useAction();
  const [deleting, setDeleting] = useState<BackupFile | null>(null);
  const list = (files.data ?? []).filter((f) => f.kind === "before-update");
  const goneAt = (f: BackupFile) => f.created + saved.update_copy_days * 86400;
  const close = () => setDeleting(null);
  return (
    <div className="stack">
      <h4>Copies from before updates</h4>
      <p className="muted small">
        Saved to the same folder the first time a new version starts (the last 3), for going back to the version before. The{" "}
        <a href="https://github.com/zwar098/EPG-Alligator#going-back-to-an-older-version" target="_blank" rel="noreferrer">README</a> has the steps. They hold your
        passwords and keys, so delete them once you know the update works. To undo a change to your setup, restore an automatic backup instead.
      </p>
      <div className="grid-3">
        <Field label="Delete them automatically" hint="Only once the new version has made a guide.">
          <select value={s.update_copy_days} onChange={(e) => set({ update_copy_days: Number(e.target.value) })}>
            {COPY_DAYS.map((d) => (
              <option key={d} value={d}>
                After {d} days
              </option>
            ))}
            <option value={0}>Never</option>
          </select>
        </Field>
      </div>
      {list.length === 0 ? (
        <p className="muted small">None right now. One is saved at the next update.</p>
      ) : (
        <div className="table-wrap">
          <table className="table compact">
            <tbody>
              {list.map((f) => (
                <tr key={f.name}>
                  <td>
                    {f.version ?? "Earlier version"} → {f.updated_to}
                  </td>
                  <td className="muted">
                    {fmtDateTime(f.created)}
                    {saved.update_copy_days > 0 && goneAt(f) * 1000 > Date.now() && <div className="small">Kept until {fmtShortDate(goneAt(f))}</div>}
                  </td>
                  <td className="muted small">{(f.size / 1024 / 1024).toFixed(1)} MB</td>
                  <td>
                    <div className="row end">
                      <button className="btn small" onClick={() => setDeleting(f)}>
                        Delete…
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {deleting && (
        <Modal title="Delete this copy?" onClose={close}>
          <p>
            It's for going back to {deleting.version ?? "the version before"} from {deleting.updated_to}, with your setup as it was then. Once it's deleted, you can't get it back.
          </p>
          <ErrorNote error={error} />
          <div className="row end gap">
            <button className="btn" onClick={close}>
              Cancel
            </button>
            <button
              className="btn danger"
              disabled={busy}
              onClick={() => run(async () => (await api.del(`/api/backup/files/${encodeURIComponent(deleting.name)}`), files.reload(), close()))}
            >
              Delete
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

/** Pick a setup file, see what importing it would do, then import it. With `fixedMode` (the
 * first-run restore) there's no choice of mode. `extra` shows under the preview, e.g. a Dispatcharr
 * form when the file can't be matched without one; `refresh` changes to preview again. */
export function BackupImport({
  loaded: given,
  onLoaded,
  fixedMode,
  finishSetup,
  onImported,
  extra,
  refresh,
}: {
  loaded?: Loaded | null;
  onLoaded?: (l: Loaded | null) => void;
  fixedMode?: ImportMode;
  finishSetup?: boolean;
  onImported?: (r: ImportSummary) => void;
  extra?: (p: ImportPreview) => ReactNode;
  refresh?: number;
}) {
  const [own, setOwn] = useState<Loaded | null>(null);
  const loaded = given !== undefined ? given : own;
  const setLoaded = onLoaded ?? setOwn;
  const [mode, setMode] = useState<ImportMode>(fixedMode ?? "replace");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [done, setDone] = useState<(ImportSummary & { safety_copy: string }) | null>(null);
  const check = useAction();
  const importing = useAction();
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setPreview(null);
    if (!loaded) {
      if (input.current) input.current.value = ""; // the same file can be picked again
      return;
    }
    setDone(null);
    check.run(async () => setPreview(await api.post<ImportPreview>("/api/backup/preview", { ...contents(loaded), mode, finish_setup: !!finishSetup })));
  }, [loaded, mode, refresh]); // eslint-disable-line react-hooks/exhaustive-deps

  const pick = (file: File | undefined) => {
    if (!file) return;
    file.text().then(
      (text) => {
        try {
          setLoaded({ label: file.name, data: JSON.parse(text) });
        } catch {
          check.setError("That file isn't a setup export (it isn't JSON).");
        }
      },
      () => check.setError("Couldn't read that file."),
    );
  };

  const submit = () =>
    importing.run(async () => {
      const r = await api.post<ImportSummary & { safety_copy: string }>("/api/backup/import", { ...contents(loaded!), mode, finish_setup: !!finishSetup });
      setDone(r);
      setLoaded(null);
      onImported?.(r);
    });

  return (
    <div className="stack">
      <div className="row gap wrap">
        <input ref={input} type="file" accept=".json,application/json" onChange={(e) => pick(e.target.files?.[0])} />
        {loaded && <span className="muted small">{loaded.label}</span>}
      </div>
      {!fixedMode && loaded && (
        <div className="seg">
          <button type="button" className={`seg-btn${mode === "replace" ? " active" : ""}`} onClick={() => setMode("replace")} title="The file becomes the setup">
            Replace
          </button>
          <button type="button" className={`seg-btn${mode === "merge" ? " active" : ""}`} onClick={() => setMode("merge")} title="Only what the file holds is applied">
            Merge
          </button>
        </div>
      )}
      {!fixedMode && loaded && (
        <p className="muted small">
          {mode === "replace"
            ? "Replace: the file becomes the setup. Sources it doesn't have are removed, channels it doesn't list are taken out of the guide, and settings it lacks go back to their defaults."
            : "Merge: everything in the file is applied; sources, channels and settings it doesn't mention stay as they are."}
        </p>
      )}
      <ErrorNote error={check.error} />
      {check.busy && <p className="muted small">Checking the file…</p>}
      {preview && loaded && (
        <>
          <PreviewSummary p={preview} />
          {extra?.(preview)}
          <ErrorNote error={importing.error} />
          <div className="row gap end">
            <button className="btn" onClick={() => setLoaded(null)}>
              Cancel
            </button>
            <button className="btn primary" disabled={importing.busy} onClick={submit}>
              {importing.busy ? "Importing…" : mode === "replace" ? "Replace the setup" : "Merge into the setup"}
            </button>
          </div>
        </>
      )}
      {done && (
        <div className="note note-ok">
          Imported. {plural(done.channels.matched, "channel")} and {plural(done.sources.added.length + done.sources.updated.length, "source")} set; the sources are refreshing
          and the guide will rebuild. The setup from before is saved as {done.safety_copy}.
          {done.channels.unmatched.length > 0 && <> Not found in Dispatcharr: {names(done.channels.unmatched)}.</>}
        </div>
      )}
    </div>
  );
}

function PreviewSummary({ p }: { p: ImportPreview }) {
  const s = p.sources;
  const c = p.channels;
  const lines: ReactNode[] = [];
  const setting = [
    p.settings.changed ? plural(p.settings.changed, "setting") + " change" : "no setting changes",
    p.settings.formats && "the formats change",
    p.settings.secrets > 0 && plural(p.settings.secrets, "password or key") + " set",
    p.settings.login && "the login is replaced",
  ].filter(Boolean);
  lines.push(<>Settings: {setting.join(", ")}.</>);
  const src = [
    s.added.length > 0 && `${s.added.length} added (${names(s.added)})`,
    s.updated.length > 0 && `${s.updated.length} updated`,
    s.removed.length > 0 && `${s.removed.length} removed (${names(s.removed)})`,
  ].filter(Boolean);
  lines.push(<>Sources: {src.length ? src.join(", ") : "no changes"}.</>);
  lines.push(
    <>
      Channels: {plural(c.matched, "channel")} matched ({c.selected} with a guide), {plural(c.mappings, "mapping")}
      {c.cleared > 0 && <>; {plural(c.cleared, "other channel")} taken out of the guide</>}.
    </>,
  );
  if (p.tmdb.fixes || p.tmdb.cleared) lines.push(<>TMDB: {plural(p.tmdb.fixes, "fix")}{p.tmdb.cleared > 0 && <>, {p.tmdb.cleared} cleared</>}.</>);
  return (
    <div className="panel stack-sm">
      <span className="muted small">
        {p.exported_at ? `Exported ${fmtDateTime(Date.parse(p.exported_at) / 1000)}` : "Setup file"}
        {p.from_version && ` from version ${p.from_version}`}
        {p.secrets_included ? " · with passwords and keys" : " · without passwords and keys (the ones set here are kept)"}
      </span>
      <ul className="plain-list">
        {lines.map((l, i) => (
          <li key={i}>{l}</li>
        ))}
      </ul>
      {c.unmatched.length > 0 && (
        <div className="note">
          {plural(c.unmatched.length, "channel")} in the file {c.unmatched.length === 1 ? "isn't" : "aren't"} in this app's channel list yet: {names(c.unmatched)}.{" "}
          {p.dispatcharr.reachable
            ? "The import asks Dispatcharr for its channels first, so they're matched if Dispatcharr has them."
            : "Dispatcharr isn't connected, so they can't be matched."}
        </div>
      )}
      {p.warnings.map((w) => (
        <div key={w} className="note">
          {w}
        </div>
      ))}
    </div>
  );
}
