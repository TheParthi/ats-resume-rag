import { useEffect, useState } from "react";
import { getStories, type StoriesResult, type Story } from "../api";
import "./stories.css";

/**
 * Career Stories — a daily COMMUNITY job-market feed (Reddit, Hacker News and
 * dev.to) plus a resume "tip of the day". The backend builds the feed once per
 * UTC day and never repeats a post within 14 days, so we just fetch on mount.
 * Every card credits its source and author. Never crashes when the feed is
 * empty: the tip still shows, with a friendly message.
 */

// The three source families, in tab order. A story's `source` is either the
// family itself ("Hacker News", "dev.to") or "Reddit · r/<sub>".
const FAMILIES = ["Reddit", "Hacker News", "dev.to"] as const;
type Family = (typeof FAMILIES)[number];
type Filter = "All" | Family;

const FAMILY_URLS: Record<Family, string> = {
  Reddit: "https://www.reddit.com",
  "Hacker News": "https://news.ycombinator.com",
  "dev.to": "https://dev.to",
};

const BADGE_CLASS: Record<Family, string> = {
  Reddit: "st-badge-reddit",
  "Hacker News": "st-badge-hn",
  "dev.to": "st-badge-devto",
};

function familyOf(story: Story): Family | null {
  const head = (story.source ?? "").split(" ·")[0].trim();
  return (FAMILIES as readonly string[]).includes(head) ? (head as Family) : null;
}

/** "2026-11-30" -> "Nov 30" (read as a UTC date so it never shifts a day). */
function shortDate(iso: string): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return "";
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
}

export default function Stories() {
  const [data, setData] = useState<StoriesResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("All");

  useEffect(() => {
    // Initial state is already loading=true / error=null and this runs once on mount.
    let alive = true;
    getStories()
      .then((res) => {
        if (alive) setData(res);
      })
      .catch((err: unknown) => {
        if (alive) setError(err instanceof Error ? err.message : "Failed to load");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  const tip = data?.tip_of_the_day ?? "";
  const stories = data?.stories ?? [];
  // "Unavailable" when the request failed, the backend reported an error (all
  // sources down), or no stories came back. The tip still shows in every case.
  const unavailable = !loading && (error !== null || !!data?.error || stories.length === 0);

  // Only offer tabs for sources that actually have items today.
  const counts = new Map<Family, number>();
  for (const s of stories) {
    const f = familyOf(s);
    if (f) counts.set(f, (counts.get(f) ?? 0) + 1);
  }
  const tabs = FAMILIES.filter((f) => (counts.get(f) ?? 0) > 0);
  // If the chosen filter has no items (e.g. after a refresh), fall back to All.
  const active: Filter = filter !== "All" && !tabs.includes(filter) ? "All" : filter;
  const visible = active === "All" ? stories : stories.filter((s) => familyOf(s) === active);

  const updated = data ? shortDate(data.updated_for) : "";

  return (
    <section className="st-wrap" aria-label="Community job-market feed">
      {tip && (
        <div className="st-tip" role="note">
          <span className="st-tip-label">Tip of the day</span>
          <p className="st-tip-text">{tip}</p>
        </div>
      )}

      <div className="st-bar">
        <p className="st-kicker">
          Today&apos;s community job-market feed
          {updated && <span className="st-kicker-date"> · {updated}</span>}
        </p>

        {!loading && !unavailable && tabs.length > 1 && (
          <div className="st-tabs" role="group" aria-label="Filter posts by source">
            {(["All", ...tabs] as Filter[]).map((t) => (
              <button
                key={t}
                type="button"
                className={`st-tab${active === t ? " is-active" : ""}`}
                aria-pressed={active === t}
                onClick={() => setFilter(t)}
              >
                {t}
                <span className="st-tab-count">
                  {t === "All" ? stories.length : (counts.get(t) ?? 0)}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>

      {loading && (
        <div className="st-grid" aria-hidden="true">
          {[0, 1, 2].map((i) => (
            <article key={i} className="st-card st-skeleton">
              <div className="st-body">
                <div className="st-sk-line st-sk-badge" />
                <div className="st-sk-line" />
                <div className="st-sk-line st-sk-short" />
              </div>
            </article>
          ))}
        </div>
      )}

      {!loading && !unavailable && (
        <div className="st-grid">
          {visible.map((s) => (
            <StoryCard key={s.url} story={s} />
          ))}
        </div>
      )}

      {unavailable && (
        <p className="st-empty">
          Community posts are unavailable right now — check back tomorrow.
        </p>
      )}

      <p className="st-footer">
        Community posts from{" "}
        <a href={FAMILY_URLS.Reddit} target="_blank" rel="noopener noreferrer">
          Reddit
        </a>
        ,{" "}
        <a href={FAMILY_URLS["Hacker News"]} target="_blank" rel="noopener noreferrer">
          Hacker News
        </a>{" "}
        and{" "}
        <a href={FAMILY_URLS["dev.to"]} target="_blank" rel="noopener noreferrer">
          dev.to
        </a>{" "}
        · updated daily · never repeated for 14 days
      </p>
    </section>
  );
}

function StoryCard({ story }: { story: Story }) {
  // Only show a cover when there is one and it loads; otherwise a clean text card.
  const [imgOk, setImgOk] = useState(!!story.cover_image);
  const family = familyOf(story);
  const date = shortDate(story.published);
  const meta =
    story.meta ??
    (typeof story.reading_minutes === "number" ? `${story.reading_minutes} min read` : "");

  return (
    <article className={`st-card${imgOk && story.cover_image ? " has-cover" : ""}`}>
      {imgOk && story.cover_image && (
        <img
          className="st-cover"
          src={story.cover_image}
          alt=""
          loading="lazy"
          onError={() => setImgOk(false)}
        />
      )}

      <div className="st-body">
        <div className="st-top">
          {/* Source credit — a real link that sits above the stretched card link. */}
          <a
            className={`st-badge ${family ? BADGE_CLASS[family] : "st-badge-devto"}`}
            href={story.source_url || (family ? FAMILY_URLS[family] : story.url)}
            target="_blank"
            rel="noopener noreferrer"
          >
            {story.source}
          </a>
          {date && (
            <time className="st-date" dateTime={story.published}>
              {date}
            </time>
          )}
        </div>

        {/* The title is the primary link; CSS stretches it over the whole card. */}
        <h3 className="st-card-title">
          <a className="st-card-link" href={story.url} target="_blank" rel="noopener noreferrer">
            {story.title}
          </a>
        </h3>
        {story.description && <p className="st-desc">{story.description}</p>}

        <div className="st-meta">
          {/* A real, separate link that credits the author (sits above the card link). */}
          <a className="st-author" href={story.author_url} target="_blank" rel="noopener noreferrer">
            {story.author}
          </a>
          {meta && <span className="st-read">{meta}</span>}
        </div>
      </div>
    </article>
  );
}
