import { useEffect, useRef, useState } from "react";
import { api, Channel, IgnoredSummary, Mapping, MappingWhy, Settings, Source, SourceChannel } from "../api";
import IgnoredChannels, { IgnoreRules, ignoredWhy } from "./IgnoredChannels";
import LogoPicker, { LogoThumb, logoHow } from "./LogoPicker";
import MatchSettings, { matchNumber } from "./MatchSettings";
import { SortHandle, moved, useSortable } from "./Sortable";
import { Badge, DirtyDot, ErrorNote, Modal, SaveBar, SearchInput, plural, useAction, useApi, useDebounced, useLeaveWarning } from "./ui";

const MANUAL_TIP = "You set these sources by hand, so automatic updates leave them alone. Run Auto-Mapping can still add a missing source at the end.";

const sourceKey = (list: Mapping[]) => JSON.stringify(list.map((m) => [m.source_id, m.xmltv_id]));
type Edited = { name: string; items: Mapping[] };

const SHOWS = ["all", "selected", "unselected", "manual", "nologo", "logosetting"] as const;

/** `onDirty`: whether there are unsaved changes, for a page around it that can leave them behind (setup). */
export default function ChannelManager({ compact, autoSync, onDirty }: { compact?: boolean; autoSync?: boolean; onDirty?: (dirty: boolean) => void }) {
  // Filters a link can start with: "/channels?show=selected&source=none", from the Dashboard.
  const [asked] = useState(() => new URLSearchParams(compact ? "" : window.location.search));
  const [q, setQ] = useState("");
  const [group, setGroup] = useState("");
  const [profile, setProfile] = useState(""); // a Dispatcharr channel profile
  const [source, setSource] = useState(asked.get("source") ?? ""); // a source id, or "none" for channels with no source
  const [show, setShow] = useState<(typeof SHOWS)[number]>(SHOWS.find((x) => x === asked.get("show")) ?? "all");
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

  // Edits wait here until Save: the two settings boxes, and the sources of any number of channels.
  const settings = useApi<Settings>(compact ? null : "/api/settings");
  const [alike, setAlike] = useState<string | null>(null); // as typed; null: as saved
  const [ignoring, setIgnoring] = useState<Partial<IgnoreRules>>({});
  const [mapped, setMapped] = useState<Record<number, Edited>>({});
  const save = useAction();
  const [done, setDone] = useState<string | null>(null);
  const st = settings.data;
  const alikeEdited = !!st && alike !== null && alike.trim() !== String(st.auto_map_threshold);
  const ignoreRules = st && { ignore_teamarr_created: st.ignore_teamarr_created, ignore_teamarr_guides: st.ignore_teamarr_guides, ...ignoring };
  const ignoreEdited = !!st && !!ignoreRules && (ignoreRules.ignore_teamarr_created !== st.ignore_teamarr_created || ignoreRules.ignore_teamarr_guides !== st.ignore_teamarr_guides);
  const mappedNames = Object.values(mapped).map((m) => m.name);
  const dirty = alikeEdited || ignoreEdited || mappedNames.length > 0;
  useLeaveWarning(dirty, "channel");
  useEffect(() => onDirty?.(dirty), [dirty]); // eslint-disable-line react-hooks/exhaustive-deps
  const setSources = (c: Channel, items: Mapping[] | null) =>
    setMapped((old) => {
      const { [c.id]: _, ...rest } = old;
      return items && sourceKey(items) !== sourceKey(c.mappings) ? { ...rest, [c.id]: { name: c.name, items } } : rest;
    });
  const reloadAll = () => Promise.all([channels.reload(), groups.reload(), profiles.reload(), ignored.reload()]);
  const submit = () =>
    save.run(async () => {
      if (alikeEdited || ignoreEdited) {
        settings.setData(await api.put<Settings>("/api/settings", { ...(alikeEdited && { auto_map_threshold: matchNumber(alike!) }), ...(ignoreEdited && ignoreRules) }));
        setAlike(null);
        setIgnoring({});
      }
      const stored: Record<string, Edited> = {};
      try {
        for (const [id, m] of Object.entries(mapped)) {
          await api.put(`/api/channels/${id}/mappings`, { mappings: m.items.map(({ source_id, xmltv_id }) => ({ source_id, xmltv_id })) }).catch((e: Error) => {
            throw new Error(`${m.name}: ${e.message}`);
          });
          stored[id] = m;
        }
      } finally {
        // The saved ones are dropped once the list has them; one that failed stays, to try again.
        await reloadAll();
        setMapped((old) => Object.fromEntries(Object.entries(old).filter(([id, m]) => stored[id] !== m)));
      }
      setDone(mappedNames.length ? "Saved. The guide is rebuilding." : alikeEdited && !ignoreEdited ? "Saved. The next auto-mapping uses it." : "Saved.");
    });

  const list = channels.data ?? [];
  const active = list.find((c) => c.id === activeId) ?? null;
  const editor = useRef<HTMLElement>(null);
  const [opened, setOpened] = useState<{ byKeyboard: boolean } | null>(null); // a new one each time
  /** Shows a channel's sources. On a narrow screen they're below the list, so it scrolls to them;
   * opened with the keyboard, that's where it goes on. */
  const open = (id: number, byKeyboard: boolean) => {
    setActiveId(id);
    setOpened({ byKeyboard });
  };
  useEffect(() => {
    const el = editor.current;
    if (!opened || !el) return;
    if (opened.byKeyboard) el.focus({ preventScroll: true });
    const list = el.previousElementSibling;
    if (list && el.getBoundingClientRect().top >= list.getBoundingClientRect().bottom) el.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [opened]);
  const on = list.filter((c) => c.selected);
  const filtered = !!(dq || group || profile || source || show !== "all");
  const changing = q !== dq || channels.loading; // the list is about to be another one
  const [turningOff, setTurningOff] = useState<Channel[] | null>(null); // asked about first

  /** Puts channels in the guide or takes them out, at once. */
  const setSelected = (ids: number[], selected: boolean) =>
    action.run(async () => {
      channels.setData(list.map((c) => (ids.includes(c.id) ? { ...c, selected } : c))); // the switch moves as it's clicked
      try {
        const r = await api.post<{ updated: number; auto_mapped: number }>("/api/channels/select", { ids, selected });
        setNote(selected && r.auto_mapped ? `Matched ${plural(r.auto_mapped, "source channel")} automatically.` : null);
      } finally {
        await channels.reload();
      }
    });
  const these = list.length === 1 ? "this channel" : `these ${list.length.toLocaleString()}`;

  const sync = () =>
    action.run(async () => {
      const r = await api.post<{ added: number; total: number }>("/api/dispatcharr/sync");
      setNote(`Synced ${r.total} channels from Dispatcharr (${r.added} new).`);
      await reloadAll();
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
      const parts = [`added ${plural(r.created, "source channel")}`];
      if (r.reordered) parts.push(`put ${plural(r.reordered, "channel")} back in the source order`);
      setNote(`Auto-mapping ${parts.join(" and ")}.`);
      await channels.reload();
    });

  return (
    <div className="stack">
      <div className="toolbar">
        <SearchInput value={q} onChange={setQ} placeholder="Search channels" />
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
          <option value="selected">In the guide</option>
          <option value="unselected">Not in the guide</option>
          <option value="manual">Mapped by hand</option>
          <option value="nologo">Without a logo</option>
          <option value="logosetting">Logo from a logo setting</option>
        </select>
      </div>
      <div className="toolbar">
        <button className="btn" disabled={action.busy || changing || on.length === list.length} onClick={() => setSelected(list.filter((c) => !c.selected).map((c) => c.id), true)}>
          {filtered && list.length ? `Turn on ${these}` : "Turn all on"}
        </button>
        <button className="btn" disabled={action.busy || changing || !on.length} onClick={() => setTurningOff(on)}>
          {filtered && list.length ? `Turn off ${these}` : "Turn all off"}
        </button>
        <span className="grow" />
        <button className="btn" disabled={action.busy} onClick={automap}>
          Run Auto-Mapping
        </button>
        <button className="btn" disabled={action.busy} onClick={sync}>
          Sync from Dispatcharr
        </button>
      </div>
      {!compact && (
        <>
          <MatchSettings value={alike ?? (st ? String(st.auto_map_threshold) : null)} edited={alikeEdited} onChange={setAlike} />
          <IgnoredChannels summary={ignored.data} rules={ignoreRules} edited={ignoreEdited} onChange={(p) => setIgnoring((d) => ({ ...d, ...p }))} />
        </>
      )}
      {note && <div className="note note-ok">{note}</div>}
      {compact && !!ignored.data?.count && (
        <div className="muted small">{ignoredWhy(ignored.data)}. You can change this later on the Channels page.</div>
      )}
      <ErrorNote error={action.error || channels.error || settings.error} />

      {list.length > 0 && (
        <p className="muted small">
          {on.length.toLocaleString()} of {plural(list.length, filtered ? "matching channel" : "channel")} {on.length === 1 ? "is" : "are"} in the guide. Switches
          take effect right away.
        </p>
      )}
      <div className={`split ${compact ? "split-compact" : ""}`}>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th className="switch-cell" style={{ width: 72 }}>In guide</th>
                <th style={{ width: 70 }}>#</th>
                <th style={{ width: 64 }}>Logo</th>
                <th>Channel</th>
                <th>Group</th>
                <th>Sources</th>
              </tr>
            </thead>
            <tbody>
              {list.map((c) => (
                <tr key={c.id} className={`${c.id === activeId ? "active" : ""}${c.selected ? "" : " off"}`} onClick={(e) => open(c.id, e.detail === 0)}>
                  <td className="switch-cell" onClick={(e) => e.stopPropagation()}>
                    <label className="toggle" title={c.selected ? "In the guide. Click to take it out." : "Not in the guide. Click to put it in."}>
                      <input type="checkbox" role="switch" checked={c.selected} aria-label={`${c.name} in the guide`} onChange={(e) => setSelected([c.id], e.target.checked)} />
                      <span className="toggle-track" aria-hidden />
                    </label>
                  </td>
                  <td className="muted">{c.number ?? ""}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <button type="button" className="logo-btn" onClick={() => (setActiveId(c.id), setLogoFor(c))} aria-label={`Change ${c.name}'s logo`}>
                      <LogoThumb logo={c.logo} />
                    </button>
                  </td>
                  <td>
                    {/* The click reaches the row, which opens the channel. */}
                    <button type="button" className="row-name" aria-pressed={c.id === activeId}>{c.name}</button>
                    {mapped[c.id] && <DirtyDot />}
                  </td>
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
                    {filtered
                      ? "No channels match these filters."
                      : "No channels. Use “Sync from Dispatcharr” to load them."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <aside className="panel" ref={editor} tabIndex={-1}>
          {active ? (
            <MappingEditor key={active.id} channel={active} items={mapped[active.id]?.items ?? active.mappings} onItems={(items) => setSources(active, items)} sources={sources.data ?? []} onSaved={channels.reload} onLogo={() => setLogoFor(active)} />
          ) : (
            <p className="muted">Pick a channel to see and change which source channels feed it.</p>
          )}
        </aside>
      </div>
      {turningOff && (
        <Modal title={turningOff.length === 1 ? `Turn off ${turningOff[0].name}?` : `Turn off ${turningOff.length.toLocaleString()} channels?`} onClose={() => setTurningOff(null)}>
          <p>
            {turningOff.length === 1 ? "It's taken out of the guide. Its" : "They're taken out of the guide. Their"} sources and logos are kept, for when you turn{" "}
            {turningOff.length === 1 ? "it" : "them"} back on.
          </p>
          <div className="row end gap">
            <button className="btn" onClick={() => setTurningOff(null)}>
              Cancel
            </button>
            <button className="btn danger" onClick={() => (setSelected(turningOff.map((c) => c.id), false), setTurningOff(null))}>
              Turn off
            </button>
          </div>
        </Modal>
      )}
      {logoFor && <LogoPicker channel={logoFor} onClose={() => setLogoFor(null)} onSaved={channels.reload} />}
      <SaveBar
        dirty={dirty}
        where={[
          ...(alikeEdited ? ["auto-mapping"] : []),
          ...(ignoreEdited ? ["ignored channels"] : []),
          ...(mappedNames.length > 3 ? [`the sources of ${mappedNames.length} channels`] : mappedNames.map((name) => <strong>{name}</strong>)),
        ]}
        note={mappedNames.length > 0 && "Saving rebuilds the guide."}
        problem={alikeEdited && matchNumber(alike!) === null && "How alike names must be is a whole number from 50 to 100."}
        save={save}
        done={done}
        onDone={() => setDone(null)}
        onSave={submit}
        onDiscard={() => { setAlike(null); setIgnoring({}); setMapped({}); }}
      />
    </div>
  );
}

/** `items`: the channel's sources as edited; the page keeps and saves them. `onItems(null)` undoes the edits. */
function MappingEditor({ channel, items, onItems, sources, onSaved, onLogo }: {
  channel: Channel;
  items: Mapping[];
  onItems: (items: Mapping[] | null) => void;
  sources: Source[];
  onSaved: () => Promise<void>;
  onLogo: () => void;
}) {
  const [sourceId, setSourceId] = useState<number | "">(sources[0]?.id ?? "");
  useEffect(() => {
    if (sourceId === "" && sources.length) setSourceId(sources[0].id);
  }, [sources, sourceId]);
  const [q, setQ] = useState(channel.name);
  const dq = useDebounced(q);
  const results = useApi<SourceChannel[]>(sourceId ? `/api/sources/${sourceId}/channels?q=${encodeURIComponent(dq)}&limit=15` : null);
  const why = useApi<MappingWhy[]>(`/api/channels/${channel.id}/why`);
  const save = useAction();
  const storedKey = sourceKey(channel.mappings);
  const dirty = sourceKey(items) !== storedKey;
  // Saved, or matched again: why each source is there may have changed.
  const explained = useRef(`${storedKey}${channel.manual}`);
  useEffect(() => {
    const now = `${storedKey}${channel.manual}`;
    if (explained.current !== now) why.reload();
    explained.current = now;
  }, [storedKey, channel.manual]);
  const sourceName = (id: number) => sources.find((s) => s.id === id)?.name ?? `Source ${id}`;

  const sortable = useSortable(items.length, (from, to) => onItems(moved(items, from, to)));

  const reason = (m: Mapping) => (why.data ?? []).find((w) => w.source_id === m.source_id && w.xmltv_id === m.xmltv_id);
  const without = (why.data ?? []).filter((w) => !w.xmltv_id && !items.some((m) => m.source_id === w.source_id));

  const add = (sc: Pick<SourceChannel, "source_id" | "xmltv_id" | "names">) => {
    const m: Mapping = { source_id: sc.source_id, source_name: sourceName(sc.source_id), xmltv_id: sc.xmltv_id, names: sc.names, rank: items.length, auto: false };
    const existing = items.findIndex((x) => x.source_id === sc.source_id);
    if (existing >= 0) {
      const next = [...items];
      next[existing] = m;
      onItems(next);
    } else onItems([...items, m]);
  };

  const automatic = () =>
    save.run(async () => {
      await api.post(`/api/channels/${channel.id}/automatic`);
      await onSaved();
      onItems(null);
    });

  return (
    <div className="stack">
      <div>
        <h3>{channel.name}</h3>
        <p className="muted small">
          Dispatcharr #{channel.dispatcharr_id}
          {channel.tvg_id ? ` · tvg-id ${channel.tvg_id}` : ""} · output id <code>{channel.output_id}</code>
        </p>
        {!channel.selected && <div className="note">This channel is turned off, so it isn't in the guide.</div>}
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
              You set these sources by hand, so automatic updates leave them alone. Run Auto-Mapping can still add a missing source at the end.
            </span>
            <button className="btn small" disabled={save.busy} onClick={automatic} title="Keep these sources, add any missing ones and put them in the source order; auto-mapping treats it like any other channel from now on">
              Back to automatic
            </button>
          </div>
        )}
      </div>

      <div>
        <div className="row gap between">
          <h4>Sources, best first</h4>
          {dirty && <button className="link-btn small" onClick={() => onItems(null)}>Undo changes</button>}
        </div>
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
              <button className="icon-btn" onClick={() => onItems(items.filter((_, j) => j !== i))} aria-label="Remove">×</button>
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
                      <button className="btn small" title="Adds it to the sources above; Save keeps it" onClick={() => add(c)}>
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
          <SearchInput value={q} onChange={setQ} placeholder="Search this source" />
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
    </div>
  );
}
