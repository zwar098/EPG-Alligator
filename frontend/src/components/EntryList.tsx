// A list to find, add to and remove from: words as tags, and "this = that" lines as rows of two boxes.
import { ReactNode, useEffect, useId, useRef, useState } from "react";

export type Pair = {
  first: string; // what the boxes hold, for their placeholders and labels
  second: string;
  optional?: { title: string; hint: string }; // the second can be left out: those entries are tags, and the rest go under this heading
};

/** A name to put in the add box, from a listing or a suggestion; n: each time counts. */
export type Prefill = { first: string; second: string; n: number };

type Props = {
  label: string;
  hint?: ReactNode;
  one: string; // one entry: "category"
  lines: string[]; // the entries; a pair is written "first = second"
  defaults: string[]; // the built-in ones, for "Reset to default"
  onChange: (lines: string[]) => void;
  pair?: Pair;
  commas?: boolean; // typed or pasted commas separate entries
  exact?: boolean; // capitals matter
  ordered?: boolean; // the order means something, so it isn't sorted
  example?: string;
  go?: number; // changes when the box should be gone to
  prefill?: Prefill | null;
  children?: ReactNode;
};

const firstOf = (line: string, pair?: Pair) => (pair ? line.split("=")[0] : line).trim();
// As typed, so a space at the end isn't lost while more is coming.
const secondOf = (line: string) => (line.includes("=") ? line.slice(line.indexOf("=") + 1).replace(/^ /, "") : "");
const tidy = (s: string) => s.trim().replace(/\s+/g, " ");
const entries = (n: number) => `${n} ${n === 1 ? "entry" : "entries"}`;
const named = (names: string[]) => (names.length > 3 ? entries(names.length) : names.map((x) => `“${x}”`).join(", "));

/** The lines with a built-in one back where it was, after the last one before it that's still there. */
function putBack(lines: string[], defaults: string[], line: string, same: (a: string, b: string) => boolean) {
  for (let i = defaults.indexOf(line) - 1; i >= 0; i--) {
    const at = lines.findIndex((x) => same(x, defaults[i]));
    if (at >= 0) return [...lines.slice(0, at + 1), line, ...lines.slice(at + 1)];
  }
  return [line, ...lines];
}

/** A pair's two boxes. Its name counts once the row is left, or on Enter: it decides where the row goes. */
function Row({ id, pair, first, second, onSecond, onDone, children }: {
  id: string;
  pair: Pair;
  first: string;
  second: string;
  onSecond: (v: string) => void;
  onDone: (name: string, stay: boolean) => boolean;
  children: ReactNode;
}) {
  const [name, setName] = useState(first);
  useEffect(() => setName(first), [first]);
  const done = (stay: boolean) => {
    if (!onDone(name, stay) || !name.trim()) setName(first);
  };
  return (
    <li
      data-entry={id}
      className="entry-row"
      onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && done(false)}
      onKeyDown={(e) => {
        if (!(e.target instanceof HTMLInputElement) || e.nativeEvent.isComposing) return;
        if (e.key === "Enter") { e.preventDefault(); done(true); }
        if (e.key === "Escape") setName(first);
      }}
    >
      <input value={name} aria-label={`${pair.first}: ${first}`} onChange={(e) => setName(e.target.value.replace(/=/g, ""))} />
      <input value={second} aria-label={`${pair.second} for ${first}`} onChange={(e) => onSecond(e.target.value)} />
      {children}
    </li>
  );
}

export default function EntryList({ label, hint, one, lines, defaults, onChange, pair, commas, exact, ordered, example, go, prefill, children }: Props) {
  const id = useId();
  const [typed, setTyped] = useState("");
  const [second, setSecond] = useState("");
  const [said, setSaid] = useState<{ text: string; before?: string[] } | null>(null);
  const [text, setText] = useState<string | null>(null); // edited as text
  const find = useRef<HTMLInputElement>(null);
  const other = useRef<HTMLInputElement>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const added = useRef<string | null>(null); // to scroll to once it shows
  const renamed = useRef(false); // and to go back to, as it was moved from under the cursor

  const key = (line: string) => {
    const name = tidy(firstOf(line, pair));
    return exact ? name : name.toLowerCase();
  };
  const same = (a: string, b: string) => key(a) === key(b);
  const split = (s: string) => {
    const seen = new Set<string>();
    return s.split(commas ? /[,\n]/ : "\n").map(tidy).filter((x) => x && !seen.has(key(x)) && seen.add(key(x)));
  };

  useEffect(() => {
    if (go) (area.current ?? find.current)?.focus();
  }, [go]);
  useEffect(() => {
    if (!prefill?.n) return;
    setText(null);
    setSaid(null);
    setTyped(prefill.first);
    setSecond(prefill.second);
    window.setTimeout(() => (prefill.second ? find : other).current?.focus());
  }, [prefill?.n]);
  // The list changed elsewhere ("Discard"): the text follows.
  useEffect(() => {
    if (text !== null && split(text).join("\n") !== lines.map(tidy).join("\n")) setText(lines.join("\n"));
  }, [lines.join("\n")]);

  // The lists scroll, so one just added may be out of sight.
  useEffect(() => {
    const item = added.current === null ? undefined : [...(box.current?.querySelectorAll<HTMLElement>("li") ?? [])].find((x) => x.dataset.entry === added.current);
    added.current = null;
    const list = item?.parentElement;
    if (renamed.current) item?.querySelector("input")?.focus({ preventScroll: true });
    renamed.current = false;
    if (item && list) list.scrollTop += item.getBoundingClientRect().top - list.getBoundingClientRect().top - (list.clientHeight - item.offsetHeight) / 2;
  }, [lines.join("\n")]);

  const builtIn = new Map(defaults.map((d) => [key(d), d]));
  const have = new Set(lines.map(key));

  const edit = (next: string[], message: string | null) => {
    setSaid(message ? { text: message, before: lines } : null);
    onChange(next);
  };
  const add = (raw: string, secondRaw = second) => {
    let found: string[];
    if (pair) {
      const first = tidy(firstOf(raw, pair));
      const rest = tidy(raw.includes("=") ? secondOf(raw) : secondRaw); // "A = B" typed in one go
      if (!first || (!rest && !pair.optional)) {
        setSaid({ text: first ? `Fill in the ${pair.second.toLowerCase()} too.` : `Type the ${pair.first.toLowerCase()} first.` });
        (first ? other : find).current?.focus();
        return;
      }
      found = [rest ? `${first} = ${rest}` : first];
    } else found = split(raw);
    if (!found.length) return setSaid({ text: `Type a ${one} first.` });
    let next = lines;
    const fresh: string[] = [];
    const changed: string[] = [];
    for (const line of found) {
      const at = next.findIndex((x) => same(x, line));
      if (at < 0) {
        const d = builtIn.get(key(line));
        next = d !== undefined ? putBack(next, defaults, d, same).map((x) => (x === d && pair ? line : x)) : [...next, line];
        fresh.push(firstOf(line, pair));
      } else if (pair && tidy(next[at]) !== line) {
        next = next.map((x, i) => (i === at ? line : x));
        changed.push(firstOf(line, pair));
      }
    }
    if (next === lines) setSaid({ text: found.length === 1 ? `${named([firstOf(found[0], pair)])} is already in the list.` : "Those are all in the list already." });
    else {
      added.current = key(found[found.length - 1]);
      edit(next, [fresh.length ? `Added ${named(fresh)}.` : "", changed.length ? `Changed ${named(changed)}.` : ""].filter(Boolean).join(" "));
    }
    setTyped("");
    setSecond("");
    find.current?.focus();
  };
  const remove = (line: string, from: HTMLElement) => {
    // Its button is going: on to the next one, not the box, which would open a phone's keyboard.
    const item = from.closest("li");
    const next = (item?.nextElementSibling ?? item?.previousElementSibling)?.querySelector("button") ?? find.current;
    next?.focus({ preventScroll: true });
    edit(lines.filter((x) => !same(x, line)), `Removed ${named([firstOf(line, pair)])}.`);
  };
  // A row is done with: its new name goes in, and one left with no second part is a tag. False: the name can't be used.
  const finish = (line: string, typedName: string, stay: boolean) => {
    const old = firstOf(line, pair);
    const name = tidy(typedName) || old;
    if (!same(name, line) && have.has(key(name))) {
      setSaid({ text: `${named([name])} is already in the list.` });
      return false;
    }
    const next = pair?.optional && !secondOf(line).trim() ? name : `${name} = ${secondOf(line)}`;
    if (name === old && next.includes("=")) return true;
    if (stay) added.current = key(next);
    renamed.current = stay && !same(next, line);
    edit(lines.map((x) => (same(x, line) ? next : x)), name === old ? null : `Changed ${named([old])} to ${named([name])}.`);
    return true;
  };

  const q = tidy(typed).toLowerCase();
  const filter = commas && q.includes(",") ? "" : pair ? tidy(q.split("=")[0]) : q;
  const shown = lines.filter((x) => x.toLowerCase().includes(filter));
  if (!ordered) shown.sort((a, b) => firstOf(a, pair).localeCompare(firstOf(b, pair), undefined, { numeric: true, sensitivity: "base" }));
  const tags = pair ? shown.filter((x) => pair.optional && !x.includes("=")) : shown;
  const rows = pair ? shown.filter((x) => !tags.includes(x)) : [];
  const different = lines.map(tidy).join("\n") !== defaults.map(tidy).join("\n");

  const button = (line: string) => (
    <button type="button" className="entry-x" title="Remove" aria-label={`Remove ${firstOf(line, pair)}`} onClick={(e) => remove(line, e.currentTarget)}>✕</button>
  );
  const onEnter = (e: React.KeyboardEvent) => {
    if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
    e.preventDefault();
    add(typed);
  };

  return (
    <div ref={box} className="field entries" role="group" aria-labelledby={id}>
      <div className="entries-head">
        <span className="field-label" id={id}>{label}</span>
        <span className="muted small">
          {entries(lines.filter((x) => text !== null || !pair?.optional || !x.includes("=")).length)}
        </span>
        <span className="entries-links">
          <button type="button" className="link-btn small" onClick={() => { setSaid(null); setText(text === null ? lines.join("\n") : null); }}>
            {text === null ? "Edit as text" : "Back to the list"}
          </button>
          {different && defaults.length > 0 && (
            <button type="button" className="link-btn small" onClick={() => edit([...defaults], "Back to the built-in list.")}>Reset to default</button>
          )}
        </span>
      </div>
      {hint && <span className="field-hint">{hint}</span>}
      {text !== null ? (
        <>
          <textarea
            ref={area}
            rows={Math.min(16, Math.max(5, lines.length + 1))}
            value={text}
            placeholder={example}
            aria-label={label}
            spellCheck={false}
            onChange={(e) => { setText(e.target.value); onChange(split(e.target.value)); }}
          />
          <span className="field-hint">{pair ? `One per line: ${pair.first.toLowerCase()} = ${pair.second.toLowerCase()}.${pair.optional ? ` The “=” part is optional.` : ""}` : "One per line."}</span>
        </>
      ) : (
        <>
          <div className={`entries-add ${pair ? "two" : ""}`}>
            <input
              ref={find}
              value={typed}
              placeholder={`Find or add a ${one}`}
              aria-label={`Find or add a ${one}`}
              onChange={(e) => { setTyped(e.target.value); setSaid(null); }}
              onKeyDown={onEnter}
              onPaste={(e) => {
                const pasted = e.clipboardData.getData("text");
                if (pair || typed || !/\n./.test(pasted.trim())) return;
                e.preventDefault(); // a box of one line would run them together
                add(pasted);
              }}
            />
            {pair && <input ref={other} value={second} placeholder={pair.second + (pair.optional ? " (optional)" : "")} aria-label={pair.second} onChange={(e) => { setSecond(e.target.value); setSaid(null); }} onKeyDown={onEnter} />}
            <button type="button" className="btn small" onClick={() => add(typed)}>Add</button>
          </div>
          <div className="small muted entries-said" aria-live="polite">
            {said?.text}
            {said?.before && <> <button type="button" className="link-btn inline" onClick={() => { onChange(said.before!); setSaid(null); }}>Undo</button></>}
          </div>
          {tags.length > 0 && (
            <ul className="entry-tags">
              {tags.map((x) => (
                <li key={key(x)} data-entry={key(x)} className="entry-tag">
                  <span>{firstOf(x, pair)}</span>
                  {button(x)}
                </li>
              ))}
            </ul>
          )}
          {pair?.optional && (rows.length > 0 || !filter) && (
            <div className="entries-sub">
              <div className="entries-head">
                <span className="field-label">{pair.optional.title}</span>
                <span className="muted small">{entries(lines.filter((x) => x.includes("=")).length)}</span>
              </div>
              <span className="field-hint">{pair.optional.hint}</span>
            </div>
          )}
          {rows.length > 0 && (
            <ul className="entry-rows">
              {rows.map((x) => (
                <Row
                  key={key(x)}
                  id={key(x)}
                  pair={pair!}
                  first={firstOf(x, pair)}
                  second={secondOf(x)}
                  onSecond={(v) => { setSaid(null); onChange(lines.map((l) => (same(l, x) ? `${firstOf(l, pair)} = ${v}` : l))); }}
                  onDone={(name, stay) => finish(x, name, stay)}
                >
                  {button(x)}
                </Row>
              ))}
            </ul>
          )}
          {shown.length === 0 && <span className="muted small">{filter ? `Not in the list. Press Enter${pair && !pair.optional ? " when both boxes are filled in" : ""} to add it.` : "Nothing here yet."}</span>}
          {children}
        </>
      )}
    </div>
  );
}
