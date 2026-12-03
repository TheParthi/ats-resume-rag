import { useMemo, useState } from "react";

/** Splits a list into pages. Goes back to page 1 whenever `resetKey` changes
    (a new search, filter or sort). */
export function usePaged<T>(items: T[], size: number, resetKey: string) {
  const [state, setState] = useState({ key: resetKey, page: 1 });
  const pages = Math.max(1, Math.ceil(items.length / size));
  const page = state.key === resetKey ? Math.min(state.page, pages) : 1;
  const shown = useMemo(() => items.slice((page - 1) * size, page * size), [items, page, size]);
  return { shown, page, pages, setPage: (p: number) => setState({ key: resetKey, page: p }) };
}
