import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Settings, TmdbResult, TmdbTitle, api } from "../api";
import { useBuildFinished } from "../components/Activity";
import { Badge, ErrorNote, Modal, PageHeader, SearchInput, timeAgo, useAction, useApi, useDebounced } from "../components/ui";

// What each title in the guide matched on TMDB, and fixing the wrong ones. Fixes are kept and
// apply on the next build.

type Filter = "all" | "matched" | "not_found" | "pinned";
const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "matched", label: "Matched" },
  { value: "not_found", label: "Not found" },
  { value: "pinned", label: "Fixed by you" },
];

export default function Tmdb() {
  const settings = useApi<Settings>("/api/settings");
  const titles = useApi<{ titles: TmdbTitle[] }>("/api/tmdb/titles");
  const [filter, setFilter] = useState<Filter>("all");
  const [type, setType] = useState("");
  const [q, setQ] = useState("");
  const [fixing, setFixing] = useState<TmdbTitle | null>(null);
  const [changed, setChanged] = useState(false);
  const action = useAction();
  const build = useAction();
  const [building, setBuilding] = useState<"fixes" | "plain" | null>(null); // from the button here, until it's done
  useBuildFinished(() => {
    titles.reload();
    if (!building) setChanged(false); // a build that came by itself: it has them
    setBuilding(null);
  });

  const all = titles.data?.titles ?? [];
  const types = useMemo(() => [...new Set(all.flatMap((t) => t.types))].sort(), [all]);
  const shown = all.filter(
    (t) =>
      (filter === "all" || (filter === "pinned" ? t.pinned : filter === "not_found" ? t.status === "not_found" || t.status === "skipped" : t.status === filter)) &&
      (!type || t.types.includes(type)) &&
      (!q || `${t.title} ${t.tmdb_name ?? ""}`.toLowerCase().includes(q.toLowerCase())),
  );
  const ready = !!titles.data; // until then there's nothing to count
  const count = (f: Filter) =>
    !ready ? "–" : all.filter((t) => (f === "all" ? true : f === "pinned" ? t.pinned : f === "not_found" ? t.status === "not_found" || t.status === "skipped" : t.status === f)).length;

  const pin = (t: TmdbTitle, body: Record<string, unknown>) =>
    action.run(async () => {
      const row = await api.post<TmdbTitle>("/api/tmdb/titles/pin", { key: t.key, ...body });
      titles.setData((d) => d && { titles: d.titles.map((x) => (x.key === row.key ? row : x)) });
      setChanged(true);
      setFixing(null);
    });

  const enabled = settings.data?.tmdb_enabled;
  return (
    <>
      <PageHeader
        title="TMDB"
        subtitle="The TMDB match for each show and movie. Fix or block a wrong one; changes apply on the next build."
        actions={
          <button className="btn" disabled={build.busy} onClick={() => build.run(async () => (await api.post("/api/actions/build"), setBuilding(changed ? "fixes" : "plain"), setChanged(false)))}>
            Rebuild guide
          </button>
        }
      />
      <ErrorNote error={titles.error || action.error || build.error} />
      {settings.data && !enabled && (
        <div className="note">
          TMDB is turned off, so builds don't look anything up. Turn it on in <Link to="/settings#tmdb">Settings</Link>.
        </div>
      )}
      {changed && <div className="note note-info">Your fixes apply when the guide is next built.</div>}
      {building && !changed && <div className="note note-info">Rebuilding the guide{building === "fixes" && " with your fixes"}.</div>}

      <div className="toolbar">
        <SearchInput value={q} onChange={setQ} placeholder="Search titles" />
        <div className="seg">
          {FILTERS.map((f) => (
            <button key={f.value} className={`seg-btn ${filter === f.value ? "active" : ""}`} onClick={() => setFilter(f.value)}>
              {f.label} <span className="muted small">{count(f.value)}</span>
            </button>
          ))}
        </div>
        <select value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All types</option>
          {types.map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
      </div>

      <div className="table-wrap">
        <table className="table tmdb-table">
          <thead>
            <tr>
              <th style={{ width: 56 }} />
              <th>Listed as</th>
              <th>TMDB</th>
              <th style={{ width: 110 }}>Listings</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {shown.map((t) => (
              <tr key={t.key}>
                <td>{t.poster ? <img className="tmdb-poster" src={t.poster} alt="" loading="lazy" /> : <span className="tmdb-poster tmdb-poster-none" />}</td>
                <td>
                  <strong>{t.title}</strong>
                  <div className="muted small">
                    {t.media === "movie" ? "Movie" : "TV"} · {t.types.join(", ")}
                  </div>
                </td>
                <td>
                  {t.status === "matched" && t.url ? (
                    <a href={t.url} target="_blank" rel="noreferrer">
                      {t.tmdb_name}
                      {t.tmdb_year ? ` (${t.tmdb_year})` : ""}
                    </a>
                  ) : t.status === "skipped" ? (
                    <Badge tone="muted">Don't match</Badge>
                  ) : t.status === "error" ? (
                    <Badge tone="warn">Couldn't check</Badge>
                  ) : t.status === "pending" ? (
                    <Badge tone="info">Matched again on the next build</Badge>
                  ) : (
                    <Badge tone="muted">Not found</Badge>
                  )}{" "}
                  {t.pinned && <Badge tone="info">fixed by you</Badge>}
                  <div className="muted small">checked {timeAgo(t.seen_at)}</div>
                </td>
                <td className="small">{t.listings}</td>
                <td className="nowrap" style={{ textAlign: "right" }}>
                  <button className="btn small" onClick={() => setFixing(t)}>{t.status === "matched" ? "Change…" : "Find…"}</button>{" "}
                  {t.pinned ? (
                    <button className="btn small" disabled={action.busy} onClick={() => pin(t, { action: "clear" })} title="Forget your fix: the next build matches it again">
                      Undo fix
                    </button>
                  ) : (
                    t.status !== "skipped" && (
                      <button className="btn small" disabled={action.busy} onClick={() => pin(t, { action: "none" })} title="Never fill this title in from TMDB">
                        Don't match
                      </button>
                    )
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {titles.data && shown.length === 0 && (
          <p className="muted" style={{ padding: 12 }}>
            {all.length === 0 ? "Nothing looked up yet. Titles appear here after a build with TMDB turned on." : "No titles match."}
          </p>
        )}
      </div>
      <p className="muted small">This product uses the TMDB API but is not endorsed or certified by TMDB.</p>

      {fixing && <FixMatch title={fixing} busy={action.busy} error={action.error} onPick={(r) => pin(fixing, { action: "match", id: r.id, media: r.media })} onClose={() => setFixing(null)} />}
    </>
  );
}

function FixMatch({ title, busy, error, onPick, onClose }: {
  title: TmdbTitle;
  busy: boolean;
  error: string | null;
  onPick: (r: TmdbResult) => void;
  onClose: () => void;
}) {
  const [q, setQ] = useState(title.title);
  const [media, setMedia] = useState<"tv" | "movie">(title.media);
  const dq = useDebounced(q);
  const results = useApi<{ results: TmdbResult[] }>(dq.trim() ? `/api/tmdb/search?media=${media}&q=${encodeURIComponent(dq)}` : null);
  return (
    <Modal title={`Match “${title.title}”`} onClose={onClose} wide>
      <div className="row gap">
        <div className="seg">
          <button className={`seg-btn ${media === "tv" ? "active" : ""}`} onClick={() => setMedia("tv")}>TV</button>
          <button className={`seg-btn ${media === "movie" ? "active" : ""}`} onClick={() => setMedia("movie")}>Movie</button>
        </div>
        <SearchInput autoFocus value={q} onChange={setQ} placeholder="Search TMDB" />
      </div>
      <ErrorNote error={results.error || error} />
      <div className="tmdb-results">
        {(results.data?.results ?? []).map((r) => (
          <div key={r.id} className={`tmdb-result ${r.id === title.tmdb_id ? "current" : ""}`}>
            {r.poster ? <img className="tmdb-poster" src={r.poster} alt="" loading="lazy" /> : <span className="tmdb-poster tmdb-poster-none" />}
            <div className="grow">
              <strong>{r.name}</strong>
              {r.year ? ` (${r.year})` : ""} <span className="muted small">{r.countries.join(", ")}</span>
              <div className="muted small clamp">{r.overview || "No overview."}</div>
              <a className="small" href={r.url} target="_blank" rel="noreferrer">On TMDB</a>
            </div>
            <button className="btn small primary" disabled={busy || r.id === title.tmdb_id} onClick={() => onPick(r)}>
              {r.id === title.tmdb_id ? "Current" : "Use this"}
            </button>
          </div>
        ))}
        {results.data?.results.length === 0 && <p className="muted small">Nothing on TMDB by that name.</p>}
      </div>
    </Modal>
  );
}
