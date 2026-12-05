// Pre-download checks, measured in the browser on the laid-out A4 sheet (794 x 1123 CSS px).
//
// The on-screen sheet and the printed one are the same markup with the same CSS variables, so
// its geometry predicts the PDF. Page breaks are simulated: every printed page repeats the
// sheet's top and bottom margin (box-decoration-break: clone in resume.css). This is an
// estimate; "Check my PDF" (server verify) and scripts/template-export-test.mjs check real PDFs.
import { PAGE_H, PAGE_W } from "./Paper";

export type CheckStatus = "pass" | "warn" | "fail" | "info";

export interface PrintCheck {
  id: string;
  label: string;
  status: CheckStatus;
  detail: string;
  items?: string[];
}

interface Box {
  el: Element;
  top: number;
  bottom: number;
  left: number;
  right: number;
}

const snip = (t: string | null | undefined, n = 60) => {
  const s = (t ?? "").replace(/\s+/g, " ").trim();
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
};

export function runPrintChecks(
  root: HTMLElement,
  opts: { pageTarget: number; hiddenLabels: string[]; fitOverflow: boolean },
): PrintCheck[] {
  const checks: PrintCheck[] = [];
  const rr = root.getBoundingClientRect();
  // The preview is scaled with a CSS transform; convert to unscaled sheet pixels.
  const scale = root.offsetWidth ? rr.width / root.offsetWidth : 1;
  const box = (el: Element): Box => {
    const r = el.getBoundingClientRect();
    return {
      el,
      top: (r.top - rr.top) / scale,
      bottom: (r.bottom - rr.top) / scale,
      left: (r.left - rr.left) / scale,
      right: (r.right - rr.left) / scale,
    };
  };

  const cs = getComputedStyle(root);
  let padTop = parseFloat(cs.paddingTop) || 0;
  let padBottom = parseFloat(cs.paddingBottom) || 0;
  // Sidebar layouts put the margin on the columns instead of the sheet.
  if (!padTop) {
    const col = root.querySelector<HTMLElement>(".r-main");
    padTop = col ? parseFloat(getComputedStyle(col).paddingTop) || 0 : 0;
    padBottom = 0; // print CSS removes the columns' bottom padding
  }
  const usable = PAGE_H - padTop - padBottom;
  const pageOf = (y: number) => Math.max(0, Math.floor((y - padTop) / usable));

  // Everything that draws text.
  const all = [...root.querySelectorAll<HTMLElement>("*")];
  const textEls = all.filter((e) =>
    [...e.childNodes].some((n) => n.nodeType === Node.TEXT_NODE && (n.textContent ?? "").trim()),
  );
  const contentBottom = textEls.reduce((m, e) => Math.max(m, box(e).bottom), 0);
  const pages = Math.max(1, pageOf(Math.max(contentBottom - 1, padTop)) + 1);

  // 1. Length against the page target. Nothing is ever cut: extra content prints on more pages.
  if (pages > opts.pageTarget || opts.fitOverflow) {
    checks.push({
      id: "length",
      label: "Fits the page target",
      status: "fail",
      detail: `The content needs ${pages} page${pages > 1 ? "s" : ""}, the target is ${opts.pageTarget}. Nothing is cut off: the PDF will have ${pages} pages. Trim text, hide a section, or allow 2 pages.`,
    });
  } else {
    checks.push({
      id: "length",
      label: "Fits the page target",
      status: "pass",
      detail: `Prints on ${pages} page${pages > 1 ? "s" : ""} (target ${opts.pageTarget}).`,
    });
  }

  // 2. Blank trailing page: only the bottom margin would spill onto a new page.
  const endWithMargin = contentBottom + padBottom;
  const spill = endWithMargin > padTop + pages * usable + padBottom + 1;
  checks.push(
    spill
      ? {
          id: "blank",
          label: "No blank last page",
          status: "warn",
          detail: "The text ends right at the bottom of the page, so the bottom margin may push an empty page into the PDF. Trim a line or two.",
        }
      : { id: "blank", label: "No blank last page", status: "pass", detail: "The last page has content." },
  );

  // 3. A heading left alone at the bottom of a page.
  const lonely: string[] = [];
  if (pages > 1) {
    for (const h of root.querySelectorAll<HTMLElement>(".r-sec-title, .r-exp-head")) {
      const hb = box(h);
      const next = h.nextElementSibling ?? h.parentElement?.nextElementSibling;
      if (!next) continue;
      const first = next.querySelector("li, p, span, div") ?? next;
      if (pageOf(hb.top) < pageOf(box(first).bottom - 2)) lonely.push(snip(h.textContent, 40));
    }
  }
  checks.push(
    lonely.length
      ? {
          id: "headings",
          label: "Headings stay with their content",
          status: "info",
          detail: `${lonely.length} heading${lonely.length > 1 ? "s land" : " lands"} at a page break. The print rules (break-after: avoid) carry ${lonely.length > 1 ? "them" : "it"} to the next page with the content, which leaves a little white space above.`,
          items: lonely,
        }
      : { id: "headings", label: "Headings stay with their content", status: "pass", detail: "No heading sits alone at the bottom of a page." },
  );

  // 4. Text overflowing its box (long URLs, names, company names that do not wrap).
  const over: string[] = [];
  for (const e of all) {
    if (!e.clientWidth) continue;
    const b = box(e);
    if (e.scrollWidth > e.clientWidth + 1 || b.right > PAGE_W + 0.5) over.push(snip(e.textContent, 50));
  }
  checks.push(
    over.length
      ? { id: "overflow", label: "No text runs out of its box", status: "fail", detail: "Some text is wider than its space and may be cut in the PDF.", items: [...new Set(over)].slice(0, 6) }
      : { id: "overflow", label: "No text runs out of its box", status: "pass", detail: "Every line wraps inside the page." },
  );

  // 5. Overlapping blocks: siblings in normal flow whose boxes cross.
  const overlaps: string[] = [];
  for (const parent of [root, ...all]) {
    const kids = [...parent.children].filter((k) => {
      const s = getComputedStyle(k);
      return s.position !== "absolute" && s.position !== "fixed" && s.display !== "none" && s.display !== "inline";
    });
    for (let i = 0; i < kids.length; i++) {
      const a = box(kids[i]);
      if (a.bottom - a.top < 1) continue;
      for (let j = i + 1; j < kids.length; j++) {
        const b = box(kids[j]);
        const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        if (h > 2 && w > 2) overlaps.push(`${snip(kids[i].textContent, 28)} / ${snip(kids[j].textContent, 28)}`);
      }
    }
  }
  checks.push(
    overlaps.length
      ? { id: "overlap", label: "Nothing overlaps", status: "fail", detail: "Some blocks are drawn on top of each other.", items: overlaps.slice(0, 6) }
      : { id: "overlap", label: "Nothing overlaps", status: "pass", detail: "Every block has its own space." },
  );

  // 6. Smallest printed text.
  let minPx = Infinity;
  for (const e of textEls) minPx = Math.min(minPx, parseFloat(getComputedStyle(e).fontSize) || Infinity);
  if (Number.isFinite(minPx)) {
    const pt = minPx * 0.75;
    checks.push({
      id: "size",
      label: "Text is large enough",
      status: pt < 7.5 ? "fail" : pt < 8.5 ? "warn" : "pass",
      detail: `Smallest text prints at ${pt.toFixed(1)} pt${pt < 8.5 ? ". Under about 8.5 pt is hard to read" : ""}.`,
    });
  }

  // 7. Hidden sections are left out on purpose, never silently.
  if (opts.hiddenLabels.length) {
    checks.push({
      id: "hidden",
      label: "Hidden sections",
      status: "info",
      detail: "These stay in the editor but are not in the download. Show them in Template & layout to include them.",
      items: opts.hiddenLabels,
    });
  }
  return checks;
}
