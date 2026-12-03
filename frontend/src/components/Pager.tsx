import type { RefObject } from "react";

/** Page buttons: 1 … 4 [5] 6 … 12. Moves back to the top of the list on change. */
export default function Pager({
  page,
  pages,
  onChange,
  top,
  label,
}: {
  page: number;
  pages: number;
  onChange: (p: number) => void;
  top: RefObject<HTMLElement | null>;
  label: string;
}) {
  if (pages <= 1) return null;
  const go = (p: number) => {
    onChange(p);
    top.current?.scrollIntoView({ block: "start", behavior: "instant" });
  };
  const nums = [...new Set([1, page - 1, page, page + 1, pages])].filter((n) => n >= 1 && n <= pages);
  return (
    <nav className="pager" aria-label={label}>
      <button type="button" onClick={() => go(page - 1)} disabled={page === 1} aria-label="Previous page">
        ←
      </button>
      {nums.map((n, i) => (
        <span key={n} className="pager-slot">
          {i > 0 && n - nums[i - 1] > 1 && <span className="pager-gap">…</span>}
          <button
            type="button"
            className={n === page ? "on" : ""}
            aria-current={n === page ? "page" : undefined}
            aria-label={`Page ${n}`}
            onClick={() => go(n)}
          >
            {n}
          </button>
        </span>
      ))}
      <button type="button" onClick={() => go(page + 1)} disabled={page === pages} aria-label="Next page">
        →
      </button>
    </nav>
  );
}
