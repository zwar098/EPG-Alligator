import { useEffect, useState } from "react";
import { api, DispatcharrSource, ImportMapping, Source } from "../api";
import { Badge, Choice, ErrorNote, useAction, useApi } from "./ui";

const MAPPING_OPTIONS: { value: ImportMapping; label: string; hint: string }[] = [
  { value: "unfilled", label: "Auto-map unfilled channels", hint: "Fill channels that have no mapping in a source yet. Existing mappings stay; channels you haven't ordered by hand follow the source order." },
  { value: "all", label: "Auto-map all channels", hint: "Redo every automatic mapping in every source. Mappings you picked by hand are kept." },
  { value: "manual", label: "I'll map them myself", hint: "No automatic mapping. Map channels on the Channels page." },
];

function statusBadge(s: DispatcharrSource) {
  if (!s.is_active) return <Badge tone="muted">Off in Dispatcharr</Badge>;
  if (s.status === "error") return <Badge tone="error">Failing in Dispatcharr</Badge>;
  return null;
}

/** Lists Dispatcharr's EPG sources and imports the ticked ones. In setup, the ones already added are
 * left out (they're listed just above), and there's no mapping yet to choose. */
export default function DispatcharrImport({ onDone, setup = false }: {
  onDone: (created: Source[]) => void;
  setup?: boolean;
}) {
  const found = useApi<{ sources: DispatcharrSource[] }>("/api/sources/dispatcharr");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [mapping, setMapping] = useState<ImportMapping>("unfilled");
  const action = useAction();
  const all = found.data?.sources ?? [];
  const list = setup ? all.filter((s) => s.source_id == null) : all;
  const importable = list.filter((s) => s.importable);

  // Sources that work in Dispatcharr start ticked; ones off or failing there don't.
  useEffect(() => {
    if (found.data) setPicked(new Set(found.data.sources.filter((s) => s.importable && s.is_active && s.status !== "error").map((s) => s.id)));
  }, [found.data]);

  const toggle = (id: number) => setPicked((p) => {
    const next = new Set(p);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    return next;
  });

  const submit = () =>
    action.run(async () => {
      const result = await api.post<{ created: Source[] }>("/api/sources/dispatcharr/import", { ids: [...picked], mapping });
      onDone(result.created);
      await found.reload(); // in setup the list stays: they're here now
    });

  if (found.loading && !found.data) return <p className="muted">Reading Dispatcharr's EPG sources…</p>;
  if (found.error) return <ErrorNote error={found.error} />;

  return (
    <div className="stack">
      {!importable.length && (
        <div className="note note-info">{list.length ? "Nothing new to import; the reason is under each source." : all.length ? "Every source in Dispatcharr is added." : "Dispatcharr has no EPG sources."}</div>
      )}
      <ul className="plain-list">
        {list.map((s) => (
          <li key={s.id} className={`row gap ${s.importable ? "" : "muted"}`}>
            <input type="checkbox" disabled={!s.importable} checked={picked.has(s.id)} onChange={() => toggle(s.id)}
                   aria-label={`Import ${s.name}`} />
            <span className="grow" style={{ minWidth: 0 }}>
              <strong>{s.name}</strong> {statusBadge(s)}
              {s.url && <div className="muted small ellipsis" title={s.url}>{s.url}</div>}
              <div className="muted small">
                {s.reason ?? [
                  s.entries != null ? `${s.entries.toLocaleString()} channels in Dispatcharr` : null,
                  s.refresh_interval > 0 ? `refreshed every ${s.refresh_interval} h` : "refreshed by hand in Dispatcharr (12 h here)",
                ].filter(Boolean).join(" · ")}
              </div>
            </span>
          </li>
        ))}
      </ul>
      {!setup && importable.length > 0 && (
        <div>
          <div className="field-label">Once they've downloaded</div>
          <Choice value={mapping} onChange={setMapping} options={MAPPING_OPTIONS} />
        </div>
      )}
      <ErrorNote error={action.error} />
      {importable.length > 0 && (
        <div className="row gap end">
          <button className="btn primary" disabled={!picked.size || action.busy} onClick={submit}>
            Import {picked.size || ""} source{picked.size === 1 ? "" : "s"}
          </button>
        </div>
      )}
    </div>
  );
}
