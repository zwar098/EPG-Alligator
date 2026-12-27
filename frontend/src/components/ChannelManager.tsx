import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, Channel, IgnoredSummary, Mapping, MappingWhy, Source, SourceChannel } from "../api";
import LogoPicker, { LogoThumb, logoHow } from "./LogoPicker";
import MatchSettings from "./MatchSettings";
import { SortHandle, moved, useSortable } from "./Sortable";
import { Badge, ErrorNote, plural, useAction, useApi, useDebounced } from "./ui";

const MANUAL_TIP = "Mapped by hand: automatic mapping after source downloads skips this channel, and reordering sources keeps its order. Run Auto-Mapping can still add a source it's missing, at the end.";

export default function ChannelManager({ compact, autoSync }: { compact?: boolean; autoSync?: boolean }) {
  const [q, setQ] = useState("");
  const [group, setGroup] = useState("");
  const [profile, setProfile] = useState(""); // a Dispatcharr channel profile
  const [source, setSource] = useState(""); // a source id, or "none" for channels with no source
  const [show, setShow] = useState<"all" | "selected" | "unselected" | "manual" | "nologo" | "logosetting">("all");
  const [activeId, setActiveId] = useState<number | null>(null);
  const [logoFor, setLogoFor] = useState<Channel | null>(null); // the channel whose logo picker is open
  const dq = useDebounced(q);

  const params = new URLSearchParams();
  if (dq) params.set("q", dq);
  if (group) params.set("group", group);
  if (profile) params.set("profile", profile);
  if (source) params.set("source", source);
  if (show === "selected" || show === "unselected") params.set("selected", String(show === "selected"));
  if (show === "manual") params.set("manual", "true");
  if (show === "nologo") params.set("logo", "missing");
  if (show === "logosetting") params.set("logo", "setting");
  const channels = useApi<Channel[]>(`/api/channels?${params}`);
  // Only groups with a channel in the chosen profile; a group that has none drops back to All groups.
  const groups = useApi<string[]>(`/api/channels/groups${profile ? `?${new URLSearchParams({ profile })}` : ""}`);
  useEffect(() => {
    if (group && groups.data && !groups.data.includes(group)) setGroup("");
  }, [groups.data, group]);
  const profiles = useApi<string[]>("/api/channels/profiles");
  const sources = useApi<Source[]>("/api/sources");
  const ignored = useApi<IgnoredSummary>("/api/channels/ignored");
  const action = useAction();
  const [note, setNote] = useState<string | null>(null);

  const list = channels.data ?? [];
  const active = list.find((c) => c.id === activeId) ?? null;
  const selectedCount = list.filter((c) => c.selected).length;

  const setSelected = (ids: number[], selected: boolean) =>
    action.run(async () => {
      const r = await api.post<{ updated: number; auto_mapped: number }>("/api/channels/select", { ids, selected });
      setNote(selected && r.auto_mapped ? `Matched ${r.auto_mapped} source channel(s) automatically.` : null);
      await channels.reload();
    });

  const sync = () =>
    action.run(async () => {
      const r = await api.post<{ added: number; total: number }>("/api/dispatcharr/sync");
      setNote(`Synced ${r.total} channels from Dispatcharr (${r.added} new).`);
      await Promise.all([channels.reload(), groups.reload(), profiles.reload(), ignored.reload()]);
    });

  // First visit with nothing synced yet: pull the channel list without making the user click.
  const triedSync = useRef(false);
  useEffect(() => {
    if (autoSync && !triedSync.current && channels.data && channels.data.length === 0 && !dq && !group && !profile && !source && show === "all") {
      triedSync.current = true;
      sync();
    }
  });

  const automap = () =>
    action.run(async () => {
      const r = await api.post<{ created: number; reordered: number }>("/api/channels/automap", { only_unmapped: true });
      const parts = [`added ${r.created} source channel(s)`];
      if (r.reordered) parts.push(`put ${r.reordered} channel(s) back in the source order`);
      setNote(`Auto-mapping ${parts.join(" and ")}.`);
      await channels.reload();
    });

  return (
    <div className="stack">
      <div className="toolbar">
        <input className="grow" placeholder="Search channels" value={q} onChange={(e) => setQ(e.target.value)} />
        {(profiles.data ?? []).length > 0 && (
          <select value={profile} onChange={(e) => setProfile(e.target.value)} title="Dispatcharr channel profile">
            <option value="">All profiles</option>
            {(profiles.data ?? []).map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        )}
        <select value={group} onChange={(e) => setGroup(e.target.value)}>
          <option value="">All groups</option>
          {(groups.data ?? []).map((g) => (
            <option key={g}>{g}</option>
          ))}
        </select>
        <select value={source} onChange={(e) => setSource(e.target.value)} title="Channels with this source in their list">
          <option value="">All sources</option>
          {(sources.data ?? []).map((s) => (
            <option key={s.id} value={String(s.id)}>
              {s.name}
            </option>
          ))}
          <option value="none">No source</option>
        </select>
        <select value={show} onChange={(e) => setShow(e.target.value as typeof show)}>
          <option value="all">All channels</option>
          <option value="selected">Selected</option>
          <option value="unselected">Not selected</option>
          <option value="manual">Mapped by hand</option>
          <option value="nologo">Without a logo</option>
          <option value="logosetting">Logo from a logo setting</option>
        </select>
      </div>
      <div className="toolbar">
        <button className="btn" disabled={action.busy || !list.length} onClick={() => setSelected(list.map((c) => c.id), true)}>
          Select all shown
        </button>
        <button className="btn" disabled={action.busy || !selectedCount} onClick={() => setSelected(list.filter((c) => c.selected).map((c) => c.id), false)}>
          Deselect all shown
        </button>
        <span className="grow" />
        <button className="btn" disabled={action.busy} onClick={automap}>
          Run Auto-Mapping
        </button>
        <button className="btn" disabled={action.busy} onClick={sync}>
          Sync from Dispatcharr
        </button>
      </div>
      {!compact && <MatchSettings />}
      {note && <div className="note note-ok">{note}</div>}
      {!!ignored.data?.count && (
        <div className="muted small">
          {Object.entries(ignored.data.reasons)
            .map(([why, n]) => `${n} channel${n === 1 ? "" : "s"} hidden: ${why[0].toLowerCase()}${why.slice(1)}`)
            .join("; ")}
          . {compact ? "You can change this later in Settings." : <Link to="/settings">Change in Settings</Link>}
        </div>
      )}
      <ErrorNote error={action.error || channels.error} />

      <div className={`split ${compact ? "split-compact" : ""}`}>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th style={{ width: 36 }} />
                <th style={{ width: 70 }}>#</th>
                <th style={{ width: 64 }}>Logo</th>
                <th>Channel</th>
                <th>Group</th>
                <th>Sources</th>
              </tr>
            </thead>
            <tbody>
              {list.map((c) => (
                <tr key={c.id} className={c.id === activeId ? "active" : ""} onClick={() => setActiveId(c.id)}>
                  <td onClick={(e) => e.stopPropagation()}>
                    <input type="checkbox" checked={c.selected} aria-label={`Generate guide for ${c.name}`} onChange={(e) => setSelected([c.id], e.target.checked)} />
                  </td>
                  <td className="muted">{c.number ?? ""}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <button type="button" className="logo-btn" onClick={() => (setActiveId(c.id), setLogoFor(c))} aria-label={`Change ${c.name}'s logo`}>
                      <LogoThumb logo={c.logo} />
                    </button>
                  </td>
                  <td>{c.name}</td>
                  <td className="muted">{c.group}</td>
                  <td>
                    {c.manual && (
                      <span title={MANUAL_TIP} className="manual-badge">
                        <Badge tone="info">Manual</Badge>
                      </span>
                    )}
                    {c.mappings.length ? (
                      <span className="muted">{c.mappings.map((m) => m.source_name).join(" › ")}</span>
                    ) : c.selected ? (
                      <Badge tone="warn">No source</Badge>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                </tr>
              ))}
              {!list.length && !channels.loading && (
                <tr>
                  <td colSpan={6} className="empty">
                    {dq || group || profile || source || show !== "all"
                      ? "No channels match these filters."
                      : "No channels. Use “Sync from Dispatcharr” to load them."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <aside className="panel">
          {active ? (
            <MappingEditor key={`${active.id}-${active.manual}`} channel={active} sources={sources.data ?? []} onSaved={channels.reload} onLogo={() => setLogoFor(active)} />
          ) : (
            <p className="muted">Pick a channel to see and change which source channels feed it.</p>
          )}
        </aside>
      </div>
      {logoFor && <LogoPicker channel={logoFor} onClose={() => setLogoFor(null)} onSaved={channels.reload} />}
    </div>
  );
}

function MappingEditor({ channel, sources, onSaved, onLogo }: { channel: Channel; sources: Source[]; onSaved: () => void; onLogo: () => void }) {
  const [items, setItems] = useState<Mapping[]>(channel.mappings);
  const [sourceId, setSourceId] = useState<number | "">(sources[0]?.id ?? "");
  useEffect(() => {
    if (sourceId === "" && sources.length) setSourceId(sources[0].id);
  }, [sources, sourceId]);
  const [q, setQ] = useState(channel.name);
  const dq = useDebounced(q);
  const results = useApi<SourceChannel[]>(sourceId ? `/api/sources/${sourceId}/channels?q=${encodeURIComponent(dq)}&limit=15` : null);
  const why = useApi<MappingWhy[]>(`/api/channels/${channel.id}/why`);
  const save = useAction();
  const dirty = useMemo(() => JSON.stringify(items.map((m) => [m.source_id, m.xmltv_id])) !== JSON.stringify(channel.mappings.map((m) => [m.source_id, m.xmltv_id])), [items, channel]);
  const sourceName = (id: number) => sources.find((s) => s.id === id)?.name ?? `Source ${id}`;

  const sortable = useSortable(items.length, (from, to) => setItems((list) => moved(list, from, to)));

  const reason = (m: Mapping) => (why.data ?? []).find((w) => w.source_id === m.source_id && w.xmltv_id === m.xmltv_id);
  const without = (why.data ?? []).filter((w) => !w.xmltv_id && !items.some((m) => m.source_id === w.source_id));

  const add = (sc: Pick<SourceChannel, "source_id" | "xmltv_id" | "names">) => {
    const m: Mapping = { source_id: sc.source_id, source_name: sourceName(sc.source_id), xmltv_id: sc.xmltv_id, names: sc.names, rank: items.length, auto: false };
    const existing = items.findIndex((x) => x.source_id === sc.source_id);
    if (existing >= 0) {
      const next = [...items];
      next[existing] = m;
      setItems(next);
    } else setItems([...items, m]);
  };

  const automatic = () =>
    save.run(async () => {
      await api.post(`/api/channels/${channel.id}/automatic`);
      onSaved();
    });

  const submit = () =>
    save.run(async () => {
      await api.put(`/api/channels/${channel.id}/mappings`, { mappings: items.map(({ source_id, xmltv_id }) => ({ source_id, xmltv_id })) });
      onSaved();
      why.reload();
    });

  return (
    <div className="stack">
      <div>
        <h3>{channel.name}</h3>
        <p className="muted small">
          Dispatcharr #{channel.dispatcharr_id}
          {channel.tvg_id ? ` · tvg-id ${channel.tvg_id}` : ""} · output id <code>{channel.output_id}</code>
        </p>
        {!channel.selected && <div className="note">This channel is not selected, so no guide is generated for it.</div>}
        {channel.logo && (
          <div className="row gap logo-summary">
            <LogoThumb logo={channel.logo} />
            <span className="grow small">
              {logoHow(channel.logo)}
              {channel.logo.note && <span className="muted"> · {channel.logo.note}</span>}
            </span>
            <button className="btn small" onClick={onLogo}>
              Change logo
            </button>
          </div>
        )}
        {channel.manual && (
          <div className="note row gap between">
            <span>
              Mapped by hand: automatic mapping after source downloads skips this channel, and reordering sources keeps its order. Run Auto-Mapping can
              still add a source it's missing, at the end.
            </span>
            <button className="btn small" disabled={save.busy} onClick={automatic} title="Keep these sources, add any missing ones and put them in the source order; auto-mapping treats it like any other channel from now on">
              Back to automatic
            </button>
          </div>
        )}
      </div>

      <div>
        <h4>Sources, best first</h4>
        <p className="muted small">The top source sets the schedule in priority mode; the others fill gaps and missing details. Drag to reorder.</p>
        {items.length === 0 && <p className="muted">No source channels mapped.</p>}
        <ol className="mapping-list">
          {sortable.arrange(items).map(({ item: m, index: i }, place) => (
            <li key={`${m.source_id}-${m.xmltv_id}`} {...sortable.row(i)}>
              <SortHandle {...sortable.handle(i, m.source_name)} />
              <span className="mapping-rank">{place + 1}</span>
              <div className="grow">
                <strong>{m.source_name}</strong> <span className="muted">{m.names[0] ?? m.xmltv_id}</span>
                <div className="muted small">
                  <code>{m.xmltv_id}</code> {m.auto && <Badge tone="info">auto</Badge>}
                </div>
                {reason(m) ? (
                  <>
                    <div className="small">{reason(m)!.text}</div>
                    {reason(m)!.build && <div className="small warn-text">{reason(m)!.build}</div>}
                  </>
                ) : (
                  why.data && <div className="muted small">Your choice, not saved yet</div>
                )}
              </div>
              <button className="icon-btn" onClick={() => setItems(items.filter((_, j) => j !== i))} aria-label="Remove">×</button>
            </li>
          ))}
        </ol>
        <ErrorNote error={why.error} />
        {without.length > 0 && (
          <details className="unmatched">
            <summary>{plural(without.length, "source")} without this channel, and why</summary>
            <ul>
              {without.map((w) => (
                <li key={w.source_id}>
                  <strong>{w.source_name}</strong>
                  <div className="small muted">{w.text}</div>
                  {w.candidates.map((c) => (
                    <div key={c.xmltv_id} className="row gap small">
                      <span className="grow">
                        {c.names[0] ?? c.xmltv_id} <code>{c.xmltv_id}</code>
                      </span>
                      <button className="btn small" title="Adds it to the sources above; Save mapping keeps it" onClick={() => add(c)}>
                        {w.candidates.length > 1 ? "Use this one" : "Use it anyway"}
                      </button>
                    </div>
                  ))}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>

      <div className="stack-sm">
        <h4>Add a source channel</h4>
        <div className="row gap">
          <select value={sourceId} onChange={(e) => setSourceId(Number(e.target.value))}>
            {sources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
          <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search this source" />
        </div>
        <div className="result-list">
          {(results.data ?? []).map((r) => (
            <button key={r.xmltv_id} className="result" onClick={() => add(r)}>
              {r.icon ? <img src={r.icon} alt="" loading="lazy" /> : <span className="logo-ph" />}
              <span className="grow">
                {r.names[0] ?? r.xmltv_id}
                <span className="muted small"> {r.xmltv_id}</span>
              </span>
              <span className="muted small">Add</span>
            </button>
          ))}
          {sourceId && results.data?.length === 0 && <p className="muted small">No matches.</p>}
          {!sources.length && <p className="muted small">Add an EPG source first.</p>}
        </div>
      </div>

      <ErrorNote error={save.error} />
      <div className="row gap end">
        <button className="btn" disabled={!dirty} onClick={() => setItems(channel.mappings)}>
          Reset
        </button>
        <button className="btn primary" disabled={!dirty || save.busy} onClick={submit}>
          {save.busy ? "Saving…" : "Save mapping"}
        </button>
      </div>
    </div>
  );
}
