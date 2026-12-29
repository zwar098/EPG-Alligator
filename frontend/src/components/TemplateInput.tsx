import { createContext, KeyboardEvent, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { SearchInput } from "./ui";

/** The variables and filters templates can use (from /api/formats). */
export type VarCatalog = {
  groups: { name: string; variables: string[]; artwork: boolean }[];
  variables: Record<string, string>;
  filters: Record<string, string>;
};

export const VarCatalogContext = createContext<VarCatalog | null>(null);

/**
 * What a field takes: "text" (title, subtitle, description: no artwork variables), "url" (an
 * Artwork URL: everything) or "part" (a URL builder part, encoded for the URL already: no artwork
 * variables and no URL-encoding filters).
 */
export type FieldKind = "text" | "url" | "part";

const URL_FILTERS = new Set(["url", "urlencode"]);
const POP_HEIGHT = 360;

type Suggest = { mode: "var" | "filter"; from: number; to: number; items: [string, string][]; active: number };

/** The variables and filters a kind of field can use. */
function choices(catalog: VarCatalog, kind: FieldKind) {
  const groups = catalog.groups
    .filter((g) => kind === "url" || !g.artwork)
    .map((g) => ({ name: g.name, items: g.variables.map((v) => [v, catalog.variables[v] ?? ""] as [string, string]) }));
  const filters = Object.entries(catalog.filters).filter(([k]) => kind !== "part" || !URL_FILTERS.has(k.split(":")[0]));
  return { groups, filters };
}

/** What's being typed at the caret: a variable after "{" (or "||"), a filter after "|". */
function typing(text: string, caret: number): { mode: "var" | "filter"; from: number; prefix: string } | null {
  const before = text.slice(0, caret);
  const open = before.lastIndexOf("{");
  if (open < 0 || before.lastIndexOf("}") > open) return null;
  const inside = before.slice(open + 1);
  let m = /^([a-z_]*)$/i.exec(inside) ?? /\|\|([a-z_]*)$/i.exec(inside);
  if (m) return { mode: "var", from: caret - m[1].length, prefix: m[1].toLowerCase() };
  m = /(?<!\|)\|([a-z]*)$/i.exec(inside);
  if (m) return { mode: "filter", from: caret - m[1].length, prefix: m[1].toLowerCase() };
  return null;
}

/**
 * A template field with its variables at hand: clicking into it opens a list of what this field
 * can use, right below it (search it, hover for what each does, click to insert at the caret),
 * and typing "{" or "|" suggests variables or filters.
 */
export default function TemplateInput({
  value,
  onChange,
  kind,
  fieldName,
  multiline = false,
  placeholder,
  disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  kind: FieldKind;
  /** Shown in the list's header: "Insert into the subtitle". */
  fieldName: string;
  multiline?: boolean;
  placeholder?: string;
  disabled?: boolean;
}) {
  const catalog = useContext(VarCatalogContext);
  const wrap = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const caret = useRef<[number, number]>([value.length, value.length]);
  const [open, setOpen] = useState(false);
  const [above, setAbove] = useState(false);
  const [query, setQuery] = useState("");
  const [hover, setHover] = useState<[string, string] | null>(null);
  const [suggest, setSuggest] = useState<Suggest | null>(null);
  const all = useMemo(() => (catalog ? choices(catalog, kind) : null), [catalog, kind]);

  // Closes when a click lands outside the field and its list.
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => {
      if (!wrap.current?.contains(e.target as Node)) close();
    };
    document.addEventListener("mousedown", down);
    return () => document.removeEventListener("mousedown", down);
  }, [open]);

  // Opens upward when there's no room below and there is above.
  useLayoutEffect(() => {
    if (!open || !input.current) return;
    const r = input.current.getBoundingClientRect();
    setAbove(r.bottom + POP_HEIGHT > window.innerHeight && r.top > POP_HEIGHT);
  }, [open]);

  const close = () => {
    setOpen(false);
    setSuggest(null);
    setQuery("");
    setHover(null);
  };

  const remember = () => {
    const el = input.current;
    if (el) caret.current = [el.selectionStart ?? value.length, el.selectionEnd ?? value.length];
  };

  const place = (text: string, pos: number) => {
    onChange(text);
    caret.current = [pos, pos];
    window.setTimeout(() => {
      input.current?.focus();
      input.current?.setSelectionRange(pos, pos);
    });
  };

  /** A chip: `{name}` or `|filter` at the caret (replacing a selection). */
  const insert = (text: string) => {
    const [from, to] = caret.current;
    place(value.slice(0, from) + text + value.slice(to), from + text.length);
  };

  const refresh = (text: string, pos: number) => {
    const t = all && typing(text, pos);
    if (!t || !all) return setSuggest(null);
    const pool = t.mode === "var" ? all.groups.flatMap((g) => g.items) : all.filters;
    const starts = pool.filter(([k]) => k.startsWith(t.prefix));
    const contains = pool.filter(([k]) => !k.startsWith(t.prefix) && k.includes(t.prefix));
    const items = [...starts, ...contains];
    setSuggest(items.length ? { mode: t.mode, from: t.from, to: pos, items, active: 0 } : null);
  };

  /** A suggestion: replaces what's been typed, closing the braces when nothing does yet. */
  const accept = (s: Suggest, name: string) => {
    const after = value.slice(s.to);
    const brace = /^[}|]/.test(after) ? "" : "}";
    const text = value.slice(0, s.from) + name + brace + after;
    setSuggest(null);
    place(text, s.from + name.length + brace.length);
  };

  const keyDown = (e: KeyboardEvent) => {
    if (suggest) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const step = e.key === "ArrowDown" ? 1 : -1;
        setSuggest({ ...suggest, active: (suggest.active + step + suggest.items.length) % suggest.items.length });
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        accept(suggest, suggest.items[suggest.active][0]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setSuggest(null);
        return;
      }
    }
    if (e.key === "Escape" && open) {
      e.preventDefault();
      close();
    }
  };

  const q = query.trim().toLowerCase();
  const matches = ([k, help]: [string, string]) => !q || k.toLowerCase().includes(q) || help.toLowerCase().includes(q);
  const groups = all?.groups.map((g) => ({ ...g, items: g.items.filter(matches) })).filter((g) => g.items.length) ?? [];
  const filters = all?.filters.filter(matches) ?? [];

  const common = {
    ref: input,
    className: "mono",
    spellCheck: false,
    value,
    placeholder,
    disabled,
    onFocus: () => {
      remember();
      if (!disabled) setOpen(true);
    },
    onClick: remember,
    onKeyUp: remember,
    onSelect: remember,
    onKeyDown: keyDown,
    onChange: (e: { target: { value: string; selectionStart: number | null } }) => {
      const text = e.target.value;
      const pos = e.target.selectionStart ?? text.length;
      onChange(text);
      caret.current = [pos, pos];
      setOpen(true);
      refresh(text, pos);
    },
  };

  const chip = ([k, help]: [string, string], text: string, cls = "chip") => (
    <button
      key={k}
      type="button"
      className={cls}
      onMouseEnter={() => setHover([text, help])}
      onMouseLeave={() => setHover(null)}
      onClick={() => insert(text)}
    >
      {text}
    </button>
  );

  return (
    <div className="tpl-field" ref={wrap} onKeyDown={(e) => e.key === "Escape" && !e.defaultPrevented && open && close()}>
      {multiline ? <textarea rows={2} {...common} /> : <input {...common} />}
      {open && all && !disabled && (
        <div className={`tpl-pop${above ? " above" : ""}`} onMouseDown={(e) => e.target === e.currentTarget && e.preventDefault()}>
          {suggest ? (
            <div className="tpl-suggest" role="listbox">
              {suggest.items.slice(0, 12).map(([k, help], i) => (
                <button
                  key={k}
                  type="button"
                  role="option"
                  aria-selected={i === suggest.active}
                  className={`tpl-suggest-row${i === suggest.active ? " active" : ""}`}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    accept(suggest, k);
                  }}
                >
                  <span className="mono">{suggest.mode === "filter" ? `|${k}` : k}</span>
                  <span className="muted small">{help}</span>
                </button>
              ))}
              <div className="tpl-foot muted small">↑ ↓ to choose · Enter or Tab to insert · Esc to dismiss</div>
            </div>
          ) : (
            <>
              <div className="tpl-head">
                <span className="small">
                  Insert into the <strong>{fieldName.replace(/^\w/, (c) => c.toLowerCase())}</strong>
                </span>
                <button type="button" className="tpl-x" aria-label="Close" onClick={close}>
                  ×
                </button>
              </div>
              <SearchInput className="tpl-search" placeholder="Search variables and filters" value={query} onChange={setQuery} />
              <div className="tpl-body">
                {groups.map((g) => (
                  <div key={g.name} className="var-group">
                    <div className="var-group-name">{g.name}</div>
                    <div className="chips">{g.items.map((it) => chip(it, `{${it[0]}}`))}</div>
                  </div>
                ))}
                {filters.length > 0 && (
                  <div className="var-group">
                    <div className="var-group-name">Filters</div>
                    <div className="chips">{filters.map((it) => chip(it, `|${it[0]}`, "chip chip-filter"))}</div>
                  </div>
                )}
                {!groups.length && !filters.length && <div className="muted small">Nothing matches “{query}”.</div>}
              </div>
              <div className="tpl-foot small">
                {hover ? (
                  <>
                    <code>{hover[0]}</code> <span className="muted">{hover[1]}</span>
                  </>
                ) : (
                  <span className="muted">
                    <code>{"{name}"}</code> a value · <code>{"{name|filter}"}</code> changed · <code>{"{a||b}"}</code> the first not empty ·{" "}
                    <code>[ … ]</code> dropped when a value in it is empty. Type <code>{"{"}</code> or <code>|</code> for suggestions.
                  </span>
                )}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
