// One shared, in-memory cache in front of POST /jobs/recommend, used by the
// Jobs "Recommended for you" tab and the Dashboard teaser.
// - Same resume + location → the same promise, so two components (or React
//   StrictMode running an effect twice) never send two requests.
// - A good result is reused until the backend's next_refresh_at, capped at
//   30 minutes so a long-open tab still re-asks (the backend caches per day,
//   so that call is cheap). Failures are never cached.
import { recommend, type RecommendResult } from "../jobsApi";

const MAX_AGE_MS = 30 * 60_000;

interface Entry {
  promise: Promise<RecommendResult>;
  value: RecommendResult | null;
  expiresAt: number;
}

const cache = new Map<string, Entry>();

/** FNV-1a hash of the resume text — a short, stable cache key. */
export function textKey(text: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return `${(h >>> 0).toString(36)}-${text.length}`;
}

function keyOf(text: string, location: string | null): string {
  return `${textKey(text)}|${(location ?? "").trim().toLowerCase()}`;
}

function fresh(e: Entry): boolean {
  return Date.now() < e.expiresAt;
}

/** Recommendations for this resume (+ optional city). `refresh` forces a rebuild on the server. */
export function getRecommendations(
  text: string,
  location: string | null,
  refresh = false,
): Promise<RecommendResult> {
  const key = keyOf(text, location);
  const hit = cache.get(key);
  if (!refresh && hit && fresh(hit)) return hit.promise;

  const entry: Entry = {
    promise: recommend(text, location, refresh),
    value: null,
    expiresAt: Date.now() + MAX_AGE_MS,
  };
  cache.set(key, entry);
  entry.promise.then(
    (res) => {
      if (cache.get(key) !== entry) return;
      if (!res.ok) {
        cache.delete(key); // let "Retry" reach the server again
        return;
      }
      entry.value = res;
      const next = res.next_refresh_at ? Date.parse(res.next_refresh_at) : NaN;
      if (!Number.isNaN(next)) entry.expiresAt = Math.min(entry.expiresAt, next);
    },
    () => {
      if (cache.get(key) === entry) cache.delete(key);
    },
  );
  return entry.promise;
}

/** A finished, still-fresh result if we already have one (lets a remount render instantly). */
export function peekRecommendations(text: string, location: string | null): RecommendResult | null {
  const hit = cache.get(keyOf(text, location));
  return hit && hit.value && fresh(hit) ? hit.value : null;
}
