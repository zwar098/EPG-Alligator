import { Fragment, MouseEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api, Settings, Source } from "../api";
import DispatcharrImport from "../components/DispatcharrImport";
import Outage, { span } from "../components/Outage";
import SourceForm from "../components/SourceForm";
import { SortHandle, moved, useSortable } from "../components/Sortable";
import { DirtyDot, ErrorNote, Modal, PageHeader, SaveBar, SourceStatus, SplitButton, fmtDateTime, fmtShortDate, plural, timeAgo, useAction, useApi, useLeaveWarning, useMenu } from "../components/ui";

const MOST_AT_ONCE = 10; // as the server (scheduler.PARALLEL_DOWNLOADS_LIMIT)

const SCHEDULES = [1, 2, 3, 4, 6, 8, 12, 24, 48, 168]; // hours; any other is typed, with "Other…"

/** "12 hours", "Day": follows "Check every". */
function every(hours: number): string {
  if (hours < 1) return `${Math.round(hours * 60)} minutes`;
  if (hours === 1) return "Hour";
  if (hours === 24) return "Day";
  if (hours === 168) return "Week";
  return hours > 24 && hours % 24 === 0 ? `${hours / 24} days` : `${hours} hours`;
}

/** The choice of how often a source is checked. "Other…" turns it into a box to type the hours in. */
function Schedule({ label, saved, value, onChange }: { label: string; saved: number; value: number; onChange: (hours: number) => void }) {
  const [typed, setTyped] = useState<string | null>(null);
  if (typed === null) {
    return (
      <select aria-label={label} value={value} onChange={(e) => (e.target.value === "other" ? setTyped(String(value)) : onChange(Number(e.target.value)))}>
        {[...new Set([...SCHEDULES, saved, value])].sort((x, y) => x - y).map((h) => <option key={h} value={h}>{every(h)}</option>)}
        <option value="other">Other…</option>
      </select>
    );
  }
  const finish = () => {
    const n = Number(typed);
    if (typed.trim() && n > 0) onChange(Math.min(336, Math.max(0.25, n))); // as the server (sources.RowsBody)
    setTyped(null);
  };
  return (
    <span className="row schedule-typed">
      <input type="number" min={0.25} max={336} step="any" aria-label={`${label}, in hours`} value={typed} autoFocus onFocus={(e) => e.target.select()}
        onChange={(e) => setTyped(e.target.value)} onBlur={finish}
        onKeyDown={(e) => (e.key === "Enter" ? finish() : e.key === "Escape" && setTyped(null))} />
      hours
    </span>
  );
}

function nextCheck(s: Source): string {
  if (!s.enabled) return "off";
  if (s.status === "fetching") return "checking now";
  if (!s.next_check_at) return "";
  const left = s.next_check_at - Date.now() / 1000;
  return left < 30 ? "due now" : `${s.next_check_at === s.retry_at ? "retry" : "next"} in ${span(left)}`;
}

/** How many of the guide's channels use a source, linked to them, and how many it has. */
function UsedBy({ source: s }: { source: Source }) {
  const { first, backup } = s.used_by ?? { first: 0, backup: 0 };
  const to = `/channels?show=selected&source=${s.id}`;
  return (
    <div>
      {first + backup === 0 ? <span className="muted">Not used</span> : (
        <Link to={to} title="Show these channels. First choice: it's the first source in their list that's on. Backup: it fills in for one above it.">
          {first ? plural(first, "channel") : `Backup for ${backup.toLocaleString()}`}
        </Link>
      )}
      {first > 0 && backup > 0 && <span className="muted">, backup for {backup.toLocaleString()}</span>}
      <div className="muted small">of {s.channel_count.toLocaleString()} in the source</div>
    </div>
  );
}

const hasProblem = (s: Source) => (s.status === "error" && !!s.last_error) || (s.enabled && !!s.failing_since) || !!s.dispatcharr?.notice;

type Act = (fn: () => Promise<unknown>) => Promise<unknown>;

/** What's wrong with a source, or what changed about it in Dispatcharr, on a line of its own under its row. */
function Problem({ source: s, act, onChanged }: { source: Source; act: Act; onChanged: () => void }) {
  const post = (what: string) => act(() => api.post(`/api/sources/${s.id}/dispatcharr/${what}`));
  return (
    <div className="stack small">
      {s.status === "error" && s.last_error && <div className="error-text">{s.last_error}</div>}
      {s.enabled && <Outage source={s} onChanged={onChanged} retry={false} />}
      {s.dispatcharr?.notice === "url_changed" && (
        <div className="note note-info row gap wrap between">
          <span>Dispatcharr's URL for this source changed to <code className="break">{s.dispatcharr.new_url}</code></span>
          <span className="row gap">
            <button className="btn small primary" onClick={() => post("use-new-url")}>Use new URL</button>
            <button className="btn small" onClick={() => post("keep-current")}>Keep current</button>
          </span>
        </div>
      )}
      {s.dispatcharr?.notice === "gone" && (
        <div className="note row gap wrap between">
          <span>No longer in Dispatcharr. This source keeps working here.</span>
          <button className="btn small" onClick={() => post("unlink")}>Unlink</button>
        </div>
      )}
    </div>
  );
}

const LinkIcon = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true">
    <path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1" />
  </svg>
);

/** The link icon of a source that came from Dispatcharr. It opens a box that says what that means, with Unlink. */
function LinkedMark({ name, onUnlink }: { name?: string; onUnlink: () => void }) {
  const { at, setAt, wrap } = useMenu();
  const toggle = (e: MouseEvent<HTMLButtonElement>) => {
    if (at) return setAt(null);
    const r = e.currentTarget.getBoundingClientRect();
    const left = Math.max(8, Math.min(r.left, window.innerWidth - 308));
    setAt(r.bottom + 170 <= window.innerHeight ? { top: r.bottom + 4, left } : { bottom: window.innerHeight - r.top + 4, left });
  };
  return (
    <span ref={wrap}>
      <button type="button" className="linked-mark" onClick={toggle} title="Linked to Dispatcharr" aria-label="Linked to Dispatcharr" aria-haspopup="dialog" aria-expanded={!!at}>
        <LinkIcon />
      </button>
      {at && (
        <div className="menu linked-box no-drag" role="dialog" aria-label="Linked to Dispatcharr" style={at}>
          <strong>Linked to {name ? `“${name}” in ` : ""}Dispatcharr</strong>
          <span className="muted small">If its address changes there, you're told here. Once unlinked, it isn't linked again by itself.</span>
          <button type="button" className="btn small" onClick={() => (setAt(null), onUnlink())}>Unlink</button>
        </div>
      )}
    </span>
  );
}

export default function Sources() {
  const sources = useApi<Source[]>("/api/sources", 5000);
  const [editing, setEditing] = useState<Source | "new" | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<Source | null>(null);
  const [importing, setImporting] = useState(false);
  const fresh = useApi<{ sources: { id: number; name: string }[] }>("/api/sources/dispatcharr/new", 60000);
  const newOnes = fresh.data?.sources ?? [];
  const action = useAction();
  // Edits wait here until Save. Dragging only rearranges the list; saving stores it and rebuilds once.
  const [order, setOrder] = useState<number[] | null>(null);
  // How many sources "Refresh all sources" downloads together, as typed (null: as saved).
  const settings = useApi<Settings>("/api/settings");
  const [atOnce, setAtOnce] = useState<string | null>(null);
  // How often each source is checked, as chosen and not saved yet: hours by source.
  const [hours, setHours] = useState<Record<number, number>>({});
  const [switched, setSwitched] = useState<Record<number, boolean>>({}); // and turned on or off
  const save = useAction();
  const [done, setDone] = useState<string | null>(null);
  const loaded = sources.data ?? [];
  const list = order
    ? [...order.flatMap((id) => loaded.filter((s) => s.id === id)), ...loaded.filter((s) => !order.includes(s.id))]
    : loaded;
  const unsaved = !!order && list.some((s, i) => s.id !== loaded[i]?.id);

  const savedAtOnce = settings.data?.max_parallel_downloads;
  const n = Number(atOnce);
  const atOnceEdited = atOnce !== null && savedAtOnce !== undefined && atOnce.trim() !== String(savedAtOnce);
  const atOnceOk = !atOnceEdited || (atOnce.trim() !== "" && Number.isInteger(n) && n >= 1 && n <= MOST_AT_ONCE);
  const hoursOf = (s: Source) => hours[s.id] ?? s.refresh_hours;
  const rescheduled = list.filter((s) => hoursOf(s) !== s.refresh_hours);
  const isOn = (s: Source) => switched[s.id] ?? s.enabled;
  const toggled = list.filter((s) => isOn(s) !== s.enabled);
  const dirty = unsaved || atOnceEdited || rescheduled.length > 0 || toggled.length > 0;
  useLeaveWarning(dirty, "source");

  const act = (fn: () => Promise<unknown>) => action.run(async () => (await fn(), sources.reload()));
  const sortable = useSortable(list.length, (from, to) => setOrder(moved(list.map((s) => s.id), from, to)));
  const submit = () =>
    save.run(async () => {
      let said = "Saved.";
      if (atOnceEdited) {
        settings.setData(await api.put<Settings>("/api/settings", { max_parallel_downloads: n }));
        setAtOnce(null);
      }
      if (rescheduled.length || toggled.length) {
        const r = await api.put<{ rebuilding: boolean }>("/api/sources/rows", {
          hours: Object.fromEntries(rescheduled.map((s) => [s.id, hoursOf(s)])),
          enabled: Object.fromEntries(toggled.map((s) => [s.id, isOn(s)])),
        });
        await sources.reload();
        setHours({});
        setSwitched({});
        if (r.rebuilding) said = "Saved. The guide is rebuilding.";
      }
      if (unsaved) {
        const r = await api.post<{ reordered: number }>("/api/sources/reorder", { ids: list.map((s) => s.id) });
        await sources.reload();
        setOrder(null);
        said = `Saved. ${r.reordered ? `${plural(r.reordered, "channel")} now ${r.reordered === 1 ? "follows" : "follow"} the new order` : "No channel's sources changed order"}; the guide is rebuilding.`;
      }
      setDone(said);
    });

  return (
    <>
      <PageHeader
        title="Sources"
        subtitle="Your guide sources, best first. Drag to reorder, then save. Channels you ordered by hand keep their own order."
        actions={<>
          <SplitButton label="Refresh all sources" disabled={action.busy} onClick={() => act(() => api.post("/api/actions/refresh-all"))}
            items={[{ label: "Force full refresh of all", hint: "Download every source whole and read it, changed or not",
              onClick: () => act(() => api.post("/api/actions/refresh-all?force=true")) }]} />
          <button className="btn" onClick={() => setImporting(true)}>Import from Dispatcharr</button>
          <button className="btn primary" onClick={() => setEditing("new")}>Add source</button>
        </>}
      />
      <ErrorNote error={action.error || sources.error} />
      {newOnes.length > 0 && (
        <div className="note note-info row gap between">
          <span>
            {newOnes.length === 1 ? "1 new source" : `${newOnes.length} new sources`} in Dispatcharr:{" "}
            {newOnes.map((n) => n.name).join(", ")}
          </span>
          <span className="nowrap">
            <button className="btn small" onClick={() => setImporting(true)}>Import…</button>{" "}
            <button className="btn small" onClick={() => act(() => api.post("/api/sources/dispatcharr/new/dismiss")).then(() => fresh.reload())}>
              Dismiss
            </button>
          </span>
        </div>
      )}
      <div className="table-wrap">
        <table className="table sources-table">
          <thead>
            <tr>
              <th style={{ width: 36 }} aria-label="Order" />
              <th className="switch-cell">Enable</th>
              <th>Source</th>
              <th>Used by</th>
              <th>Status</th>
              <th>Guide until</th>
              <th>Checked</th>
              <th>Check every</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {sortable.arrange(list).map(({ item: s, index: i }) => {
              const problem = hasProblem(s);
              return (
                <Fragment key={s.id}>
                  <tr {...sortable.row(i, `${problem ? "has-problem" : ""}${isOn(s) ? "" : " off"}`)}>
                    <td className="sort-cell">
                      <SortHandle {...sortable.handle(i, s.name)} />
                    </td>
                    <td className="switch-cell">
                      <label className="toggle" title={isOn(s) ? "Enabled. Click to leave it out of the guide and stop checking it." : "Disabled: not checked, and not used in the guide. Click to enable it."}>
                        <input type="checkbox" role="switch" checked={isOn(s)} aria-label={`Enable ${s.name}`} onChange={(e) => setSwitched({ ...switched, [s.id]: e.target.checked })} />
                        <span className="toggle-track" aria-hidden />
                      </label>
                    </td>
                    <td className="source-name">
                      <button type="button" className="name-btn" onClick={() => setEditing(s)} title="Edit this source">{s.name}{isOn(s) !== s.enabled && <DirtyDot />}</button>
                      <div className="muted small source-address" title={s.location}>
                        {s.dispatcharr?.linked && <LinkedMark name={s.dispatcharr.dispatcharr_name} onUnlink={() => act(() => api.post(`/api/sources/${s.id}/dispatcharr/unlink`))} />}
                        {s.location.replace(/^https?:\/\//i, "")}
                      </div>
                    </td>
                    <td data-label="Used by"><UsedBy source={s} /></td>
                    <td data-label="Status"><SourceStatus status={s.status} stale={s.stale} enabled={s.enabled} /></td>
                    <td data-label="Guide until" title={s.data_end ? fmtDateTime(s.data_end) : undefined}>
                      {s.data_end ? fmtShortDate(s.data_end) : <span className="muted">—</span>}
                    </td>
                    <td data-label="Checked">
                      <div>
                        {timeAgo(s.last_attempt_at ?? s.last_success_at)}
                        {s.content_changed_at && <div className="muted small">new data {timeAgo(s.content_changed_at)}</div>}
                      </div>
                    </td>
                    <td data-label="Check every">
                      <div>
                        <Schedule label={`Check ${s.name} every`} saved={s.refresh_hours} value={hoursOf(s)}
                          onChange={(h) => setHours((was) => ({ ...was, [s.id]: h }))} />
                        <div className="muted small">{hoursOf(s) !== s.refresh_hours ? "not saved yet" : nextCheck(s)}</div>
                      </div>
                    </td>
                    <td className="source-actions">
                      <div className="row">
                        <SplitButton small label="Refresh" disabled={s.status === "fetching"}
                          onClick={() => act(() => api.post(`/api/sources/${s.id}/refresh`))}
                          items={[{ label: "Force full refresh", hint: "Download the whole file and read it, changed or not",
                            onClick: () => act(() => api.post(`/api/sources/${s.id}/refresh?force=true`)) }]} />
                        <button className="btn small" onClick={() => setEditing(s)}>Edit</button>
                        <button className="btn small danger" onClick={() => setConfirmDelete(s)}>Delete</button>
                      </div>
                    </td>
                  </tr>
                  {problem && (
                    <tr {...sortable.row(i, "source-problem")}>
                      <td colSpan={2} />
                      <td colSpan={7}><Problem source={s} act={act} onChanged={sources.reload} /></td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
            {!list.length && !sources.loading && (
              <tr>
                <td colSpan={9} className="empty">No sources yet.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {list.some((s) => s.dispatcharr?.linked) && (
        <p className="muted small link-legend">
          <LinkIcon /> Linked to Dispatcharr: if the source's address changes there, you're told here. To unlink one, click its link icon, then Unlink.
        </p>
      )}
      {savedAtOnce !== undefined && (
        <div className="row gap wrap small at-once">
          <label className="row gap">
            Sources to download at once
            <input type="number" min={1} max={MOST_AT_ONCE} value={atOnce ?? String(savedAtOnce)} onChange={(e) => setAtOnce(e.target.value)} />
          </label>
          <span className="muted">Used by Refresh all sources. Higher uses more bandwidth and disk space.</span>
        </div>
      )}
      <SaveBar
        dirty={dirty}
        where={[unsaved && "the source order", toggled.length > 0 && "which sources are enabled", rescheduled.length > 0 && "how often sources are checked", atOnceEdited && "downloads at once"].filter(Boolean)}
        note={(unsaved || toggled.length > 0) && "Saving rebuilds the guide."}
        problem={!atOnceOk && `Sources to download at once must be a whole number from 1 to ${MOST_AT_ONCE}.`}
        save={save}
        done={done}
        onDone={() => setDone(null)}
        onSave={submit}
        onDiscard={() => { setOrder(null); setHours({}); setSwitched({}); setAtOnce(null); }}
      />

      {editing && (
        <Modal title={editing === "new" ? "Add source" : `Edit ${editing.name}`} onClose={() => setEditing(null)}>
          <SourceForm source={editing === "new" ? undefined : editing} onCancel={() => setEditing(null)} onSaved={() => (setEditing(null), sources.reload())} />
        </Modal>
      )}
      {importing && (
        <Modal wide title="Import from Dispatcharr" onClose={() => setImporting(false)}>
          <DispatcharrImport onDone={() => (setImporting(false), sources.reload(), fresh.reload())} />
        </Modal>
      )}
      {confirmDelete && (
        <Modal title={`Delete ${confirmDelete.name}?`} onClose={() => setConfirmDelete(null)}>
          <p>The source, its cached data and every channel mapping that uses it are removed. This cannot be undone.</p>
          <div className="row gap end">
            <button className="btn" onClick={() => setConfirmDelete(null)}>Cancel</button>
            <button className="btn danger" onClick={() => act(() => api.del(`/api/sources/${confirmDelete.id}`)).then(() => setConfirmDelete(null))}>
              Delete source
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
