// "Open this search on …" deep links. Free, no API, no scraping: each link
// opens the site's own public search-results page with the role (and, where
// the site supports it, location / experience / work mode) pre-filled.
// When we're not sure a site supports a parameter, we leave it out.

export interface PlatformContext {
  keywords: string;
  /** First selected city (or the city parsed from the query). */
  city: string | null;
  /** First selected country. */
  country: string | null;
  /** Selected experience levels (Internship … Lead; "Not specified" excluded). */
  levels: string[];
  /** Selected work modes (Remote / Hybrid / On-site). */
  modes: string[];
  /** Selected job types (Full-time … Freelance). */
  jobTypes: string[];
  /** Offer tech-only boards (Hirist). */
  tech: boolean;
}

export interface PlatformLink {
  name: string;
  url: string;
  group: "top" | "more";
  /** Highlight it (e.g. Internshala when looking for an internship). */
  featured?: boolean;
  /** Short hint shown as a tooltip, e.g. what was applied. */
  hint?: string;
}

export function slug(s: string): string {
  return s
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

const ENTRY = new Set(["Internship", "Trainee", "Fresher"]);

/** True when at least one level is selected and every one is entry-level. */
export function entryLevelOnly(levels: string[]): boolean {
  return levels.length > 0 && levels.every((l) => ENTRY.has(l));
}

function wantsInternship(ctx: PlatformContext): boolean {
  return (
    ctx.jobTypes.includes("Internship") ||
    ctx.levels.includes("Internship") ||
    (ctx.levels.includes("Trainee") && entryLevelOnly(ctx.levels))
  );
}

// LinkedIn experience filter (f_E): 1 Internship, 2 Entry, 3 Associate,
// 4 Mid-Senior, 5 Director, 6 Executive.
const LINKEDIN_EXP: Record<string, number[]> = {
  Internship: [1],
  Trainee: [2],
  Fresher: [2],
  Junior: [2],
  Mid: [3, 4],
  Senior: [4],
  Lead: [5, 6],
};
// LinkedIn work type (f_WT): 1 On-site, 2 Remote, 3 Hybrid.
const LINKEDIN_WT: Record<string, number> = { "On-site": 1, Remote: 2, Hybrid: 3 };
// LinkedIn job type (f_JT): F Full-time, P Part-time, C Contract, I Internship.
const LINKEDIN_JT: Record<string, string> = {
  "Full-time": "F",
  "Part-time": "P",
  Contract: "C",
  Internship: "I",
};

function uniqSorted<T extends string | number>(xs: T[]): T[] {
  return [...new Set(xs)].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
}

export function buildPlatformLinks(ctx: PlatformContext): PlatformLink[] {
  const kw = ctx.keywords.trim();
  if (!kw) return [];
  const q = encodeURIComponent;
  const city = (ctx.city ?? "").trim();
  const country = (ctx.country ?? "").trim();
  const remote = ctx.modes.includes("Remote");
  const entry = entryLevelOnly(ctx.levels);
  const intern = wantsInternship(ctx);
  const kwSlug = slug(kw);
  const inCity = city ? `-in-${slug(city)}` : "";

  // ---- Google Jobs: level words go into the free-text query.
  const levelWords = ctx.levels.slice(0, 2).map((l) => l.toLowerCase()).join(" ");
  const googleQuery =
    [kw, levelWords, "jobs"].filter(Boolean).join(" ") +
    (city ? ` in ${city}` : country ? ` in ${country}` : remote ? " remote" : "");

  // ---- LinkedIn
  const liExp = uniqSorted(ctx.levels.flatMap((l) => LINKEDIN_EXP[l] ?? []));
  const liWt = uniqSorted(ctx.modes.map((m) => LINKEDIN_WT[m]).filter((n): n is number => n != null));
  const liJt = uniqSorted(
    [...ctx.jobTypes.map((t) => LINKEDIN_JT[t]), ctx.levels.includes("Internship") ? "I" : undefined].filter(
      (s): s is string => !!s,
    ),
  );
  const liLoc = city || country;
  const linkedin =
    `https://www.linkedin.com/jobs/search/?keywords=${q(kw)}` +
    (liLoc ? `&location=${q(liLoc)}` : "") +
    (liExp.length ? `&f_E=${q(liExp.join(","))}` : "") +
    (liWt.length ? `&f_WT=${q(liWt.join(","))}` : "") +
    (liJt.length ? `&f_JT=${q(liJt.join(","))}` : "");

  // ---- Indeed India: entry-level intent goes into the query words.
  const indeedQ = intern && entry ? `${kw} internship` : entry ? `${kw} fresher` : kw;
  const indeedLoc = city || (remote ? "Remote" : "");

  const internshalaInternships = `https://internshala.com/internships/${kwSlug}-internship${inCity}`;
  const internshalaJobs = `https://internshala.com/jobs/${kwSlug}-jobs${inCity}`;

  const links: PlatformLink[] = [
    {
      name: "Naukri",
      group: "top",
      url: `https://www.naukri.com/${kwSlug}-jobs${inCity}` + (entry ? "?experience=0" : ""),
      hint: entry ? "0 years experience" : undefined,
    },
    { name: "LinkedIn", group: "top", url: linkedin },
    {
      name: "Indeed",
      group: "top",
      url: `https://in.indeed.com/jobs?q=${q(indeedQ)}` + (indeedLoc ? `&l=${q(indeedLoc)}` : ""),
    },
    {
      name: "Google Jobs",
      group: "top",
      url: `https://www.google.com/search?q=${q(googleQuery)}&ibp=htl;jobs`,
    },
    {
      name: intern ? "Internshala internships" : "Internshala",
      group: "top",
      featured: entry || intern,
      url: intern ? internshalaInternships : internshalaJobs,
    },
  ];

  const more: PlatformLink[] = [];
  more.push({ name: intern ? "Internshala jobs" : "Internshala internships", group: "more", url: intern ? internshalaJobs : internshalaInternships });
  if (entry || intern) {
    more.push({
      name: "Freshersworld",
      group: "more",
      featured: true,
      url: `https://www.freshersworld.com/jobs/jobsearch/${kwSlug}-jobs${inCity}`,
    });
  }
  more.push(
    {
      name: "Foundit",
      group: "more",
      url: `https://www.foundit.in/srp/results?query=${q(kw)}` + (city ? `&locations=${q(city)}` : ""),
    },
    { name: "Shine", group: "more", url: `https://www.shine.com/job-search/${kwSlug}-jobs${inCity}` },
    {
      name: "TimesJobs",
      group: "more",
      url:
        "https://www.timesjobs.com/candidate/job-search.html?searchType=personalizedSearch&from=submit" +
        `&txtKeywords=${q(kw)}&txtLocation=${q(city)}`,
    },
    {
      name: "Apna",
      group: "more",
      url: `https://apna.co/jobs?search=true&text=${q(kw)}` + (city ? `&location_name=${q(city)}` : ""),
    },
    { name: "Instahyre", group: "more", url: `https://www.instahyre.com/search-jobs/?q=${q(kw)}` },
    { name: "Cutshort", group: "more", url: `https://cutshort.io/jobs?keyword=${q(kw)}` },
    {
      name: "Wellfound",
      group: "more",
      url: city
        ? `https://wellfound.com/role/l/${kwSlug}/${slug(city)}`
        : `https://wellfound.com/role/${kwSlug}`,
    },
  );
  if (ctx.tech) {
    more.push({ name: "Hirist", group: "more", url: `https://www.hirist.tech/search/${kwSlug}` });
  }
  more.push({
    name: "Glassdoor",
    group: "more",
    url: `https://www.glassdoor.co.in/Job/jobs.htm?sc.keyword=${q(kw)}` + (city ? `&locKeyword=${q(city)}` : ""),
  });

  // Featured entry-level boards go first within their group.
  links.sort((a, b) => Number(!!b.featured) - Number(!!a.featured));
  return [...links, ...more];
}
