import { useState } from "react";
import { api, Settings, Source } from "../api";
import DispatcharrImport from "../components/DispatcharrImport";
import Outage from "../components/Outage";
import SourceForm from "../components/SourceForm";
import { SortHandle, moved, useSortable } from "../components/Sortable";
import { ErrorNote, Modal, PageHeader, SourceStatus, SplitButton, fmtDateTime, fmtShortDate, timeAgo, useAction, useApi } from "../components/ui";

export default function Sources() {
  const sources = useApi<Source[]>("/api/sources", 5000);
  const [editing, setEditing] = useState<Source | "new" | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<Source | null>(null);
  const [importing, setImporting] = useState(false);
  const fresh = useApi<{ sources: { id: number; name: string }[] }>("/api/sources/dispatcharr/new", 60000);
  const newOnes = fresh.data?.sources ?? [];
  const action = useAction();
  // Dragging only rearranges the list here; Save stores the order and rebuilds the guide once.
  const [order, setOrder] = useState<number[] | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const loaded = sources.data ?? [];
  const list = order
    ? [...order.flatMap((id) => loaded.filter((s) => s.id === id)), ...loaded.filter((s) => !order.includes(s.id))]
    : loaded;
  const unsaved = !!order && list.some((s, i) => s.id !== loaded[i]?.id);

  const act = (fn: () => Promise<unknown>) => action.run(async () => (await fn(), sources.reload()));
  const sortable = useSortable(list.length, (from, to) => {
    setOrder(moved(list.map((s) => s.id), from, to));
    setSaved(null);
  });
  const saveOrder = () =>
    act(async () => {
      const r = await api.post<{ reordered: number }>("/api/sources/reorder", { ids: list.map((s) => s.id) });
      setOrder(null);
      setSaved(
        `Order saved. ${r.reordered ? `${r.reordered} channel(s) now follow it` : "No channel's sources changed order"}; the guide is being rebuilt.`,
      );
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
      {unsaved && (
        <div className="note note-info row gap between">
          <span>The new order isn't saved yet.</span>
          <span className="nowrap">
            <button className="btn small primary" disabled={action.busy} onClick={saveOrder}>Save order</button>{" "}
            <button className="btn small" disabled={action.busy} onClick={() => setOrder(null)}>Discard</button>
          </span>
        </div>
      )}
      {saved && !unsaved && <div className="note note-ok">{saved}</div>}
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
        <table className="table">
          <thead>
            <tr>
              <th style={{ width: 36 }} aria-label="Order" />
              <th>Source</th>
              <th>Status</th>
              <th>Last checked</th>
              <th>Guide covers</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {sortable.arrange(list).map(({ item: s, index: i }) => (
              <tr key={s.id} {...sortable.row(i)}>
                <td className="sort-cell">
                  <SortHandle {...sortable.handle(i, s.name)} />
                </td>
                <td>
                  <strong>{s.name}</strong>
                  <div className="muted small ellipsis" title={s.location}>{s.location}</div>
                  {s.status === "error" && s.last_error && <div className="error-text small">{s.last_error}</div>}
                  {s.enabled && <Outage source={s} onChanged={sources.reload} />}
                  {s.dispatcharr?.linked && !s.dispatcharr.notice && (
                    <div className="muted small">
                      Linked to Dispatcharr{s.dispatcharr.dispatcharr_name && s.dispatcharr.dispatcharr_name !== s.name ? ` (${s.dispatcharr.dispatcharr_name})` : ""}
                      {" · "}
                      <button className="link-btn" onClick={() => act(() => api.post(`/api/sources/${s.id}/dispatcharr/unlink`))}>Unlink</button>
                    </div>
                  )}
                  {s.dispatcharr?.notice === "url_changed" && (
                    <div className="note note-info small" style={{ marginTop: 6 }}>
                      Dispatcharr's URL for this source changed to
                      <div className="ellipsis" title={s.dispatcharr.new_url}><code>{s.dispatcharr.new_url}</code></div>
                      <div className="row gap" style={{ marginTop: 6 }}>
                        <button className="btn small primary" onClick={() => act(() => api.post(`/api/sources/${s.id}/dispatcharr/use-new-url`))}>Use new URL</button>
                        <button className="btn small" onClick={() => act(() => api.post(`/api/sources/${s.id}/dispatcharr/keep-current`))}>Keep current</button>
                      </div>
                    </div>
                  )}
                  {s.dispatcharr?.notice === "gone" && (
                    <div className="note small" style={{ marginTop: 6 }}>
                      No longer in Dispatcharr. This source keeps working here.{" "}
                      <button className="btn small" onClick={() => act(() => api.post(`/api/sources/${s.id}/dispatcharr/unlink`))}>Unlink</button>
                    </div>
                  )}
                </td>
                <td>
                  <SourceStatus status={s.status} stale={s.stale} enabled={s.enabled} />
                  <div className="muted small">{s.channel_count} channels</div>
                </td>
                <td>
                  <span className="nowrap">{timeAgo(s.last_success_at)}</span>
                  {s.content_changed_at && <div className="muted small nowrap">changed {timeAgo(s.content_changed_at)}</div>}
                  <div className="muted small nowrap">every {s.refresh_hours} h</div>
                </td>
                <td className="small nowrap" title={s.data_end ? fmtDateTime(s.data_end) : undefined}>
                  {s.data_end ? <>until {fmtShortDate(s.data_end)}</> : <span className="muted">—</span>}
                </td>
                <td className="nowrap">
                  <SplitButton small label="Refresh" disabled={s.status === "fetching"}
                    onClick={() => act(() => api.post(`/api/sources/${s.id}/refresh`))}
                    items={[{ label: "Force full refresh", hint: "Download the whole file and read it, changed or not",
                      onClick: () => act(() => api.post(`/api/sources/${s.id}/refresh?force=true`)) }]} />{" "}
                  <button className="btn small" onClick={() => setEditing(s)}>Edit</button>{" "}
                  <button className="btn small danger" onClick={() => setConfirmDelete(s)}>Delete</button>
                </td>
              </tr>
            ))}
            {!list.length && !sources.loading && (
              <tr>
                <td colSpan={6} className="empty">No sources yet.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <DownloadsAtOnce />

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

const MOST_AT_ONCE = 10; // as the server (scheduler.PARALLEL_DOWNLOADS_LIMIT)

/** How many sources "Refresh all sources" downloads together. */
function DownloadsAtOnce() {
  const settings = useApi<Settings>("/api/settings");
  const [typed, setTyped] = useState<string | null>(null); // null: as saved
  const save = useAction();
  const saved = settings.data?.max_parallel_downloads;
  if (saved === undefined) return null;
  const value = typed ?? String(saved);
  const n = Number(value);
  const ok = value.trim() !== "" && Number.isInteger(n) && n >= 1 && n <= MOST_AT_ONCE;
  const submit = () =>
    save.run(async () => {
      settings.setData(await api.put<Settings>("/api/settings", { max_parallel_downloads: n }));
      setTyped(null);
    });
  return (
    <div className="stack-sm small at-once">
      <div className="row gap wrap">
        <label className="row gap">
          Sources to download at once
          <input type="number" min={1} max={MOST_AT_ONCE} value={value} onChange={(e) => setTyped(e.target.value)} />
        </label>
        <span className="muted">Used by Refresh all sources. Higher uses more bandwidth and disk space.</span>
        {value !== String(saved) && (
          <>
            <button className="btn small" disabled={save.busy} onClick={() => setTyped(null)}>Discard</button>
            <button className="btn small primary" disabled={save.busy || !ok} onClick={submit}>{save.busy ? "Saving…" : "Save"}</button>
          </>
        )}
      </div>
      {!ok && <span className="warn-text">Use a whole number from 1 to {MOST_AT_ONCE}.</span>}
      <ErrorNote error={save.error} />
    </div>
  );
}
