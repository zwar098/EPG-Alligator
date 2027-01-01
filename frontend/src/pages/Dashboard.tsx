import { useState } from "react";
import { Link } from "react-router-dom";
import { api, Build, Dashboard as DashboardData } from "../api";
import { useBuildFinished } from "../components/Activity";
import Outage from "../components/Outage";
import { Badge, ErrorNote, PageHeader, SourceStatus, copyText, fmtDateTime, plural, timeAgo, useAction, useApi } from "../components/ui";

export default function Dashboard() {
  const { data, error, reload } = useApi<DashboardData>("/api/dashboard", 4000);
  useBuildFinished(reload);
  const action = useAction();
  const [copied, setCopied] = useState(false);

  if (!data) return <div className="muted">{error ?? "Loading…"}</div>;
  const last = data.builds[0];
  const down = data.sources.filter((s) => s.enabled && (s.status === "error" || s.stale));
  const unmapped = data.selected_channels - data.mapped_channels;

  const act = (path: string) => action.run(async () => (await api.post(path), reload()));
  const copy = async () => {
    if (!(await copyText(data.output_url))) return action.setError("The browser didn't allow copying. Select the address above and copy it.");
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  return (
    <>
      <PageHeader
        title="Dashboard"
        actions={
          <>
            <button className="btn primary" disabled={action.busy} onClick={() => act("/api/actions/build")}>
              Rebuild guide
            </button>
          </>
        }
      />
      <ErrorNote error={action.error} />
      {data.update_problem && (
        <div className="note row gap between">
          <span>
            The app updated to {data.update_problem.version}, but couldn't save a copy of the database first: {data.update_problem.error}. Everything works, but
            there's no copy for going back to the version before. The daily setup backups are still in <Link to="/settings#backup">Settings › Backup</Link>.
          </span>
          <button className="btn small" disabled={action.busy} onClick={() => act("/api/update-problem/dismiss")}>Dismiss</button>
        </div>
      )}

      <div className="cards">
        <div className="card">
          <span className="card-label">Guide output</span>
          <code className="output-url">{data.output_url}</code>
          <div className="row gap">
            <button className="btn small" onClick={copy}>{copied ? "Copied" : "Copy URL"}</button>
            <a className="btn small" href="/epg.xml" target="_blank" rel="noreferrer">Open</a>
          </div>
        </div>
        <div className="card">
          <span className="card-label">Channels</span>
          <span className="card-value">{data.selected_channels}</span>
          <span className="muted small">
            in the guide{unmapped > 0 ? <> · <Link to="/channels?show=selected&source=none">{unmapped} without a source</Link></> : ""}
          </span>
        </div>
        <div className="card">
          <span className="card-label">Last build</span>
          {last ? (
            <>
              <span className="card-value">{last.programmes.toLocaleString()}</span>
              <span className="muted small">
                listings · {timeAgo(last.finished_at ?? last.started_at)}{" "}
                <BuildStatus status={last.status} quiet />
              </span>
            </>
          ) : (
            <span className="muted">Not built yet</span>
          )}
        </div>
        <div className="card">
          <span className="card-label">Sources</span>
          <span className="card-value">
            {data.sources.filter((s) => s.enabled).length - down.length}/{data.sources.filter((s) => s.enabled).length}
          </span>
          <span className="muted small">working</span>
        </div>
      </div>

      <Builds builds={data.builds} />

      <div className="grid-2 align-start">
        <section className="panel">
          <div className="row between">
            <h3>Sources</h3>
            <Link to="/sources" className="small">Manage</Link>
          </div>
          {data.sources.length === 0 && <p className="muted">No sources yet. <Link to="/sources">Add one</Link>.</p>}
          <ul className="plain-list">
            {data.sources.map((s) => (
              <li key={s.id}>
                <div className="row gap between">
                  <strong>{s.name}</strong>
                  <SourceStatus status={s.status} stale={s.stale} enabled={s.enabled} />
                </div>
                <div className="muted small">
                  Last good copy {timeAgo(s.last_success_at)} · {s.channel_count} channels
                </div>
                {s.last_error && s.status === "error" && <div className="error-text small">{s.last_error}</div>}
                {s.enabled && <Outage source={s} onChanged={reload} />}
              </li>
            ))}
          </ul>
        </section>

        <section className="panel">
          <h3>Dispatcharr</h3>
          <p className="muted small">Channels last synced {timeAgo(data.dispatcharr_last_sync)}.</p>
          {data.auto_assign_enabled ? (
            data.auto_assign_last && data.auto_assign_last.restored === undefined ? (
              data.auto_assign_last.error ? (
                <div className="note note-error">Auto-assign failed {timeAgo(data.auto_assign_last.at)}: {data.auto_assign_last.error}</div>
              ) : (
                <p className="small">
                  Auto-assign ran {timeAgo(data.auto_assign_last.at)}: {(data.auto_assign_last.assigned ?? 0) + (data.auto_assign_last.already_linked ?? 0)} linked, {data.auto_assign_last.skipped_existing} left alone (already had a guide)
                  {data.auto_assign_last.not_in_dispatcharr_guide ? `, ${data.auto_assign_last.not_in_dispatcharr_guide} not found in the imported guide` : ""}.
                </p>
              )
            ) : (
              <p className="muted small">Auto-assign runs after the next build.</p>
            )
          ) : (
            <p className="muted small">Auto-assign is off. <Link to="/settings#dispatcharr">Turn it on</Link> to link channels in Dispatcharr automatically.</p>
          )}
        </section>
      </div>
    </>
  );
}

/** "48s", "1m 12s". */
function fmtDuration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return m ? `${m}m ${s}s` : `${s}s`;
}

const STATS: { key: keyof NonNullable<Build["stats"]>; label: string; title: string }[] = [
  { key: "tba", label: "TBA filled", title: "\"Teams TBA\" games that now show their teams, repeats included" },
  { key: "college", label: "Leagues added", title: "College listings that named the teams but not the league, so ESPN supplied it" },
  { key: "replays", label: "Replays marked", title: "Game replays ESPN marked" },
  { key: "tmdb", label: "TMDB", title: "Listings filled in from TMDB" },
];

function Builds({ builds }: { builds: Build[] }) {
  const last = builds[0];
  // A column for a lookup no recent build used (turned off, or nothing found) is left out.
  const stats = STATS.filter((c) => c.key === "tba" || c.key === "replays" || builds.some((b) => b.stats?.[c.key]));
  const cols = 5 + stats.length;
  return (
    <section className="panel builds-panel">
      <div className="row between">
        <h3>Builds</h3>
        <Link to="/espn" className="small">What ESPN changed</Link>
      </div>
      {builds.length === 0 ? (
        <p className="muted">No builds yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="table compact builds-table">
            <thead>
              <tr>
                <th>Started</th>
                <th>Status</th>
                <th className="num">Duration</th>
                <th className="num">Channels</th>
                <th className="num">Listings</th>
                {stats.map((c) => (
                  <th key={c.key} className="num" title={c.title}>{c.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {builds.map((b) => (
                <BuildRow key={b.id} b={b} stats={stats} cols={cols} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {last && last.warnings.length > 0 && (
        <details className="warnings">
          <summary>{plural(last.warnings.length, "warning")} in the last build</summary>
          <ul>
            {last.warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

/** A build's status as a badge. `quiet`: nothing for one that finished fine. `after`: a caret. */
function BuildStatus({ status, quiet = false, after }: { status: string; quiet?: boolean; after?: string }) {
  const tail = after ? ` ${after}` : "";
  if (status === "ok") return quiet ? null : <Badge tone="ok">ok</Badge>;
  if (status === "error") return <Badge tone="error">failed{tail}</Badge>;
  if (status === "stopped") return <Badge tone="warn">stopped{tail}</Badge>;
  return <Badge tone="info">{status}</Badge>;
}

function BuildRow({ b, stats, cols }: { b: Build; stats: typeof STATS; cols: number }) {
  const ok = b.status === "ok";
  // Why a build failed or stopped, under it: a click on its status shows or hides it. A failure
  // starts open (something may need fixing); a restart's stop starts closed.
  const reason = (b.status === "error" || b.status === "stopped") && b.message ? b.message : null;
  const [open, setOpen] = useState(b.status === "error");
  const count = (n: number | null | undefined) => (n == null ? <span className="muted">—</span> : n.toLocaleString());
  return (
    <>
      <tr>
        <td className="nowrap">{fmtDateTime(b.started_at)}</td>
        <td>
          {reason ? (
            <button type="button" className="badge-btn" onClick={() => setOpen(!open)} aria-expanded={open} title={reason}>
              <BuildStatus status={b.status} after={open ? "▾" : "▸"} />
            </button>
          ) : (
            <BuildStatus status={b.status} />
          )}
        </td>
        <td className="num">{b.finished_at ? fmtDuration(b.finished_at - b.started_at) : <span className="muted">—</span>}</td>
        <td className="num">{ok ? count(b.channels) : <span className="muted">—</span>}</td>
        <td className="num">{ok ? count(b.programmes) : <span className="muted">—</span>}</td>
        {stats.map((c) => (
          <td key={c.key} className="num">{count(b.stats?.[c.key])}</td>
        ))}
      </tr>
      {reason && open && (
        <tr className={b.status === "stopped" ? "build-error build-stopped" : "build-error"}>
          <td colSpan={cols}>{reason}</td>
        </tr>
      )}
    </>
  );
}
