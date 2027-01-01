import { Fragment, InputHTMLAttributes, KeyboardEvent as ReactKeyboardEvent, MouseEvent as ReactMouseEvent, ReactNode, RefObject, useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api";

// ------------------------------------------------------------------ data hooks

export function useApi<T>(path: string | null, pollMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const pathRef = useRef(path);
  pathRef.current = path;

  const reload = useCallback(async () => {
    const asked = pathRef.current;
    if (!asked) return;
    // An answer that comes after something else was asked for is dropped.
    const current = () => pathRef.current === asked;
    try {
      const result = await api.get<T>(asked);
      if (!current()) return;
      setData(result);
      setError(null);
    } catch (e) {
      if (current()) setError((e as Error).message);
    } finally {
      if (current()) setLoading(false);
    }
  }, []);

  useEffect(() => {
    setLoading(true);
    reload();
    if (!pollMs) return;
    const t = window.setInterval(reload, pollMs);
    return () => window.clearInterval(t);
  }, [path, pollMs, reload]);

  return { data, error, loading, reload, setData };
}

/** The value, once it has stopped changing for `ms` (for search boxes). */
export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Runs an async action, tracking busy state and the last error. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError((e as Error).message);
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}

// Unsaved changes: closing or reloading the tab asks (the browser's own prompt), and so does
// following a link elsewhere in the app.
export function useLeaveWarning(dirty: boolean, what: string) {
  useEffect(() => {
    if (!dirty) return;
    const onUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    const onClick = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!a || a.target === "_blank" || a.hasAttribute("download") || e.ctrlKey || e.metaKey || e.shiftKey) return;
      const url = new URL(a.href, window.location.href);
      if (url.origin !== window.location.origin || url.pathname === window.location.pathname) return;
      if (!window.confirm(`You have unsaved ${what} changes. Leave without saving them?`)) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", onUnload);
    document.addEventListener("click", onClick, true); // before the router's own handler
    return () => {
      window.removeEventListener("beforeunload", onUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [dirty, what]);
}

/** Marks something with changes not saved yet. */
export const DirtyDot = () => <span className="dirty-dot" title="Unsaved changes" aria-label="Unsaved changes" />;

const SAVED_FOR = 8000; // how long "Saved" stays, in ms

/** The one way pages save: a bar along the bottom, there while something isn't saved. `where`: what
 *  changed, when the page has several parts. `problem`: what to fix first; it keeps Save off.
 *  `done`: what to say once saved. `actions`: more buttons. `children`: shown above the buttons. */
export function SaveBar({ dirty, where = [], note, problem, save, saving = save.busy, done, onDone, onSave, onDiscard, actions, children }: {
  dirty: boolean;
  where?: ReactNode[];
  note?: ReactNode;
  problem?: ReactNode;
  save: ReturnType<typeof useAction>;
  saving?: boolean;
  done: string | null;
  onDone: () => void;
  onSave: () => void;
  onDiscard: () => void;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  const close = useRef(onDone);
  close.current = onDone;
  useEffect(() => {
    if (!done) return;
    const t = window.setTimeout(() => close.current(), SAVED_FOR);
    return () => window.clearTimeout(t);
  }, [done]);
  useEffect(() => {
    if (dirty) close.current(); // a new change: "Saved" no longer holds
  }, [dirty]);
  if (!dirty && !save.error && !done) return null;
  return (
    <div className="save-bar" role="status">
      <ErrorNote error={save.error} />
      {children}
      <div className="row gap wrap">
        {dirty ? (
          <>
            <span className="grow">
              Unsaved changes
              {where.map((w, i) => (
                <Fragment key={i}>{i === 0 ? " in " : i === where.length - 1 ? " and " : ", "}{w}</Fragment>
              ))}
              .{note && <> {note}</>}
              {problem && <div className="warn-text small">{problem}</div>}
            </span>
            <button className="btn" disabled={save.busy} onClick={() => { save.setError(null); onDiscard(); }}>Discard</button>
            {actions}
            <button className="btn primary" disabled={save.busy || !!problem} onClick={onSave}>{saving ? "Saving…" : "Save"}</button>
          </>
        ) : (
          <>
            <span className="grow">{done}</span>
            <button className="btn" onClick={() => { save.setError(null); onDone(); }}>Close</button>
          </>
        )}
      </div>
    </div>
  );
}

/** Copy text, also where the browser has no clipboard API: it only gives one to https and localhost,
 *  and most people open this app at http://<server>:8080. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const box = document.createElement("textarea");
    box.value = text;
    box.style.position = "fixed";
    box.style.opacity = "0";
    document.body.appendChild(box);
    box.select();
    try {
      return document.execCommand("copy");
    } catch {
      return false;
    } finally {
      box.remove();
    }
  }
}

// ------------------------------------------------------------------ formatting

export function fmtDateTime(epoch: number | null | undefined): string {
  if (!epoch) return "never";
  return `${new Date(epoch * 1000).toLocaleDateString(undefined, { dateStyle: "medium" })} at ${fmtTime(epoch)}`;
}

/** "Fri Jan 1 at 2:00 PM" */
export function fmtWhen(epoch: number): string {
  return `${fmtShortDate(epoch)} at ${fmtTime(epoch)}`;
}

/** "Fri Jan 1": no comma after the weekday. */
export function fmtShortDate(epoch: number): string {
  const day = new Date(epoch * 1000).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
  return day.replace(/^(\p{L}+\.?),\s/u, "$1 ");
}

/** "2:00 PM", which never breaks before the PM at the end of a line. */
export function fmtTime(epoch: number): string {
  return new Date(epoch * 1000).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }).replace(/\s/g, "\u00a0");
}

export function timeAgo(epoch: number | null | undefined): string {
  if (!epoch) return "never";
  const s = Math.round(Date.now() / 1000 - epoch);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

export function episodeLabel(season?: number | null, episode?: number | null): string {
  if (!season && !episode) return "";
  return `${season ? `S${String(season).padStart(2, "0")}` : ""}${episode ? `E${String(episode).padStart(2, "0")}` : ""}`;
}

// ------------------------------------------------------------------ components

export function Badge({ tone, children }: { tone: "ok" | "warn" | "error" | "muted" | "info"; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function SourceStatus({ status, stale, enabled }: { status: string; stale: boolean; enabled: boolean }) {
  if (!enabled) return <Badge tone="muted">Disabled</Badge>;
  if (status === "fetching") return <Badge tone="info">Fetching</Badge>;
  if (status === "new") return <Badge tone="muted">Not fetched</Badge>;
  if (status === "error") return <Badge tone="error">{stale ? "Down, outdated" : "Down, using last copy"}</Badge>;
  if (stale) return <Badge tone="warn">Outdated</Badge>;
  return <Badge tone="ok">Healthy</Badge>;
}

export const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}

/** A number to type. Emptied it stays blank, and gives NaN: what saves it says what's allowed. */
export function NumberInput({ value, onChange, ...rest }: Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "value" | "onChange"> & {
  value: number | null;
  onChange: (v: number) => void;
}) {
  return (
    <input
      type="number"
      {...rest}
      value={value === null || Number.isNaN(value) ? "" : value}
      onChange={(e) => onChange(e.target.value === "" ? NaN : Number(e.target.value))}
    />
  );
}

/** A box that searches as you type, or finds and adds, with a ✕ to clear it. */
export function SearchInput({ value, onChange, placeholder, className = "", inputRef, ...rest }: Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "value" | "onChange"> & {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  inputRef?: RefObject<HTMLInputElement>;
}) {
  const own = useRef<HTMLInputElement>(null);
  const box = inputRef ?? own;
  return (
    <span className={`search ${className}`}>
      <input
        aria-label={placeholder}
        spellCheck={false}
        autoComplete="off"
        {...rest}
        ref={box}
        type="search"
        value={value}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape" && value) {
            e.preventDefault(); // some browsers do this themselves
            e.stopPropagation(); // a window it's in stays open
            onChange("");
          } else rest.onKeyDown?.(e);
        }}
      />
      {value && (
        // Tab goes past it, to the next box; Esc clears too.
        <button type="button" tabIndex={-1} className="search-x" title="Clear" aria-label={`Clear “${placeholder}”`} onClick={() => { onChange(""); box.current?.focus(); }}>✕</button>
      )}
    </span>
  );
}

export function Toggle({ checked, onChange, label, hint, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: ReactNode; disabled?: boolean }) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="toggle-track" aria-hidden />
      <span>
        <span className="toggle-label">{label}</span>
        {hint && <span className="field-hint">{hint}</span>}
      </span>
    </label>
  );
}

export function Choice<T extends string>({ value, onChange, options }: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string; hint?: string }[];
}) {
  return (
    <div className="choices">
      {options.map((o) => (
        <button type="button" key={o.value} className={`choice ${value === o.value ? "active" : ""}`} onClick={() => onChange(o.value)}>
          <strong>{o.label}</strong>
          {o.hint && <span>{o.hint}</span>}
        </button>
      ))}
    </div>
  );
}

export function ErrorNote({ error }: { error: string | null | undefined }) {
  if (!error) return null;
  return <div className="note note-error">{error}</div>;
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const box = useRef<HTMLDivElement>(null);
  // The keyboard goes into the window, unless a box in it already asked for it, and back to where
  // it was once the window closes.
  const [from] = useState(() => document.activeElement as HTMLElement | null);
  useEffect(() => {
    if (!box.current?.contains(document.activeElement)) box.current?.focus();
    return () => from?.focus?.();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const stayInside = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const el = box.current;
    if (e.key !== "Tab" || !el?.contains(e.target as Node)) return; // a window opened over this one
    const all = [...el.querySelectorAll<HTMLElement>("a[href], button, input, select, textarea, summary, [tabindex]")].filter(
      (x) => x.tabIndex >= 0 && !x.matches(":disabled") && (x.checkVisibility?.() ?? x.getClientRects().length > 0), // not in a closed <details>
    );
    const at = document.activeElement;
    const end = e.shiftKey ? all[0] : all[all.length - 1];
    if (all.length && at !== end && !(e.shiftKey && at === el)) return;
    e.preventDefault();
    (e.shiftKey ? all[all.length - 1] : all[0])?.focus();
  };
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={box} tabIndex={-1} onKeyDown={stayInside} className={`modal ${wide ? "modal-wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Close">×</button>
        </div>
        {children}
      </div>
    </div>
  );
}

/** A picture that opens bigger when clicked; a click anywhere or Escape closes it again. */
/** `hidden`: not loaded yet, or it couldn't be. */
export function Artwork({ src, className, hidden, onLoad, onError }: { src: string; className?: string; hidden?: boolean; onLoad?: () => void; onError?: () => void }) {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const from = button.current;
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopImmediatePropagation(); // closes the picture, not the window it's in
      setOpen(false);
    };
    window.addEventListener("keydown", key, true);
    return () => {
      window.removeEventListener("keydown", key, true);
      from?.focus();
    };
  }, [open]);
  return (
    <>
      <button ref={button} type="button" className="art-btn" title="See it bigger" aria-label="See the artwork bigger" style={hidden ? { display: "none" } : undefined} onClick={() => setOpen(true)}>
        <img className={className} src={src} alt="" loading={hidden ? undefined : "lazy"} onLoad={onLoad} onError={onError} />
      </button>
      {open && createPortal(
        <div className="art-full" role="dialog" aria-modal="true" aria-label="Artwork" onClick={() => setOpen(false)} onKeyDown={(e) => e.key === "Tab" && e.preventDefault()}>
          <img src={src} alt="" />
          <button type="button" className="icon-btn" aria-label="Close" autoFocus>×</button>
        </div>,
        document.body,
      )}
    </>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="row gap">{actions}</div>}
    </header>
  );
}

export type MenuItem = { label: string; hint?: string; onClick: () => void };

type MenuAt = { top?: number; bottom?: number; left?: number; right?: number };

/** Where an open menu is (null: closed). A click elsewhere, Escape, scrolling and resizing close it. */
export function useMenu() {
  const [at, setAt] = useState<MenuAt | null>(null);
  const wrap = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!at) return;
    const close = () => setAt(null);
    const outside = (e: MouseEvent) => { if (!wrap.current?.contains(e.target as Node)) close(); };
    const key = (e: KeyboardEvent) => { 
      if (e.key !== "Escape") return;
      e.stopPropagation(); // closes the menu, not the window it's in
      close();
    };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", key);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", key);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [at]);
  return { at, setAt, wrap };
}

function MenuList({ at, items, close }: { at: MenuAt; items: MenuItem[]; close: () => void }) {
  return (
    <div className="menu" role="menu" style={at}>
      {items.map((item) => (
        <button key={item.label} className="menu-item" role="menuitem" onClick={() => (close(), item.onClick())}>
          <span>{item.label}</span>
          {item.hint && <span className="muted small">{item.hint}</span>}
        </button>
      ))}
    </div>
  );
}

/** A "⋯" button for a row's choices. Its menu ends at the button's right edge, above it where there's no room below. */
export function DotsMenu({ label, items }: { label: string; items: MenuItem[] }) {
  const { at, setAt, wrap } = useMenu();
  const toggle = (e: ReactMouseEvent<HTMLButtonElement>) => {
    if (at) return setAt(null);
    const r = e.currentTarget.getBoundingClientRect();
    const right = document.documentElement.clientWidth - r.right;
    const room = r.bottom + 12 + items.reduce((h, item) => h + (item.hint ? 56 : 36), 0) <= window.innerHeight;
    // Near the window's left edge (a phone's cards), from the button's left edge instead.
    const side = r.right >= 330 ? { right } : { left: Math.max(8, Math.min(r.left, window.innerWidth - 328)) };
    setAt(room ? { top: r.bottom + 4, ...side } : { bottom: window.innerHeight - r.top + 4, ...side });
  };
  return (
    <span ref={wrap}>
      <button type="button" className="icon-btn" onClick={toggle} aria-label={label} title={label} aria-haspopup="menu" aria-expanded={!!at}>⋯</button>
      {at && <MenuList at={at} items={items} close={() => setAt(null)} />}
    </span>
  );
}

/** A button with a ▾ beside it that opens more choices ("Refresh" ▾ "Force full refresh"). The menu
 * is fixed to the window, so a scrolling table doesn't cut it off. */
export function SplitButton({ label, onClick, items, disabled, small, primary }: {
  label: ReactNode; onClick: () => void; items: MenuItem[]; disabled?: boolean; small?: boolean; primary?: boolean;
}) {
  const { at, setAt, wrap } = useMenu();
  const cls = `btn${small ? " small" : ""}${primary ? " primary" : ""}`;
  const toggle = (e: ReactMouseEvent<HTMLButtonElement>) => {
    if (at) return setAt(null);
    const r = e.currentTarget.getBoundingClientRect();
    const start = wrap.current?.getBoundingClientRect().left ?? r.left;
    // Under the button, from its left edge; near the window's right edge, ending at the ▾ instead.
    // On a phone there may be room for neither.
    setAt({ top: r.bottom + 4, ...(start + 330 <= window.innerWidth ? { left: start } : r.right >= 330 ? { right: window.innerWidth - r.right } : { left: Math.max(8, window.innerWidth - 328) }) });
  };
  return (
    <span className="split-btn" ref={wrap}>
      <button className={cls} disabled={disabled} onClick={onClick}>{label}</button>
      <button className={`${cls} split-caret`} disabled={disabled} onClick={toggle} aria-label="More choices"
        aria-haspopup="menu" aria-expanded={!!at}>▾</button>
      {at && <MenuList at={at} items={items} close={() => setAt(null)} />}
    </span>
  );
}
