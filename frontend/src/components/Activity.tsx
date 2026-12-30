// What the app is doing in the background: a shared feed, the sidebar indicator with its
// details panel, pop-up notices when work finishes, and hooks pages use to refresh themselves.
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { ActivityData, ActivityTask, api } from "../api";
import { fmtTime, timeAgo } from "./ui";

const FAST_MS = 1500; // while something runs or is queued
const SLOW_MS = 12000;

type Toast = { id: number; ok: boolean; title: string; text: string };

type Ctx = {
  data: ActivityData | null;
  /** Server time now, ticking locally between polls (for countdowns). */
  now: number;
  refresh: () => void;
  runNow: (id: string) => Promise<void>;
};

const ActivityContext = createContext<Ctx | null>(null);

export function useActivity(): Ctx {
  const ctx = useContext(ActivityContext);
  if (!ctx) throw new Error("useActivity outside ActivityProvider");
  return ctx;
}

/** True while the guide is being rebuilt or is about to be. */
export function useGuideUpdating(): boolean {
  const { data } = useActivity();
  if (!data) return false;
  return data.pending.length > 0 || data.running.some((t) => /^(build|reload|refresh)/.test(t.key));
}

/** Calls `onBuilt` each time a newer build finishes (not on first load). */
export function useBuildFinished(onBuilt: () => void) {
  const { data } = useActivity();
  const id = data?.last_build?.id;
  const seen = useRef<number | undefined>(undefined);
  const cb = useRef(onBuilt);
  cb.current = onBuilt;
  useEffect(() => {
    if (id === undefined) return;
    if (seen.current !== undefined && id !== seen.current) cb.current();
    seen.current = id;
  }, [id]);
}

export function ActivityProvider({ children }: { children: ReactNode }) {
  const [data, setData] = useState<ActivityData | null>(null);
  const [skew, setSkew] = useState(0); // server clock minus browser clock, seconds
  const [tick, setTick] = useState(Date.now() / 1000);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const timer = useRef<number>();
  const seenRecent = useRef<Set<number> | null>(null);

  const notify = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    setToasts((all) => [...all.slice(-3), { ...t, id }]);
    window.setTimeout(() => setToasts((all) => all.filter((x) => x.id !== id)), t.ok ? 6000 : 12000);
  }, []);

  const poll = useCallback(async () => {
    window.clearTimeout(timer.current);
    let active = false;
    try {
      const d = await api.get<ActivityData>("/api/activity");
      setSkew(d.now - Date.now() / 1000);
      setData(d);
      active = d.running.length > 0 || d.pending.length > 0;
      // Pop up a notice for work that finished since the last look: builds, and anything that failed.
      const ids = new Set(d.recent.map((t) => t.id));
      if (seenRecent.current) {
        for (const t of [...d.recent].reverse()) {
          if (seenRecent.current.has(t.id)) continue;
          if (t.key.startsWith("build") && t.ok) {
            notify({ ok: true, title: "Guide updated", text: (t.message ?? "") + (t.warnings ? ` · ${t.warnings} warning${t.warnings === 1 ? "" : "s"}` : "") });
          } else if (t.key === "refresh-all" && t.ok && t.message?.includes("already up to date")) {
            // No build follows, so this is the only sign the refresh finished.
            notify({ ok: true, title: "Sources checked", text: t.message });
          } else if (!t.ok) {
            notify({ ok: false, title: `${t.label} failed`, text: t.message ?? "" });
          }
        }
      }
      seenRecent.current = ids;
    } catch {
      // Offline or logged out; try again later.
    }
    timer.current = window.setTimeout(poll, active ? FAST_MS : SLOW_MS);
  }, [notify]);

  useEffect(() => {
    poll();
    let soon: number | undefined;
    const onChanged = () => {
      window.clearTimeout(soon);
      soon = window.setTimeout(poll, 300);
    };
    window.addEventListener("epgagg:changed", onChanged);
    return () => {
      window.clearTimeout(timer.current);
      window.clearTimeout(soon);
      window.removeEventListener("epgagg:changed", onChanged);
    };
  }, [poll]);

  // Keep countdowns moving between polls.
  useEffect(() => {
    const t = window.setInterval(() => setTick(Date.now() / 1000), 1000);
    return () => window.clearInterval(t);
  }, []);

  const runNow = useCallback(
    async (id: string) => {
      await api.post("/api/activity/run-now", { id });
      poll();
    },
    [poll],
  );

  const value = useMemo(() => ({ data, now: tick + skew, refresh: poll, runNow }), [data, tick, skew, poll, runNow]);
  return (
    <ActivityContext.Provider value={value}>
      {children}
      <div className="toasts">
        {toasts.map((t) => (
          <button key={t.id} className={`toast ${t.ok ? "toast-ok" : "toast-error"}`} onClick={() => setToasts((all) => all.filter((x) => x.id !== t.id))}>
            <strong>{t.title}</strong>
            {t.text && <span>{t.text}</span>}
          </button>
        ))}
      </div>
    </ActivityContext.Provider>
  );
}

// ------------------------------------------------------------------ formatting

function fmtBytes(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)} GB`;
  if (n >= 1e6) return `${Math.round(n / 1e6)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} KB`;
  return `${n} B`;
}

function percent(t: ActivityTask): number | null {
  if (t.done == null || !t.total) return null;
  return Math.max(0, Math.min(100, (t.done / t.total) * 100));
}

function amount(t: ActivityTask): string {
  if (t.done == null) return "";
  if (t.unit === "bytes") return t.total ? `${fmtBytes(t.done)} of ${fmtBytes(t.total)}` : fmtBytes(t.done);
  if (t.total) return `${t.done} of ${t.total}${t.unit ? ` ${t.unit}` : ""}`;
  return String(t.done);
}

/** "Downloading" -> "downloading", for "3 downloading · 1 reading". */
function stageWord(stage: string): string {
  if (!stage) return "starting";
  return stage === "Waiting to read" ? "waiting" : stage.toLowerCase();
}

/** How far one source update is, 0..1. Downloading is most of the time, then reading. */
function share(t: ActivityTask): number {
  const p = (percent(t) ?? 0) / 100;
  switch (t.stage) {
    case "Downloading":
      return 0.6 * p;
    case "Waiting to read":
      return 0.6;
    case "Reading":
      return 0.6 + 0.35 * p;
    case "Saving":
      return 0.95;
    default:
      return 0;
  }
}

function startsIn(at: number | null, now: number): string {
  return at == null ? "waits for the source updates" : `starts in ${Math.max(0, Math.ceil(at - now))}s`;
}

function elapsed(from: number, now: number): string {
  const s = Math.max(0, Math.round(now - from));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}

function Bar({ pct }: { pct: number | null }) {
  return (
    <span className={`bar ${pct == null ? "bar-busy" : ""}`}>
      <span style={pct == null ? undefined : { width: `${pct}%` }} />
    </span>
  );
}

// ------------------------------------------------------------------ indicator

export function ActivityIndicator() {
  const { data, now } = useActivity();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  if (!data) return null;
  const top = data.running.filter((t) => !t.parent);
  const main = top[0];
  const children = main ? data.running.filter((t) => t.parent === main.key) : [];
  // Show the most detailed thing happening: a source inside "Reloading sources", for example.
  const detail = main ? (children.length === 1 ? children[0] : main) : null;
  const next = [...data.pending].sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity))[0];
  const last = data.last_build;

  let state = "idle";
  let text: ReactNode;
  let pct: number | null | undefined;
  if (main && children.length > 1) {
    // Several sources at once: count them by stage, and fill the bar with their combined progress.
    state = "busy";
    const byStage = new Map<string, number>();
    for (const c of children) byStage.set(stageWord(c.stage), (byStage.get(stageWord(c.stage)) ?? 0) + 1);
    pct = main.total ? Math.min(100, (((main.done ?? 0) + children.reduce((sum, c) => sum + share(c), 0)) / main.total) * 100) : null;
    text = (
      <>
        <span className="activity-title">{main.label}</span>
        <span className="activity-sub">
          {[...byStage].map(([stage, n]) => `${n} ${stage}`).join(" · ")}
          {pct != null ? ` · ${Math.round(pct)}%` : ""}
        </span>
      </>
    );
  } else if (detail) {
    state = "busy";
    pct = percent(detail);
    text = (
      <>
        <span className="activity-title">{detail.label}</span>
        <span className="activity-sub">
          {[detail.stage, pct != null ? `${Math.round(pct)}%` : amount(detail)].filter(Boolean).join(" · ") || "Working…"}
          {top.length > 1 ? ` · +${top.length - 1} more` : ""}
        </span>
      </>
    );
  } else if (next) {
    state = "queued";
    text = (
      <>
        <span className="activity-title">{next.label}</span>
        <span className="activity-sub">{startsIn(next.at, now)}</span>
      </>
    );
  } else if (last) {
    state = last.status === "ok" ? "idle" : "failed";
    text = (
      <>
        <span className="activity-title">{last.status === "ok" ? "Guide up to date" : "Last build failed"}</span>
        <span className="activity-sub">
          {last.status === "ok" ? `${last.programmes.toLocaleString()} listings · ${timeAgo(last.finished_at)}` : timeAgo(last.finished_at)}
        </span>
      </>
    );
  } else {
    text = <span className="activity-title">No guide built yet</span>;
  }

  return (
    <div className="activity" ref={ref}>
      <button className={`activity-pill activity-${state}`} onClick={() => setOpen((o) => !o)} aria-expanded={open} title="Background activity">
        <span className="activity-dot" />
        <span className="activity-text">{text}</span>
        {pct !== undefined && <Bar pct={pct} />}
      </button>
      {open && <ActivityPanel />}
    </div>
  );
}

function TaskRow({ t, now, child }: { t: ActivityTask; now: number; child?: boolean }) {
  const pct = percent(t);
  return (
    <div className={`task ${child ? "task-child" : ""}`}>
      <div className="task-head">
        <span>{t.label}</span>
        <span className="muted small">{elapsed(t.started_at, now)}</span>
      </div>
      <div className="muted small">{[t.stage, amount(t)].filter(Boolean).join(" · ") || "Working…"}</div>
      <Bar pct={pct} />
    </div>
  );
}

function ActivityPanel() {
  const { data, now, runNow } = useActivity();
  const [error, setError] = useState<string | null>(null);
  if (!data) return null;
  const top = data.running.filter((t) => !t.parent);
  const recent = data.recent.filter((t) => !t.parent || !t.ok).slice(0, 8);
  const start = (id: string) => runNow(id).then(() => setError(null), (e) => setError(e.message));

  return (
    <div className="activity-panel" role="dialog" aria-label="Background activity">
      <h4>Running</h4>
      {top.length === 0 && <div className="muted small">Nothing right now.</div>}
      {top.map((t) => (
        <div key={t.id}>
          <TaskRow t={t} now={now} />
          {data.running
            .filter((c) => c.parent === t.key)
            .map((c) => (
              <TaskRow key={c.id} t={c} now={now} child />
            ))}
        </div>
      ))}

      {data.pending.length > 0 && (
        <>
          <h4>Queued</h4>
          {data.pending.map((p) => (
            <div key={p.id} className="task task-queued">
              <span>
                {p.label} <span className="muted small">{p.at == null ? "waiting" : `in ${Math.max(0, Math.ceil(p.at - now))}s`}</span>
              </span>
              {p.at != null && (
                <button className="btn small" onClick={() => start(p.id)}>
                  Run now
                </button>
              )}
            </div>
          ))}
          <div className="muted small">
            Changes are collected for a few seconds so several edits make one rebuild, and a rebuild waits for
            source updates in progress, for up to 2 minutes.
          </div>
          {error && <div className="error-text small">{error}</div>}
        </>
      )}

      <h4>Recent</h4>
      {recent.length === 0 && <div className="muted small">Nothing yet since the app started.</div>}
      {recent.map((t) => (
        <div key={t.id} className="task-done">
          <span className={t.ok ? "ok-mark" : "fail-mark"}>{t.ok ? "✓" : "✕"}</span>
          <div className="grow">
            <div className="task-head">
              <span>{t.label}</span>
              <span className="muted small">{t.finished_at ? timeAgo(t.finished_at) : ""}</span>
            </div>
            {(t.message || t.warnings > 0) && (
              <div className={`small ${t.ok ? "muted" : "error-text"}`}>
                {t.message}
                {t.warnings > 0 ? ` · ${t.warnings} warning${t.warnings === 1 ? "" : "s"} (see Dashboard)` : ""}
              </div>
            )}
          </div>
        </div>
      ))}
      {data.next_build_at && <div className="muted small panel-foot">Next scheduled rebuild at {fmtTime(data.next_build_at)}</div>}
    </div>
  );
}

/** A note for pages that show built data while a newer build is on its way. */
export function UpdatingNote({ what = "this page" }: { what?: string }) {
  const updating = useGuideUpdating();
  if (!updating) return null;
  return <div className="note note-info">A newer guide is being built. {what[0].toUpperCase() + what.slice(1)} updates by itself when it's done.</div>;
}
