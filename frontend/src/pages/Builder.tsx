import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { claimPdfExport } from "../auth/AuthContext";
import { Link } from "react-router-dom";
import { ResumePreview } from "../builder/templates";
import { Paper, type FitMode, type FitResult } from "../builder/Paper";
import PrintSheet from "../builder/PrintSheet";
import {
  blankResume,
  sampleResume,
  normalizeResume,
  customKey,
  newSectionId,
  toStructured,
  BUILTIN_LABELS,
  SECTION_PRESETS,
  type BuiltinSection,
  type PageTarget,
  type ResumeData,
  type ResumeStyle,
  type TemplateId,
} from "../builder/model";
import {
  TEMPLATE_SPECS,
  CATEGORIES,
  DEFAULT_TEMPLATE_ID,
  getSpec,
  isTemplateId,
} from "../builder/templateSpecs";
import { Field } from "../components/studio/Field";
import { useMedia, prefersStill } from "../components/studio/useMedia";
import { useHistory } from "../builder/history";
import {
  DATA_KEY,
  TPL_KEY,
  LOAD_EVENT,
  listVersions,
  saveVersion,
  type BuilderLoadDetail,
  type SavedVersion,
} from "../builder/versions";
import { resolveDesign, designNotes, docxStyle } from "../builder/style";
import { atsResult, VERDICT_LABEL } from "../builder/atsResults";
import { runPrintChecks, type PrintCheck } from "../builder/pagination";
import { DesignPanel } from "../builder/DesignPanel";
import { ItemList } from "../builder/ItemList";
import { ScoresPanel } from "../builder/ScoresPanel";
import { ExportDialog, type ExportStage } from "../builder/ExportDialog";
import { VersionsPanel } from "../builder/VersionsPanel";
import { IconEyeOff, IconEyeOn, IconFileCheck, IconHistory, IconRedo, IconUndo } from "../builder/icons";
import { IconCheck, IconPen } from "../components/icons";
import {
  IconChevronDown,
  IconChevronLeft,
  IconChevronRight,
  IconChevronUp,
  IconDownload,
  IconEye,
  IconPlus,
  IconTrash,
  IconWarn,
} from "../components/studio/icons";
import "../builder/resume.css";
import "./builder-page.css";

const EASE = "cubic-bezier(0.16, 1, 0.3, 1)";

// Editor panels: template & layout, the design controls, the header details, then one panel per
// resume section. Versions is reached from the head, not the index.
const DESIGN = "design";
const STYLE = "style";
const BASICS = "basics";
const VERSIONS = "versions";

// --- localStorage helpers (all wrapped so private/blocked storage can't crash)
function loadData(): ResumeData {
  try {
    const raw = localStorage.getItem(DATA_KEY);
    // normalizeResume also moves an old flat skills list into a category.
    if (raw) return normalizeResume(JSON.parse(raw) as Partial<ResumeData>);
  } catch {
    /* ignore unreadable storage */
  }
  // First visit: start from the sample so the preview looks real right away.
  return sampleResume;
}
function loadTemplate(): TemplateId {
  try {
    const raw = localStorage.getItem(TPL_KEY);
    if (raw && isTemplateId(raw)) return raw;
  } catch {
    /* ignore */
  }
  return DEFAULT_TEMPLATE_ID;
}

/** Whether the last write to browser storage worked. Kept outside React so the save effect
    only talks to an external store. */
const saveStatus = (() => {
  let ok = true;
  const subs = new Set<() => void>();
  return {
    get: () => ok,
    set(next: boolean) {
      if (next === ok) return;
      ok = next;
      subs.forEach((f) => f());
    },
    subscribe(f: () => void) {
      subs.add(f);
      return () => {
        subs.delete(f);
      };
    },
  };
})();

const tabId = (key: string) => "bd-tab-" + key.replace(/[^a-z0-9-]/gi, "-");
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
/** Same written content (design choices and hidden flags aside). */
const sameAs = (a: ResumeData, b: ResumeData) => {
  const strip = ({ style: _s, hidden: _h, ...rest }: ResumeData) => rest;
  return JSON.stringify(strip(a)) === JSON.stringify(strip(b));
};
const parseSkills = (text: string) =>
  text
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
const swap = <T,>(xs: T[], i: number, j: number): T[] => {
  if (j < 0 || j >= xs.length) return xs;
  const next = [...xs];
  [next[i], next[j]] = [next[j], next[i]];
  return next;
};
const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const MOD = isMac ? "Cmd" : "Ctrl";

interface Doc {
  data: ResumeData;
  templateId: TemplateId;
}

export default function Builder() {
  // One undo history holds the resume and the template together (builder/history.ts).
  const hist = useHistory<Doc>(() => ({ data: loadData(), templateId: loadTemplate() }));
  const { data, templateId } = hist.value;
  const histSet = hist.set;
  const setData = (next: ResumeData | ((d: ResumeData) => ResumeData), coalesce?: string) =>
    histSet((s) => {
      const d = typeof next === "function" ? next(s.data) : next;
      return d === s.data ? s : { ...s, data: d };
    }, coalesce);
  const setTemplateId = (id: TemplateId) => histSet((s) => (s.templateId === id ? s : { ...s, templateId: id }));

  const [fit, setFit] = useState<FitMode>("page");
  const [fitInfo, setFitInfo] = useState<FitResult | null>(null);
  // Each skill category keeps its own text buffer so commas/spaces can be typed freely while the
  // parsed items stay clean. A buffer is only shown while it still parses to the saved items, so
  // undo, redo and restore always show the real data.
  const [skillText, setSkillText] = useState<string[]>([]);

  // Download step
  const [exportOpen, setExportOpen] = useState(false);
  const [exportStage, setExportStage] = useState<ExportStage>("checks");
  const [checks, setChecks] = useState<PrintCheck[]>([]);
  const [printed, setPrinted] = useState(false);

  // Studio chrome
  const [active, setActive] = useState<string>(BASICS);
  const [view, setView] = useState<"edit" | "preview">("edit");
  const [confirm, setConfirm] = useState<null | "sample" | "clear">(null);
  const saved = useSyncExternalStore(saveStatus.subscribe, saveStatus.get);
  const narrow = useMedia("(max-width: 899px)");
  const stripIndex = useMedia("(max-width: 1359px)");
  const root = useRef<HTMLDivElement>(null);
  const panelHead = useRef<HTMLHeadingElement>(null);
  const focusPanel = useRef(false);
  const sheetWrap = useRef<HTMLDivElement>(null);
  const lastTpl = useRef(templateId);

  // Persist on every change.
  useEffect(() => {
    let ok = true;
    try {
      localStorage.setItem(DATA_KEY, JSON.stringify(data));
    } catch {
      ok = false;
    }
    saveStatus.set(ok);
  }, [data]);
  useEffect(() => {
    try {
      localStorage.setItem(TPL_KEY, templateId);
    } catch {
      /* ignore */
    }
  }, [templateId]);

  // The journey (or anything else) can open a resume here while the builder is mounted:
  // versions.loadIntoBuilder() fires this event. It lands as one undoable step.
  useEffect(() => {
    const onLoad = (e: Event) => {
      const d = (e as CustomEvent<BuilderLoadDetail>).detail;
      if (!d?.resume) return;
      histSet((s) => ({ data: d.resume, templateId: d.templateId ?? s.templateId }));
    };
    window.addEventListener(LOAD_EVENT, onLoad);
    return () => window.removeEventListener(LOAD_EVENT, onLoad);
  }, [histSet]);

  // Undo / redo from the keyboard, anywhere in the builder (also inside text fields, so the
  // builder's history wins over the browser's per-field undo).
  const { undo, redo } = hist;
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "z" && !e.shiftKey) {
        e.preventDefault();
        undo();
      } else if ((k === "z" && e.shiftKey) || k === "y") {
        e.preventDefault();
        redo();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [undo, redo]);

  // Keep an "edited" version of the user's own changes, 1.5 s after they stop.
  const edited = hist.undoDepth > 0;
  useEffect(() => {
    if (!edited) return;
    const t = setTimeout(() => {
      const same = listVersions().some((v) => v.templateId === templateId && JSON.stringify(normalizeResume(data)) === JSON.stringify(v.resume));
      if (!same) saveVersion("edited", data, templateId);
    }, 1500);
    return () => clearTimeout(t);
  }, [data, templateId, edited]);

  // Sticky parts of the studio sit just under the site's top bar, whatever its height.
  useEffect(() => {
    const nav = document.querySelector<HTMLElement>(".topnav");
    const el = root.current;
    if (!nav || !el) return;
    const sync = () => el.style.setProperty("--bd-nav", `${nav.offsetHeight}px`);
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(nav);
    return () => ro.disconnect();
  }, []);

  // A new template slides in from the side it was flipped towards.
  useLayoutEffect(() => {
    const prev = lastTpl.current;
    lastTpl.current = templateId;
    if (prev === templateId || prefersStill()) return;
    const order = TEMPLATE_SPECS.map((s) => s.id);
    const dir = order.indexOf(templateId) > order.indexOf(prev) ? 1 : -1;
    sheetWrap.current?.animate?.(
      [
        { transform: `translateX(${dir * 26}px)`, opacity: 0 },
        { transform: "none", opacity: 1 },
      ],
      { duration: 420, easing: EASE },
    );
  }, [templateId]);

  // --- field updaters -------------------------------------------------------
  /** Change one field. `coalesce` (a field path) merges fast typing into one undo step. */
  function set<K extends keyof ResumeData>(key: K, value: ResumeData[K], coalesce?: string) {
    setData((d) => ({ ...d, [key]: value }), coalesce);
  }

  // Skill categories
  function skillTextAt(i: number): string {
    const g = data.skillGroups[i];
    const t = skillText[i];
    return t !== undefined && JSON.stringify(parseSkills(t)) === JSON.stringify(g.items) ? t : g.items.join(", ");
  }
  function addSkillGroup() {
    set("skillGroups", [...data.skillGroups, { name: "", items: [] }]);
  }
  function renameSkillGroup(i: number, name: string) {
    set(
      "skillGroups",
      data.skillGroups.map((g, idx) => (idx === i ? { ...g, name } : g)),
      `skill.${i}.name`,
    );
  }
  function editSkillItems(i: number, text: string) {
    setSkillText((t) => {
      const next = [...t];
      next[i] = text;
      return next;
    });
    set(
      "skillGroups",
      data.skillGroups.map((g, idx) => (idx === i ? { ...g, items: parseSkills(text) } : g)),
      `skill.${i}.items`,
    );
  }
  function removeSkillGroup(i: number) {
    set(
      "skillGroups",
      data.skillGroups.filter((_, idx) => idx !== i),
    );
    setSkillText((t) => t.filter((_, idx) => idx !== i));
  }
  function moveSkillGroup(i: number, dir: -1 | 1) {
    set("skillGroups", swap(data.skillGroups, i, i + dir));
    setSkillText((t) => swap(t, i, i + dir));
  }

  // Links
  function addLink() {
    set("links", [...data.links, ""]);
  }
  function updateLink(i: number, value: string) {
    set(
      "links",
      data.links.map((l, idx) => (idx === i ? value : l)),
      `link.${i}`,
    );
  }
  function removeLink(i: number) {
    set(
      "links",
      data.links.filter((_, idx) => idx !== i),
    );
  }

  // Experience
  function addExp() {
    set("experience", [
      ...data.experience,
      { company: "", role: "", dates: "", bullets: [] },
    ]);
  }
  function updateExp(i: number, patch: Partial<ResumeData["experience"][number]>, coalesce?: string) {
    set(
      "experience",
      data.experience.map((e, idx) => (idx === i ? { ...e, ...patch } : e)),
      coalesce,
    );
  }
  function moveExp(i: number, dir: -1 | 1) {
    set("experience", swap(data.experience, i, i + dir));
    focusEntryButton("exp", i + dir, dir);
  }
  function removeExp(i: number) {
    set(
      "experience",
      data.experience.filter((_, idx) => idx !== i),
    );
  }

  // Education
  function addEdu() {
    set("education", [...data.education, { school: "", degree: "", year: "" }]);
  }
  function updateEdu(i: number, patch: Partial<ResumeData["education"][number]>, coalesce?: string) {
    set(
      "education",
      data.education.map((e, idx) => (idx === i ? { ...e, ...patch } : e)),
      coalesce,
    );
  }
  function moveEdu(i: number, dir: -1 | 1) {
    set("education", swap(data.education, i, i + dir));
    focusEntryButton("edu", i + dir, dir);
  }
  /** After a move, keep keyboard focus on the same control of the entry that moved. */
  function focusEntryButton(kind: string, i: number, dir: -1 | 1) {
    requestAnimationFrame(() => {
      const b = document.querySelector<HTMLButtonElement>(`[data-entry="${kind}-${i}"] button[data-act="${dir < 0 ? "up" : "down"}"]`);
      if (b && !b.disabled) b.focus();
      else document.querySelector<HTMLElement>(`[data-entry="${kind}-${i}"] h3`)?.focus();
    });
  }
  function removeEdu(i: number) {
    set(
      "education",
      data.education.filter((_, idx) => idx !== i),
    );
  }

  // --- toolbar actions ------------------------------------------------------
  // Both keep the design choices; only the written content is replaced (and can be undone).
  function loadSample() {
    setData((d) => ({ ...sampleResume, ...(d.style ? { style: d.style } : {}) }));
    setSkillText([]);
  }
  function clearAll() {
    setData((d) => ({ ...blankResume, ...(d.style ? { style: d.style } : {}) }));
    setSkillText([]);
  }
  // Both replace what is written, so they ask first unless nothing would be lost.
  function askSample() {
    if (sameAs(data, sampleResume) || sameAs(data, blankResume)) loadSample();
    else setConfirm("sample");
  }
  function askClear() {
    if (sameAs(data, blankResume)) return;
    if (sameAs(data, sampleResume)) clearAll();
    else setConfirm("clear");
  }
  function confirmNow() {
    if (confirm === "sample") loadSample();
    if (confirm === "clear") clearAll();
    setConfirm(null);
  }

  // --- layout: page target, section order, custom sections ----------------
  function setPageTarget(n: PageTarget) {
    set("pageTarget", n);
  }
  function moveSection(i: number, dir: -1 | 1) {
    const j = i + dir;
    const order = [...data.sectionOrder];
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    set("sectionOrder", order);
  }
  function addSection(title: string): string {
    const id = newSectionId();
    setData((d) => ({
      ...d,
      customSections: [...d.customSections, { id, title, items: [] }],
      sectionOrder: [...d.sectionOrder, customKey(id)],
    }));
    return id;
  }
  function removeSection(id: string) {
    setData((d) => {
      const next: ResumeData = {
        ...d,
        customSections: d.customSections.filter((c) => c.id !== id),
        sectionOrder: d.sectionOrder.filter((k) => k !== customKey(id)),
      };
      const hidden = (d.hidden ?? []).filter((k) => k !== customKey(id));
      if (hidden.length) next.hidden = hidden;
      else delete next.hidden;
      return next;
    });
  }
  function updateSection(id: string, patch: { title?: string; items?: string[] }, coalesce?: string) {
    set(
      "customSections",
      data.customSections.map((c) => (c.id === id ? { ...c, ...patch } : c)),
      coalesce,
    );
  }
  /** Show or hide a section on the page without deleting what is written in it. */
  function toggleHidden(key: string) {
    setData((d) => {
      const h = new Set(d.hidden ?? []);
      if (h.has(key)) h.delete(key);
      else h.add(key);
      const next: ResumeData = { ...d, hidden: d.sectionOrder.filter((k) => h.has(k)) };
      if (!next.hidden!.length) delete next.hidden;
      return next;
    });
  }
  const hiddenSet = new Set(data.hidden ?? []);

  // Design choices (ResumeData.style). `undefined` resets a choice to the template's.
  function patchStyle(patch: Partial<Record<keyof ResumeStyle, unknown>>, coalesce?: string) {
    setData((d) => {
      const st: Record<string, unknown> = { ...(d.style ?? {}) };
      for (const [k, v] of Object.entries(patch)) {
        if (v === undefined) delete st[k];
        else st[k] = v;
      }
      const next: ResumeData = { ...d, style: st as ResumeStyle };
      if (!Object.keys(st).length) delete next.style;
      return next;
    }, coalesce);
  }
  function sectionLabel(key: string): string {
    if (key.startsWith("custom:")) {
      const c = data.customSections.find((s) => customKey(s.id) === key);
      return c?.title.trim() || "Untitled section";
    }
    return BUILTIN_LABELS[key as BuiltinSection] ?? key;
  }

  const fileBase = data.name.trim() ? `${data.name.trim()} - Resume` : "Resume";

  /** Download opens the pre-download checklist first; it measures the laid-out page. */
  function openExport(stage: ExportStage = "checks") {
    const sheet = sheetWrap.current?.querySelector<HTMLElement>(".paper > .resume");
    const hiddenLabels = data.sectionOrder.filter((k) => hiddenSet.has(k)).map(sectionLabel);
    setChecks(
      sheet
        ? runPrintChecks(sheet, { pageTarget: data.pageTarget, hiddenLabels, fitOverflow: !!fitInfo?.overflow })
        : [{ id: "measure", label: "Page measured", status: "warn", detail: "The page could not be measured. Open the preview once and try again." }],
    );
    setExportStage(stage);
    setExportOpen(true);
  }

  async function downloadPdf() {
    // The allowance is checked and counted by the backend first; if it says no, its dialog explains why.
    if (!(await claimPdfExport())) return;
    setExportOpen(false);
    // The browser suggests the page title as the file name.
    const title = document.title;
    document.title = fileBase;
    // The resume only prints while this class is on (see resume.css). Ctrl+P on its own prints a
    // short note instead. This is a deterrent, not protection: a determined person can still save the page.
    document.body.classList.add("print-granted");
    window.addEventListener(
      "afterprint",
      () => {
        document.title = title;
        document.body.classList.remove("print-granted");
      },
      { once: true },
    );
    // let the dialog close before the print window freezes the page
    requestAnimationFrame(() => {
      window.print();
      saveVersion("exported", data, templateId, "PDF");
      setPrinted(true);
    });
  }

  function restoreVersion(v: SavedVersion) {
    histSet({ data: v.resume, templateId: v.templateId });
    setSkillText([]);
  }

  // --- studio navigation ----------------------------------------------------
  const index = [DESIGN, STYLE, BASICS, ...data.sectionOrder];
  const current = index.includes(active) || active === VERSIONS ? active : DESIGN;
  const at = index.indexOf(current);
  const prevKey = at > 0 ? index[at - 1] : null;
  const nextKey = at < index.length - 1 ? index[at + 1] : null;

  function label(key: string): string {
    if (key === DESIGN) return "Template & layout";
    if (key === STYLE) return "Design";
    if (key === BASICS) return "Basics";
    if (key === VERSIONS) return "Versions";
    return sectionLabel(key);
  }
  /** What is in a section, in a few words. `null` means it is still empty. */
  function meta(key: string): string | null {
    if (key === DESIGN) return getSpec(templateId).name;
    if (key === STYLE) return design.ats ? "ATS-friendly" : data.style ? "Design, customised" : "Design mode";
    if (hiddenSet.has(key)) return "Hidden";
    if (key === BASICS) {
      const n = [data.name, data.title, data.email, data.phone, data.location].filter((v) => v.trim()).length;
      return n ? `${n} of 5 filled` : null;
    }
    if (key === "summary") {
      const w = data.summary.trim().split(/\s+/).filter(Boolean).length;
      return w ? plural(w, "word", "words") : null;
    }
    if (key === "experience") return data.experience.length ? plural(data.experience.length, "role", "roles") : null;
    if (key === "skills") {
      const n = data.skillGroups.filter((g) => g.items.length).length;
      return n ? plural(n, "group", "groups") : null;
    }
    if (key === "education") return data.education.length ? plural(data.education.length, "entry", "entries") : null;
    const c = data.customSections.find((s) => customKey(s.id) === key);
    const n = c ? c.items.filter((t) => t.trim()).length : 0;
    return n ? plural(n, "item", "items") : null;
  }

  function go(key: string, moveFocus = false) {
    setActive(key);
    setView("edit");
    focusPanel.current = moveFocus;
  }
  // After a "Next"/"Previous" press, focus lands on the new panel's heading.
  useEffect(() => {
    if (!focusPanel.current) return;
    focusPanel.current = false;
    const h = panelHead.current;
    if (!h) return;
    h.focus({ preventScroll: true });
    const top = h.getBoundingClientRect().top;
    if (top < 120 || top > window.innerHeight * 0.6) {
      h.closest(".bd-editor")?.scrollIntoView({ behavior: prefersStill() ? "auto" : "smooth", block: "start" });
    }
  }, [current]);
  // Keep the chosen tab in view when the index is a sideways strip.
  const stripAt = useRef(current);
  useEffect(() => {
    // leave the strip at its start on first load; follow the chosen tab after that
    if (!stripIndex || stripAt.current === current) return;
    stripAt.current = current;
    const tab = document.getElementById(tabId(current));
    const strip = tab?.parentElement;
    if (!tab || !strip) return;
    strip.scrollTo({ left: tab.offsetLeft - (strip.clientWidth - tab.offsetWidth) / 2, behavior: prefersStill() ? "auto" : "smooth" });
  }, [current, stripIndex]);

  function onTabKey(e: KeyboardEvent<HTMLButtonElement>, i: number) {
    const n = index.length;
    let j = -1;
    if (e.key === "ArrowDown" || e.key === "ArrowRight") j = (i + 1) % n;
    else if (e.key === "ArrowUp" || e.key === "ArrowLeft") j = (i - 1 + n) % n;
    else if (e.key === "Home") j = 0;
    else if (e.key === "End") j = n - 1;
    if (j < 0) return;
    e.preventDefault();
    go(index[j]);
    requestAnimationFrame(() => document.getElementById(tabId(index[j]))?.focus());
  }

  function flipTemplate(dir: 1 | -1) {
    const i = TEMPLATE_SPECS.findIndex((s) => s.id === templateId);
    setTemplateId(TEMPLATE_SPECS[(i + dir + TEMPLATE_SPECS.length) % TEMPLATE_SPECS.length].id);
  }

  function show(v: "edit" | "preview") {
    setView(v);
    const top = root.current?.getBoundingClientRect().top ?? 0;
    if (top < 0) root.current?.scrollIntoView({ block: "start" });
  }

  const spec = getSpec(templateId);
  const design = resolveDesign(templateId, data.style);
  const notes = designNotes(design, data, fitInfo?.k ?? 1);
  const tested = atsResult(templateId);
  const structured = useMemo(() => toStructured(data), [data]);
  const pagesWord = `${data.pageTarget} page${data.pageTarget > 1 ? "s" : ""}`;
  const fitText = fitInfo
    ? fitInfo.overflow
      ? `Too long for ${pagesWord}. Trim some text.`
      : fitInfo.k < 0.995
        ? `Fitted to ${pagesWord} (${Math.round(fitInfo.k * 100)}% size)`
        : `Fits on ${fitInfo.pages} page${fitInfo.pages > 1 ? "s" : ""}`
    : null;
  const fitTone = fitInfo ? (fitInfo.overflow ? "warn" : fitInfo.k < 0.995 ? "shrunk" : "ok") : "ok";
  // On phones the page and the form take turns. The hidden page stays laid out (never
  // display:none) so its fit measurement, which the printed PDF uses, stays correct.
  const stageHidden = narrow && view === "edit";

  // --- panels ---------------------------------------------------------------
  function panelBody(key: string): ReactNode {
    if (key === VERSIONS) {
      return (
        <VersionsPanel
          onRestore={restoreVersion}
          isCurrent={(v) => v.templateId === templateId && JSON.stringify(v.resume) === JSON.stringify(normalizeResume(data))}
        />
      );
    }

    if (key === STYLE) {
      return <DesignPanel design={design} notes={notes} onPatch={patchStyle} />;
    }

    if (key === DESIGN) {
      return (
        <>
          <Field
            label="Template"
            hint={
              <>
                {tested
                  ? `${VERDICT_LABEL[tested.verdict]} in our PDF test: ${tested.columns === 1 ? "one column" : "two columns"}, ${tested.readingOrderOk ? "sections read in order" : "sections read out of order"}, ${tested.allTextFound ? "all text found" : "some text not found"}.`
                  : "Not tested yet."}{" "}
                <Link to="/templates">See all {TEMPLATE_SPECS.length} with previews</Link>
              </>
            }
          >
            {(id) => (
              <select id={id} className="bd-select" value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
                {CATEGORIES.map((cat) => (
                  <optgroup key={cat} label={cat}>
                    {TEMPLATE_SPECS.filter((s) => s.category === cat).map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            )}
          </Field>

          <div className="bd-group">
            <h3 className="bd-sub" id="bd-len">Resume length</h3>
            <div className="bd-seg" role="group" aria-labelledby="bd-len">
              {([1, 2] as PageTarget[]).map((n) => (
                <button
                  key={n}
                  type="button"
                  aria-pressed={data.pageTarget === n}
                  onClick={() => setPageTarget(n)}
                >
                  {n} page{n > 1 ? "s" : ""}
                </button>
              ))}
            </div>
            <p className="bd-field-hint">
              Text and spacing shrink slightly (never below 80%) to keep the resume within {pagesWord}.
            </p>
          </div>

          <div className="bd-group">
            <h3 className="bd-sub">Section order</h3>
            <ol className="bd-order">
              {data.sectionOrder.map((key, i) => {
                const isCustom = key.startsWith("custom:");
                const off = hiddenSet.has(key);
                return (
                  <li key={key} className={off ? "is-off" : undefined}>
                    <span className="bd-order-n">{i + 1}</span>
                    <span className="bd-order-name">{sectionLabel(key)}</span>
                    {off ? <span className="bd-tag">Hidden</span> : isCustom && <span className="bd-tag">Custom</span>}
                    <button
                      type="button"
                      className="bd-icon"
                      onClick={() => toggleHidden(key)}
                      aria-pressed={off}
                      aria-label={`${off ? "Show" : "Hide"} ${sectionLabel(key)} on the page`}
                      title={off ? "Show on the page" : "Hide from the page (keeps the text)"}
                    >
                      {off ? <IconEyeOff /> : <IconEyeOn />}
                    </button>
                    <button
                      type="button"
                      className="bd-icon"
                      onClick={() => moveSection(i, -1)}
                      disabled={i === 0}
                      aria-label={`Move ${sectionLabel(key)} up`}
                    >
                      <IconChevronUp />
                    </button>
                    <button
                      type="button"
                      className="bd-icon"
                      onClick={() => moveSection(i, 1)}
                      disabled={i === data.sectionOrder.length - 1}
                      aria-label={`Move ${sectionLabel(key)} down`}
                    >
                      <IconChevronDown />
                    </button>
                  </li>
                );
              })}
            </ol>
            <p className="bd-field-hint">The eye hides a section from the page and the download without deleting it.</p>
          </div>

          <div className="bd-group">
            <h3 className="bd-sub">Add a section</h3>
            <div className="bd-presets">
              {SECTION_PRESETS.filter(
                (p) => !data.customSections.some((c) => c.title.trim().toLowerCase() === p.toLowerCase()),
              ).map((p) => (
                <button key={p} type="button" className="bd-preset" onClick={() => go(customKey(addSection(p)))}>
                  <IconPlus width={15} height={15} /> {p}
                </button>
              ))}
              <button type="button" className="bd-preset" onClick={() => go(customKey(addSection("")))}>
                <IconPlus width={15} height={15} /> Your own
              </button>
            </div>
          </div>
        </>
      );
    }

    if (key === BASICS) {
      return (
        <>
          <Field label="Full name">
            {(id) => (
              <input id={id} type="text" value={data.name} onChange={(e) => set("name", e.target.value, "name")} placeholder="Alex Morgan" autoComplete="name" />
            )}
          </Field>
          <Field label="Professional title">
            {(id) => (
              <input id={id} type="text" value={data.title} onChange={(e) => set("title", e.target.value, "title")} placeholder="Senior Frontend Engineer" />
            )}
          </Field>
          <Field label="Email">
            {(id) => (
              <input id={id} type="email" value={data.email} onChange={(e) => set("email", e.target.value, "email")} placeholder="you@email.com" autoComplete="email" />
            )}
          </Field>
          <div className="bd-pair">
            <Field label="Phone">
              {(id) => (
                <input id={id} type="text" inputMode="tel" value={data.phone} onChange={(e) => set("phone", e.target.value, "phone")} placeholder="+1 (555) 123-4567" autoComplete="tel" />
              )}
            </Field>
            <Field label="Location">
              {(id) => (
                <input id={id} type="text" value={data.location} onChange={(e) => set("location", e.target.value, "location")} placeholder="San Francisco, CA" />
              )}
            </Field>
          </div>
          <div className="bd-group">
            <h3 className="bd-sub">Links</h3>
            {data.links.map((l, i) => (
              <div className="bd-row" key={i}>
                <input
                  type="text"
                  value={l}
                  onChange={(e) => updateLink(i, e.target.value)}
                  placeholder="linkedin.com/in/you"
                  aria-label={`Link ${i + 1}`}
                />
                <button type="button" className="bd-icon danger" onClick={() => removeLink(i)} aria-label={`Remove link ${i + 1}`}>
                  <IconTrash />
                </button>
              </div>
            ))}
            <button type="button" className="bd-add" onClick={addLink}>
              <IconPlus /> Add link
            </button>
          </div>
        </>
      );
    }

    if (key === "summary") {
      const words = data.summary.trim().split(/\s+/).filter(Boolean).length;
      return (
        <Field label="Profile" hint={words ? `${plural(words, "word", "words")}. Around 40 to 80 reads well.` : undefined}>
          {(id) => (
            <textarea
              id={id}
              rows={7}
              value={data.summary}
              onChange={(e) => set("summary", e.target.value, "summary")}
              placeholder="A short professional summary, 2 to 4 sentences."
            />
          )}
        </Field>
      );
    }

    if (key === "skills") {
      return (
        <>
          {data.skillGroups.length === 0 && (
            <p className="bd-empty">No skills yet. Add a category, then list the skills in it.</p>
          )}
          {data.skillGroups.map((g, i) => (
            <div className="bd-skill" key={i} data-entry={`skill-${i}`}>
              <input
                type="text"
                value={g.name}
                onChange={(e) => renameSkillGroup(i, e.target.value)}
                placeholder="Category"
                aria-label={`Skill category ${i + 1} name`}
              />
              <input
                type="text"
                value={skillTextAt(i)}
                onChange={(e) => editSkillItems(i, e.target.value)}
                placeholder="Python, SQL, TypeScript"
                aria-label={`Skills in category ${g.name || i + 1}`}
              />
              <span className="bd-skill-acts">
                <button
                  type="button"
                  className="bd-icon"
                  data-act="up"
                  onClick={() => moveSkillGroup(i, -1)}
                  disabled={i === 0}
                  aria-label={`Move category ${g.name || i + 1} up`}
                >
                  <IconChevronUp />
                </button>
                <button
                  type="button"
                  className="bd-icon"
                  data-act="down"
                  onClick={() => moveSkillGroup(i, 1)}
                  disabled={i === data.skillGroups.length - 1}
                  aria-label={`Move category ${g.name || i + 1} down`}
                >
                  <IconChevronDown />
                </button>
                <button
                  type="button"
                  className="bd-icon danger"
                  onClick={() => removeSkillGroup(i)}
                  aria-label={`Remove category ${g.name || i + 1}`}
                >
                  <IconTrash />
                </button>
              </span>
            </div>
          ))}
          <button type="button" className="bd-add" onClick={addSkillGroup}>
            <IconPlus /> Add category
          </button>
        </>
      );
    }

    if (key === "experience") {
      return (
        <>
          {data.experience.length === 0 && (
            <p className="bd-empty">No roles yet. Internships, part-time jobs and freelance work all count.</p>
          )}
          {data.experience.map((e, i) => (
            <article className="bd-entry" key={i} data-entry={`exp-${i}`}>
              <div className="bd-entry-head">
                <h3 tabIndex={-1}>
                  {e.role.trim() || "New role"}
                  {e.company.trim() && <span> at {e.company.trim()}</span>}
                </h3>
                <span className="bd-entry-acts">
                  <button type="button" className="bd-icon" data-act="up" onClick={() => moveExp(i, -1)} disabled={i === 0} aria-label={`Move experience ${i + 1} up`}>
                    <IconChevronUp />
                  </button>
                  <button
                    type="button"
                    className="bd-icon"
                    data-act="down"
                    onClick={() => moveExp(i, 1)}
                    disabled={i === data.experience.length - 1}
                    aria-label={`Move experience ${i + 1} down`}
                  >
                    <IconChevronDown />
                  </button>
                  <button type="button" className="bd-remove" onClick={() => removeExp(i)} aria-label={`Remove experience ${i + 1}`}>
                    <IconTrash width={16} height={16} /> <span className="bd-remove-word">Remove</span>
                  </button>
                </span>
              </div>
              <div className="bd-pair">
                <Field label="Role">
                  {(id) => (
                    <input id={id} type="text" value={e.role} onChange={(ev) => updateExp(i, { role: ev.target.value }, `exp.${i}.role`)} placeholder="Senior Frontend Engineer" />
                  )}
                </Field>
                <Field label="Company">
                  {(id) => (
                    <input id={id} type="text" value={e.company} onChange={(ev) => updateExp(i, { company: ev.target.value }, `exp.${i}.company`)} placeholder="Brightwave" />
                  )}
                </Field>
              </div>
              <Field label="Dates">
                {(id) => (
                  <input id={id} type="text" value={e.dates} onChange={(ev) => updateExp(i, { dates: ev.target.value }, `exp.${i}.dates`)} placeholder="2021 — Present" />
                )}
              </Field>
              <div className="bd-group">
                <h4 className="bd-sub">Highlights</h4>
                <ItemList
                  items={e.bullets}
                  onChange={(bullets, ck) => updateExp(i, { bullets }, ck)}
                  noun="highlight"
                  idPrefix={`exp.${i}.bullets`}
                  placeholder="Rebuilt the checkout flow, lifting conversion 18%."
                  addLabel="Add highlight"
                />
              </div>
            </article>
          ))}
          <button type="button" className="bd-add" onClick={addExp}>
            <IconPlus /> Add experience
          </button>
        </>
      );
    }

    if (key === "education") {
      return (
        <>
          {data.education.length === 0 && <p className="bd-empty">No education yet. Add your degree or course.</p>}
          {data.education.map((e, i) => (
            <article className="bd-entry" key={i} data-entry={`edu-${i}`}>
              <div className="bd-entry-head">
                <h3 tabIndex={-1}>{e.degree.trim() || "New entry"}</h3>
                <span className="bd-entry-acts">
                  <button type="button" className="bd-icon" data-act="up" onClick={() => moveEdu(i, -1)} disabled={i === 0} aria-label={`Move education ${i + 1} up`}>
                    <IconChevronUp />
                  </button>
                  <button
                    type="button"
                    className="bd-icon"
                    data-act="down"
                    onClick={() => moveEdu(i, 1)}
                    disabled={i === data.education.length - 1}
                    aria-label={`Move education ${i + 1} down`}
                  >
                    <IconChevronDown />
                  </button>
                  <button type="button" className="bd-remove" onClick={() => removeEdu(i)} aria-label={`Remove education ${i + 1}`}>
                    <IconTrash width={16} height={16} /> <span className="bd-remove-word">Remove</span>
                  </button>
                </span>
              </div>
              <Field label="Degree">
                {(id) => (
                  <input id={id} type="text" value={e.degree} onChange={(ev) => updateEdu(i, { degree: ev.target.value }, `edu.${i}.degree`)} placeholder="B.S. in Computer Science" />
                )}
              </Field>
              <div className="bd-pair">
                <Field label="School">
                  {(id) => (
                    <input id={id} type="text" value={e.school} onChange={(ev) => updateEdu(i, { school: ev.target.value }, `edu.${i}.school`)} placeholder="UC Berkeley" />
                  )}
                </Field>
                <Field label="Year">
                  {(id) => (
                    <input id={id} type="text" value={e.year} onChange={(ev) => updateEdu(i, { year: ev.target.value }, `edu.${i}.year`)} placeholder="2014 — 2018" />
                  )}
                </Field>
              </div>
            </article>
          ))}
          <button type="button" className="bd-add" onClick={addEdu}>
            <IconPlus /> Add education
          </button>
        </>
      );
    }

    // User-added sections: Achievements, Projects, Certifications, …
    const c = data.customSections.find((s) => customKey(s.id) === key);
    if (!c) return null;
    return (
      <>
        <Field label="Section heading" hint="Printed as the heading of this section.">
          {(id) => (
            <input id={id} type="text" value={c.title} onChange={(e) => updateSection(c.id, { title: e.target.value }, `custom.${c.id}.title`)} placeholder="e.g. Achievements" />
          )}
        </Field>
        <div className="bd-group">
          <h3 className="bd-sub">Items</h3>
          <ItemList
            items={c.items}
            onChange={(items, ck) => updateSection(c.id, { items }, ck)}
            noun="item"
            idPrefix={`custom.${c.id}.items`}
            placeholder="Won 1st place at HackSprint 2025 out of 120 teams."
            addLabel="Add item"
          />
        </div>
        <button
          type="button"
          className="bd-remove wide"
          onClick={() => {
            removeSection(c.id);
            go(prevKey ?? DESIGN);
          }}
        >
          <IconTrash width={16} height={16} /> Remove this section
        </button>
      </>
    );
  }

  const HINTS: Record<string, string> = {
    [DESIGN]: "Choose a design, set the length, and arrange, hide or add sections.",
    [STYLE]: "Type, colour and spacing. Every value starts at the template's own. ATS-friendly mode keeps the page safe for tracking systems.",
    [VERSIONS]: "Saved copies of this resume. Restore one to put it on the page; you can undo a restore.",
    [BASICS]: "The top of your resume. Recruiters and tracking systems look here first for how to reach you.",
    summary: "Two to four sentences on who you are and what you are good at.",
    skills: "Group your skills, for example Languages, Frameworks, Tools. Separate skills with commas. Grouped skills read faster for recruiters and ATS.",
    experience: "One highlight per line: Enter adds the next one. Lead with what you did and, where you can, a number.",
    education: "Your degree, school and years.",
  };
  const hint = HINTS[current] ?? "One item per line: Enter adds the next one. Each becomes a bullet on the page.";

  return (
    <div className="bd" ref={root} data-view={view}>
      <PrintSheet data={data} templateId={templateId} k={fitInfo?.k ?? 1} />

      {/* ------------------------------------------------------------ HEAD */}
      <header className="bd-head">
        <div className="bd-head-text">
          <h1 className="bd-title">
            <span className="ph-ln"><span>Resume builder</span></span>
          </h1>
          <p className={"bd-save" + (saved ? "" : " err")} role="status">
            {saved ? (
              <><IconCheck width={15} height={15} /> Saved in this browser as you type</>
            ) : (
              <><IconWarn width={15} height={15} /> This browser is not letting us save. Download a PDF before you leave.</>
            )}
          </p>
        </div>
        <div className="bd-head-actions">
          <div className="bd-hist" role="group" aria-label="Edit history">
            <button
              type="button"
              className="bd-icon"
              onClick={hist.undo}
              disabled={!hist.canUndo}
              aria-label={`Undo (${MOD}+Z)`}
              title={`Undo (${MOD}+Z)`}
            >
              <IconUndo />
            </button>
            <button
              type="button"
              className="bd-icon"
              onClick={hist.redo}
              disabled={!hist.canRedo}
              aria-label={`Redo (${MOD}+Shift+Z)`}
              title={`Redo (${MOD}+Shift+Z or ${MOD}+Y)`}
            >
              <IconRedo />
            </button>
            <button
              type="button"
              className={"bd-btn" + (current === VERSIONS ? " ink" : "")}
              onClick={() => go(VERSIONS, true)}
              aria-pressed={current === VERSIONS}
            >
              <IconHistory /> Versions
            </button>
          </div>
          {confirm ? (
            <div className="bd-confirm" role="group" aria-label="Confirm" onKeyDown={(e) => e.key === "Escape" && setConfirm(null)}>
              <span className="bd-confirm-q">
                {confirm === "sample" ? "Replace what you wrote with the sample?" : "Clear everything you wrote?"}
              </span>
              <button type="button" className={"bd-btn " + (confirm === "clear" ? "danger" : "ink")} onClick={confirmNow} autoFocus>
                {confirm === "sample" ? "Replace" : "Clear"}
              </button>
              <button type="button" className="bd-btn" onClick={() => setConfirm(null)}>
                Cancel
              </button>
            </div>
          ) : (
            <>
              <button type="button" className="bd-btn" onClick={askSample}>
                Load sample
              </button>
              <button type="button" className="bd-btn" onClick={askClear}>
                Clear
              </button>
            </>
          )}
          {printed && (
            <button type="button" className="bd-btn" onClick={() => openExport("verify")}>
              <IconFileCheck /> Check my PDF
            </button>
          )}
          <button type="button" className="bd-download bd-wide-only" onClick={() => openExport()}>
            <IconDownload /> Download
          </button>
        </div>
      </header>

      <div className="bd-studio">
        {/* ------------------------------------------------------- INDEX */}
        <div className="bd-index-wrap">
          <div className="bd-index" role="tablist" aria-label="Resume sections" aria-orientation={stripIndex ? "horizontal" : "vertical"}>
            {index.map((key, i) => {
              const m = meta(key);
              const on = key === current;
              return (
                <button
                  key={key}
                  id={tabId(key)}
                  type="button"
                  role="tab"
                  aria-selected={on}
                  aria-controls="bd-panel"
                  tabIndex={on ? 0 : -1}
                  className={"bd-tab" + (key === DESIGN ? " design" : "") + (m ? "" : " empty")}
                  onClick={() => go(key)}
                  onKeyDown={(e) => onTabKey(e, i)}
                >
                  <span className="bd-tab-label">{label(key)}</span>
                  <span className="bd-tab-meta">{m ?? "Empty"}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* ------------------------------------------------------ PANEL */}
        <div className="bd-editor">
          <section
            className="bd-panel"
            role={current === VERSIONS ? "region" : "tabpanel"}
            id="bd-panel"
            aria-labelledby={current === VERSIONS ? "bd-panel-h" : tabId(current)}
            key={current}
          >
            <header className="bd-panel-head">
              <h2 ref={panelHead} tabIndex={-1} id="bd-panel-h">{label(current)}</h2>
              <p>{hint}</p>
            </header>
            <div className="bd-panel-body">{panelBody(current)}</div>
            <nav className="bd-steps" aria-label="Move between sections">
              {prevKey ? (
                <button type="button" className="bd-step" onClick={() => go(prevKey, true)}>
                  <IconChevronLeft />
                  <span><small>Previous</small>{label(prevKey)}</span>
                </button>
              ) : (
                <span />
              )}
              {nextKey ? (
                <button type="button" className="bd-step next" onClick={() => go(nextKey, true)}>
                  <span><small>Next</small>{label(nextKey)}</span>
                  <IconChevronRight />
                </button>
              ) : narrow ? (
                <button type="button" className="bd-step next" onClick={() => show("preview")}>
                  <span><small>All done?</small>See the page</span>
                  <IconEye />
                </button>
              ) : (
                <button type="button" className="bd-step next" onClick={() => openExport()}>
                  <span><small>All done?</small>Download</span>
                  <IconDownload />
                </button>
              )}
            </nav>
          </section>
          <ScoresPanel resume={structured} />
        </div>

        {/* ---------------------------------------------- STAGE (the lit page) */}
        <section
          className={"bd-stage" + (stageHidden ? " is-hidden" : "")}
          aria-label="Live preview"
          inert={stageHidden}
          data-fit-pages={fitInfo?.pages}
          data-fit-k={fitInfo?.k}
          data-fit-overflow={fitInfo ? String(fitInfo.overflow) : undefined}
        >
          <div className="bd-stage-bar">
            <div className="bd-flip">
              <button type="button" className="bd-flip-btn" onClick={() => flipTemplate(-1)} aria-label="Previous template">
                <IconChevronLeft />
              </button>
              <div className="bd-flip-name">
                <strong>{spec.name}</strong>
                <span>{design.ats ? "ATS-friendly mode" : spec.category}</span>
              </div>
              <button type="button" className="bd-flip-btn" onClick={() => flipTemplate(1)} aria-label="Next template">
                <IconChevronRight />
              </button>
            </div>
            <span className={"bd-fit " + fitTone} role="status">
              {fitText ? (
                <>
                  {fitTone === "ok" ? <IconCheck width={15} height={15} /> : <IconWarn width={15} height={15} />}
                  {fitText}
                </>
              ) : (
                "Measuring the page…"
              )}
            </span>
            <div className="bd-zoom" role="group" aria-label="Preview zoom">
              <button type="button" aria-pressed={fit === "page"} onClick={() => setFit("page")}>
                <span className="bd-zoom-fit">Fit </span>page
              </button>
              <button type="button" aria-pressed={fit === "width"} onClick={() => setFit("width")}>
                <span className="bd-zoom-fit">Fit </span>width
              </button>
            </div>
          </div>
          <div className="bd-canvas">
            <div className="bd-sheet" ref={sheetWrap}>
              <Paper mode={fit} fitPages={data.pageTarget} onFit={setFitInfo}>
                <ResumePreview data={data} templateId={templateId} />
              </Paper>
            </div>
          </div>
        </section>
      </div>

      {/* ------------------------------------------------ DOCK (phone, tablet) */}
      <div className="bd-dock" role="region" aria-label="Builder actions">
        <div className="bd-dock-seg" role="group" aria-label="Show">
          <button type="button" aria-pressed={view === "edit"} onClick={() => show("edit")}>
            <IconPen width={16} height={16} /> Edit
          </button>
          <button type="button" aria-pressed={view === "preview"} onClick={() => show("preview")}>
            <IconEye width={16} height={16} /> Preview
          </button>
        </div>
        <button type="button" className="bd-download" onClick={() => openExport()}>
          <IconDownload /> Download
        </button>
      </div>

      <ExportDialog
        open={exportOpen}
        stage={exportStage}
        setStage={setExportStage}
        onClose={() => setExportOpen(false)}
        checks={checks}
        notes={notes}
        ats={design.ats}
        structured={structured}
        docxStyle={docxStyle(design)}
        fileBase={fileBase}
        onPdf={downloadPdf}
        onExported={(format) => saveVersion("exported", data, templateId, format)}
      />
    </div>
  );
}
