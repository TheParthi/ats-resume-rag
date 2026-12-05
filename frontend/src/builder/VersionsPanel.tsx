// Saved versions (original, optimized, edited, exported) with Restore.
// Restoring replaces what is on the page as one undoable step; no version is deleted.
import { useSyncExternalStore } from "react";
import { getSpec } from "./templateSpecs";
import { listVersions, subscribeVersions, VERSION_LABEL, type SavedVersion } from "./versions";
import { IconRestore } from "./icons";

const VERSION_HINT = {
  original: "As it came from your upload. Never overwritten.",
  optimized: "After the changes you accepted in Optimize.",
  edited: "Your latest edits in the builder.",
  exported: "What you last downloaded.",
} as const;

function when(iso: string) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function VersionsPanel({
  onRestore,
  isCurrent,
}: {
  onRestore: (v: SavedVersion) => void;
  isCurrent: (v: SavedVersion) => boolean;
}) {
  const versions = useSyncExternalStore(subscribeVersions, listVersions, () => []);
  if (!versions.length) {
    return (
      <p className="bd-empty">
        No saved versions yet. Your original appears here when you open an uploaded resume in the builder, and an
        exported copy each time you download.
      </p>
    );
  }
  return (
    <ul className="bd-versions">
      {versions.map((v) => {
        const current = isCurrent(v);
        return (
          <li key={v.kind} className="bd-version">
            <div className="bd-version-text">
              <strong>
                {VERSION_LABEL[v.kind]}
                {v.note ? ` (${v.note})` : ""}
                {current && <span className="bd-tag">On the page</span>}
              </strong>
              <span>{VERSION_HINT[v.kind]}</span>
              <small>
                {when(v.at)} · {getSpec(v.templateId).name} · {v.resume.name || "No name"}
              </small>
            </div>
            <button
              type="button"
              className="bd-btn"
              onClick={() => onRestore(v)}
              disabled={current}
              aria-label={`Restore the ${VERSION_LABEL[v.kind].toLowerCase()} version`}
            >
              <IconRestore /> Restore
            </button>
          </li>
        );
      })}
    </ul>
  );
}
