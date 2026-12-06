import { KeyboardEvent, MouseEvent, PointerEvent, useEffect, useRef, useState } from "react";

// Drag-to-reorder for a list of units, with no library. A unit is usually one row, but may span
// several rows that move together (Formats' sports block): every row of unit i gets row(i).
//
// With a mouse, press anywhere on a row and drag; a plain click still clicks. Moving sideways
// first is left to text selection. On touch, drag by the grip, so the page still scrolls. The
// grip also takes the keyboard: arrow up and down move the unit one place.
//
// While dragging, the list shows the new order (arrange) and the dragged unit follows the
// pointer; the move is reported once, on release.

const START = 5; // pixels before a press becomes a drag
const SKIP = "input, textarea, select, a, label, [contenteditable], .no-drag";

type Drag = { from: number; to: number; dy: number };
type Box = { top: number; bottom: number };

export function useSortable(count: number, onMove: (from: number, to: number) => void) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const cleanup = useRef<(() => void) | undefined>(undefined);
  useEffect(() => () => cleanup.current?.(), []);

  const start = (e: PointerEvent<HTMLElement>, unit: number, fromHandle: boolean) => {
    if (e.button !== 0 || count < 2) return;
    if (!fromHandle && (e.pointerType !== "mouse" || (e.target as HTMLElement).closest(SKIP))) return;
    const list = e.currentTarget.closest("[data-sort-unit]")?.parentElement;
    if (!list) return;
    const x0 = e.clientX;
    const y0 = e.clientY;
    let boxes: Box[] | null = null;
    let grab = 0;
    let to = unit;

    const measure = () => {
      const b: Box[] = [];
      list.querySelectorAll<HTMLElement>(":scope > [data-sort-unit]").forEach((el) => {
        const i = Number(el.dataset.sortUnit);
        const r = el.getBoundingClientRect();
        const top = r.top + window.scrollY;
        const bottom = r.bottom + window.scrollY;
        b[i] = b[i] ? { top: Math.min(b[i].top, top), bottom: Math.max(b[i].bottom, bottom) } : { top, bottom };
      });
      return b;
    };

    const move = (ev: globalThis.PointerEvent) => {
      if (ev.pointerId !== e.pointerId) return;
      const dx = ev.clientX - x0;
      const dy = ev.clientY - y0;
      if (!boxes) {
        if (!fromHandle && Math.abs(dx) > START && Math.abs(dx) > Math.abs(dy)) return stop();
        if (Math.hypot(dx, dy) < START) return;
        boxes = measure();
        if (boxes.length !== count || boxes.some((b) => !b)) return stop();
        grab = y0 + window.scrollY - boxes[unit].top;
        window.getSelection()?.removeAllRanges();
        document.body.classList.add("sorting");
      }
      ev.preventDefault();
      // A row makes way once the dragged unit's leading edge passes its middle: the top edge for
      // rows above, the bottom edge for rows below. So a tall unit (the sports block) moves rows
      // by where the whole block is, not where it was grabbed.
      const b = boxes;
      const mid = (i: number) => (b[i].top + b[i].bottom) / 2;
      const top = ev.clientY + window.scrollY - grab;
      const bottom = top + (b[unit].bottom - b[unit].top);
      to = 0;
      for (let i = 0; i < count; i++) {
        if (i < unit ? mid(i) < top : i > unit && mid(i) < bottom) to++;
      }
      // Where the unit's slot is in the new order, so it can follow the pointer from there.
      const pitch = (i: number) => (i + 1 < count ? b[i + 1].top - b[i].top : b[i].bottom - b[i].top);
      let slot = b[0].top;
      for (let i = 0, n = 0; n < to; i++) if (i !== unit) (slot += pitch(i)), n++;
      setDrag({ from: unit, to, dy: top - slot });
    };

    const up = (ev: globalThis.PointerEvent) => {
      if (ev.pointerId !== e.pointerId) return;
      const dragged = !!boxes;
      stop();
      if (!dragged) return;
      // The click that follows a drag isn't a click.
      const swallow = (c: Event) => (c.stopPropagation(), c.preventDefault());
      window.addEventListener("click", swallow, { capture: true, once: true });
      window.setTimeout(() => window.removeEventListener("click", swallow, { capture: true }), 0);
      if (to !== unit) onMove(unit, to);
    };

    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", stop);
      document.body.classList.remove("sorting");
      cleanup.current = undefined;
      setDrag(null);
    };

    cleanup.current?.();
    cleanup.current = stop;
    window.addEventListener("pointermove", move, { passive: false });
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", stop);
  };

  return {
    dragging: drag !== null,

    /** The units in the order to show them: the new order while dragging. */
    arrange<T>(units: T[]): { item: T; index: number }[] {
      const out = units.map((item, index) => ({ item, index }));
      if (drag) out.splice(drag.to, 0, ...out.splice(drag.from, 1));
      return out;
    },

    /** Props for each row of unit i (i is its place before any drag). */
    row(i: number, className = "") {
      const lift = drag && drag.from === i ? drag.dy : null;
      return {
        "data-sort-unit": i,
        className: `sort-row${lift !== null ? " sort-lifted" : ""}${className ? ` ${className}` : ""}`,
        style: lift !== null ? { transform: `translateY(${lift}px)` } : undefined,
        onPointerDown: (e: PointerEvent<HTMLElement>) => start(e, i, false),
      };
    },

    /** Props for the grip of unit i. */
    handle(i: number, label: string) {
      return {
        label: `Reorder ${label}`,
        onPointerDown: (e: PointerEvent<HTMLElement>) => (e.stopPropagation(), start(e, i, true)),
        onKeyDown: (e: KeyboardEvent<HTMLButtonElement>) => {
          const to = e.key === "ArrowUp" ? i - 1 : e.key === "ArrowDown" ? i + 1 : -1;
          if (to < 0 || to >= count) return;
          e.preventDefault();
          const list = e.currentTarget.closest("[data-sort-unit]")?.parentElement;
          onMove(i, to);
          // Keep the focus on the grip that moved.
          requestAnimationFrame(() => list?.querySelector<HTMLElement>(`:scope > [data-sort-unit="${to}"] .sort-handle`)?.focus());
        },
      };
    },
  };
}

/** The ⠿ grip at the start of a row. */
export function SortHandle({ label, onPointerDown, onKeyDown }: {
  label: string;
  onPointerDown: (e: PointerEvent<HTMLElement>) => void;
  onKeyDown: (e: KeyboardEvent<HTMLButtonElement>) => void;
}) {
  return (
    <button
      type="button"
      className="sort-handle"
      aria-label={label}
      title="Drag to reorder (or focus and use the arrow keys)"
      onPointerDown={onPointerDown}
      onKeyDown={onKeyDown}
      onClick={(e: MouseEvent) => e.stopPropagation()}
    >
      <svg width="10" height="16" viewBox="0 0 10 16" aria-hidden="true">
        {[2, 8, 14].flatMap((y) => [2, 8].map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.5" fill="currentColor" />))}
      </svg>
    </button>
  );
}

/** Takes a grip's room in a row that can't move, so names still line up. */
export function SortSpacer() {
  return <span className="sort-handle sort-spacer" aria-hidden="true" />;
}

/** Moves one element of a list from one place to another. */
export function moved<T>(list: T[], from: number, to: number): T[] {
  const next = [...list];
  next.splice(to, 0, ...next.splice(from, 1));
  return next;
}
