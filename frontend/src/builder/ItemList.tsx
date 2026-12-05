// One editable line per bullet: type, reorder (up/down), delete, add.
// Keyboard: Enter starts a new line below, Backspace on an empty line removes it, and pasting
// several lines splits them into separate items. Every button is a real, labelled button.
import { useRef } from "react";
import { IconChevronDown, IconChevronUp, IconPlus, IconTrash } from "../components/studio/icons";

export function ItemList({
  items,
  onChange,
  noun,
  idPrefix,
  placeholder,
  addLabel,
}: {
  items: string[];
  /** `coalesce` is set for typing (so it undoes as one step), absent for structural changes. */
  onChange: (items: string[], coalesce?: string) => void;
  /** e.g. "highlight", used in button labels: "Move highlight 2 up". */
  noun: string;
  idPrefix: string;
  placeholder?: string;
  addLabel: string;
}) {
  const list = useRef<HTMLOListElement>(null);

  // Focus a control in row `i` after React has re-rendered.
  function focusLater(i: number, what: "text" | "up" | "down", caret?: "end") {
    requestAnimationFrame(() => {
      const row = list.current?.querySelector<HTMLElement>(`[data-row="${i}"]`);
      const el =
        what === "text"
          ? row?.querySelector<HTMLTextAreaElement>("textarea")
          : row?.querySelector<HTMLButtonElement>(`button[data-act="${what}"]`);
      if (!el) return;
      // a disabled button cannot take focus; fall back to the line itself
      if (el instanceof HTMLButtonElement && el.disabled) {
        row?.querySelector<HTMLTextAreaElement>("textarea")?.focus();
        return;
      }
      el.focus();
      if (caret === "end" && el instanceof HTMLTextAreaElement) el.setSelectionRange(el.value.length, el.value.length);
    });
  }

  function edit(i: number, value: string) {
    if (value.includes("\n")) {
      // pasted (or typed) several lines: one item each
      const parts = value.split(/\r?\n/);
      const next = [...items.slice(0, i), ...parts, ...items.slice(i + 1)];
      onChange(next);
      focusLater(i + parts.length - 1, "text", "end");
      return;
    }
    onChange(
      items.map((v, j) => (j === i ? value : v)),
      `${idPrefix}.${i}`,
    );
  }
  function insertAfter(i: number) {
    onChange([...items.slice(0, i + 1), "", ...items.slice(i + 1)]);
    focusLater(i + 1, "text");
  }
  function remove(i: number) {
    onChange(items.filter((_, j) => j !== i));
    if (items.length > 1) focusLater(Math.max(0, i - 1), "text", "end");
  }
  function move(i: number, dir: -1 | 1) {
    const j = i + dir;
    if (j < 0 || j >= items.length) return;
    const next = [...items];
    [next[i], next[j]] = [next[j], next[i]];
    onChange(next);
    focusLater(j, dir < 0 ? "up" : "down");
  }

  return (
    <div className="bd-items">
      {items.length > 0 && (
        <ol className="bd-item-list" ref={list}>
          {items.map((v, i) => {
            const n = i + 1;
            return (
              <li className="bd-item" key={i} data-row={i}>
                <span className="bd-item-n" aria-hidden="true">{n}</span>
                <textarea
                  rows={2}
                  value={v}
                  aria-label={`${noun[0].toUpperCase() + noun.slice(1)} ${n}`}
                  placeholder={i === 0 ? placeholder : undefined}
                  onChange={(e) => edit(i, e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      insertAfter(i);
                    } else if (e.key === "Backspace" && v === "" && items.length > 1) {
                      e.preventDefault();
                      remove(i);
                    }
                  }}
                />
                <span className="bd-item-acts">
                  <button
                    type="button"
                    className="bd-icon"
                    data-act="up"
                    onClick={() => move(i, -1)}
                    disabled={i === 0}
                    aria-label={`Move ${noun} ${n} up`}
                  >
                    <IconChevronUp />
                  </button>
                  <button
                    type="button"
                    className="bd-icon"
                    data-act="down"
                    onClick={() => move(i, 1)}
                    disabled={i === items.length - 1}
                    aria-label={`Move ${noun} ${n} down`}
                  >
                    <IconChevronDown />
                  </button>
                  <button
                    type="button"
                    className="bd-icon danger"
                    onClick={() => remove(i)}
                    aria-label={`Delete ${noun} ${n}`}
                  >
                    <IconTrash />
                  </button>
                </span>
              </li>
            );
          })}
        </ol>
      )}
      <button type="button" className="bd-add slim" onClick={() => insertAfter(items.length - 1)}>
        <IconPlus /> {addLabel}
      </button>
    </div>
  );
}
