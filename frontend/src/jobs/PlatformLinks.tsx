// "Open this search on …" — top platforms always visible, the rest behind a
// "More" toggle. Builders live in platforms.ts.
import { useId, useState } from "react";
import { buildPlatformLinks, type PlatformContext, type PlatformLink } from "./platforms";

export default function PlatformLinks({
  ctx,
  label = "Open this search on",
}: {
  ctx: PlatformContext;
  /** Lead-in text before the links */
  label?: string;
}) {
  const [more, setMore] = useState(false);
  const moreId = useId();
  const links = buildPlatformLinks(ctx);
  if (links.length === 0) return null;
  const top = links.filter((l) => l.group === "top");
  const rest = links.filter((l) => l.group === "more");
  const applied = [
    ctx.city || ctx.country,
    ctx.levels.length ? ctx.levels.join("/") : null,
    ctx.modes.length ? ctx.modes.join("/") : null,
  ].filter(Boolean);

  return (
    <div className="jb-elsewhere">
      <span className="jb-elsewhere-label">
        {label}
        <span className="jb-elsewhere-sub">
          {applied.length ? ` (with ${applied.join(" · ")} where supported)` : " (live results, new tab)"}
        </span>
      </span>
      <div className="jb-elsewhere-links">
        {top.map((l) => (
          <PlatformA key={l.name} link={l} />
        ))}
        {rest.length > 0 && (
          <button
            type="button"
            className="jb-elsewhere-more"
            aria-expanded={more}
            aria-controls={moreId}
            onClick={() => setMore((v) => !v)}
          >
            {more ? "Less" : `More (${rest.length})`}
          </button>
        )}
      </div>
      <div id={moreId} className="jb-elsewhere-links jb-elsewhere-rest" hidden={!more}>
        {rest.map((l) => (
          <PlatformA key={l.name} link={l} />
        ))}
      </div>
    </div>
  );
}

function PlatformA({ link }: { link: PlatformLink }) {
  return (
    <a
      href={link.url}
      target="_blank"
      rel="noopener noreferrer"
      className={"jb-elsewhere-link" + (link.featured ? " featured" : "")}
      title={link.hint ? `${link.name} — ${link.hint}` : undefined}
      aria-label={`Open this search on ${link.name} (opens in a new tab)`}
    >
      {link.name} ↗
    </a>
  );
}
