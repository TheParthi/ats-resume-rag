// Applying accepted optimisation changes to the base resume, and showing them as word diffs.
import type { Change, StructuredResume } from "../journeyApi";

type Node = Record<string, unknown> | unknown[];

/** Splits "experience.0.bullets.2" or "custom:projects.items.1" into a container + final key. */
function locate(root: StructuredResume, path: string): { parent: Node; key: string | number } | null {
  const parts = path.split(".");
  let node: unknown = root;
  for (let i = 0; i < parts.length - 1; i++) {
    const p = parts[i];
    if (i === 0 && p.startsWith("custom:")) {
      const id = p.slice(7);
      node = root.customSections.find((c) => c.id === id || c.title.toLowerCase() === id.toLowerCase());
    } else if (Array.isArray(node)) {
      node = node[Number(p)];
    } else if (node && typeof node === "object") {
      node = (node as Record<string, unknown>)[p];
    } else {
      return null;
    }
    if (node === undefined || node === null) return null;
  }
  const last = parts[parts.length - 1];
  if (Array.isArray(node)) return { parent: node, key: Number(last) };
  if (node && typeof node === "object") return { parent: node as Record<string, unknown>, key: last };
  return null;
}

function parseValue(v: unknown): unknown {
  if (typeof v !== "string") return v;
  const t = v.trim();
  if ((t.startsWith("[") && t.endsWith("]")) || (t.startsWith("{") && t.endsWith("}"))) {
    try {
      return JSON.parse(t);
    } catch {
      return v;
    }
  }
  return v;
}

const opOf = (c: Change): "set" | "order" | "append" | "remove" =>
  c.op ?? (c.kind === "remove" ? "remove" : c.kind === "skills_order" ? "order" : "set");
const valueOf = (c: Change): unknown => (c.value !== undefined && c.value !== null ? c.value : parseValue(c.after));

/** The base resume with only the accepted changes applied, in the server's order:
    every "order" op, then "set", then "append" (backend optimize.apply_changes). Paths that
    don't resolve are skipped and reported, never guessed. */
export function applyChanges(base: StructuredResume, changes: Change[], accepted: Set<string>): { resume: StructuredResume; skipped: string[] } {
  const out = structuredClone(base);
  const skipped: string[] = [];
  const chosen = changes.filter((c) => c.status === "proposed" && accepted.has(c.id));
  const of = (op: string) => chosen.filter((c) => opOf(c) === op);
  for (const c of of("order")) {
    const at = locate(out, c.path);
    const list = at ? (at.parent as Record<string | number, unknown>)[at.key] : undefined;
    if (!at || !Array.isArray(list)) {
      skipped.push(c.id);
      continue;
    }
    // Same rule as the server: the listed indexes first, then anything the order left out.
    let next: unknown[] | null = null;
    if (Array.isArray(c.order) && c.order.length) {
      const idx = c.order.filter((i) => Number.isInteger(i) && i >= 0 && i < list.length);
      next = [...idx.map((i) => list[i]), ...list.filter((_, i) => !idx.includes(i))];
    } else {
      const v = valueOf(c);
      if (Array.isArray(v)) next = v;
    }
    if (!next) skipped.push(c.id);
    else (at.parent as Record<string | number, unknown>)[at.key] = next;
  }
  for (const c of of("set")) {
    const at = locate(out, c.path);
    if (!at) skipped.push(c.id);
    else (at.parent as Record<string | number, unknown>)[at.key] = valueOf(c);
  }
  for (const c of of("append")) {
    const at = locate(out, c.path);
    const list = at ? (at.parent as Record<string | number, unknown>)[at.key] : undefined;
    if (!at || !Array.isArray(list)) skipped.push(c.id);
    else if (!list.some((x) => JSON.stringify(x) === JSON.stringify(valueOf(c)))) list.push(valueOf(c));
  }
  // Removals last, from the end, so earlier indexes stay valid.
  for (const c of of("remove").sort((a, b) => Number(b.path.split(".").pop()) - Number(a.path.split(".").pop()))) {
    const at = locate(out, c.path);
    if (!at || !Array.isArray(at.parent) || typeof at.key !== "number") skipped.push(c.id);
    else at.parent.splice(at.key, 1);
  }
  return { resume: out, skipped };
}

/** A change's value as readable text (orders become "A, B, C"). */
export function asText(v: unknown): string {
  const p = parseValue(v);
  if (p === null || p === undefined) return "";
  if (Array.isArray(p)) return p.map((x) => (typeof x === "object" && x && "name" in x ? String((x as { name: unknown }).name) : String(x))).join(", ");
  return String(p);
}

export type DiffPart = { t: "same" | "add" | "del"; s: string };

/** Word-level diff (longest common subsequence). Whitespace is kept with the word before it. */
export function wordDiff(a: string, b: string): DiffPart[] {
  const A = a.match(/\S+\s*/g) ?? [];
  const B = b.match(/\S+\s*/g) ?? [];
  const n = A.length;
  const m = B.length;
  if (n * m > 250_000) return [{ t: "del", s: a }, { t: "add", s: b }];
  const key = (w: string) => w.trim().toLowerCase();
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--) dp[i][j] = key(A[i]) === key(B[j]) ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out: DiffPart[] = [];
  const push = (t: DiffPart["t"], s: string) => {
    const last = out[out.length - 1];
    if (last && last.t === t) last.s += s;
    else out.push({ t, s });
  };
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (key(A[i]) === key(B[j])) {
      push("same", B[j]);
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) push("del", A[i++]);
    else push("add", B[j++]);
  }
  while (i < n) push("del", A[i++]);
  while (j < m) push("add", B[j++]);
  return out;
}
