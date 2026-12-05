// Undo / redo for the builder.
//
// One history holds the whole builder state (resume + template). Every change is a step,
// except that quick successive edits to the SAME field (same `coalesce` key, each within
// COALESCE_MS of the last) merge into one step, so typing a sentence undoes in one go.
// Structural edits (add, delete, move, restore) pass no key and always make their own step.
import { useCallback, useMemo, useState } from "react";

export const HISTORY_CAP = 100;
const COALESCE_MS = 1000;

interface State<T> {
  past: T[];
  present: T;
  future: T[];
  lastKey: string | null;
  lastAt: number;
}

export interface History<T> {
  value: T;
  /** Apply a change. Give `coalesce` (e.g. "exp.2.role") for typing in one field. */
  set: (next: T | ((prev: T) => T), coalesce?: string) => void;
  undo: () => void;
  redo: () => void;
  canUndo: boolean;
  canRedo: boolean;
  /** Steps available to undo (for labels and tests). */
  undoDepth: number;
  redoDepth: number;
}

export function useHistory<T>(init: () => T, cap = HISTORY_CAP): History<T> {
  const [h, setH] = useState<State<T>>(() => ({ past: [], present: init(), future: [], lastKey: null, lastAt: 0 }));

  const set = useCallback(
    (next: T | ((prev: T) => T), coalesce?: string) =>
      setH((s) => {
        const value = typeof next === "function" ? (next as (p: T) => T)(s.present) : next;
        if (Object.is(value, s.present)) return s;
        const now = Date.now();
        if (coalesce && coalesce === s.lastKey && now - s.lastAt < COALESCE_MS) {
          return { ...s, present: value, future: [], lastAt: now };
        }
        const past = s.past.length >= cap ? [...s.past.slice(s.past.length - cap + 1), s.present] : [...s.past, s.present];
        return { past, present: value, future: [], lastKey: coalesce ?? null, lastAt: now };
      }),
    [cap],
  );

  const undo = useCallback(
    () =>
      setH((s) =>
        s.past.length
          ? {
              past: s.past.slice(0, -1),
              present: s.past[s.past.length - 1],
              future: [s.present, ...s.future],
              lastKey: null,
              lastAt: 0,
            }
          : s,
      ),
    [],
  );

  const redo = useCallback(
    () =>
      setH((s) =>
        s.future.length
          ? {
              past: [...s.past, s.present],
              present: s.future[0],
              future: s.future.slice(1),
              lastKey: null,
              lastAt: 0,
            }
          : s,
      ),
    [],
  );

  return useMemo(
    () => ({
      value: h.present,
      set,
      undo,
      redo,
      canUndo: h.past.length > 0,
      canRedo: h.future.length > 0,
      undoDepth: h.past.length,
      redoDepth: h.future.length,
    }),
    [h, set, undo, redo],
  );
}
