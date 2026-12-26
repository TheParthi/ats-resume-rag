# Landed — art direction

## Product
A free ATS resume checker and job search for Indian job seekers. Most of them are freshers using phones, usually anxious and checking between other things. The one job: show them what a hiring system reads in their resume, then help them fix it.

## Personality
- **Is:** decisive, editorial, encouraging.
- **Is not:** a SaaS template, playful or cute, or alarmist.

## Concept: "Get read."
A shortlist is decided by a machine reading a page, and the product exists to win that reading, so reading is what the design shows. The first screen is an oversized promise that steps through the hiring funnel: *Get read. Get shortlisted. Get landed.* The landing page's one scroll moment is the reading itself: a resume sheet is scanned line by line while the checks an ATS runs fill in beside it, and the score adds up as you scroll. On other sites a scroll moment is decoration; here it shows how the product works.

## Reference study (Dec 2026)
- **landonorris.com** (Awwwards SOTD, 17 Nov 2025; Site of the Year 2025, by OFF+BRAND). The page markup shows headlines split into short stacked lines ("ON / TRACK"). The Awwwards page lists a near-black (#111112) plus electric-lime (#D2FF00) palette and GSAP motion, and its highest Dev Award sub-score was animations/transitions. Principles taken:
  - type as the hero, in a few heavy words;
  - one accent colour spent sparingly;
  - motion with weight: a long ease-out and no bounce;
  - lines revealed from behind a mask rather than faded.

  Not taken: its WebGL helmet, cursor blobs, layout and assets.
- **Awwwards Sites of the Day (late Nov to Dec 2026):** Garcy Studio, Kiss Branding, Casa Momo and others. The listing gives only names. The common thread across award sites is the full-bleed typographic first screen, not a boxed hero card.
- **godly.website** redirected (to recent.design) and wasn't studied. The Codrops OFF+BRAND case study returned 403 and wasn't read.

Honest note: the motion principles come from what those pages state and from the studio's known approach, not from frame-by-frame inspection.

## Type
- **Display:** Space Grotesk 700, tracked to −0.05em at 9–11vw (clamped 40–150px), line-height 0.9.
- **Accent:** Fraunces italic, used only on the word that carries the promise ("shortlisted").
- **Body:** Inter.
- **Scale:** 13 / 14.5 / 16.5 / 22 / clamp(28–40) page heads / clamp(40–150) hero.

## Colour (unchanged brand)
- `#f2f0e8` paper (background)
- `#16150f` ink (text, primary buttons)
- `#c6ef3c` volt: the one accent; underline, scan line, CTA
- `#706e62` muted
- `#1f9d57` pass (score checks)

## Layout
The hero is full-bleed and left-aligned. The headline spans the whole content width. Below it, a two-column foot: the sub-copy and actions on the left, the trust notes on the right.

```
GET READ.
GET SHORTLISTED.  <- italic serif + volt bar
GET LANDED.
-------------------------------------------------
sub copy + [Upload your resume] [Templates]   trust
=================== pinned scan ==================
| steps 1-4 light up |  resume sheet + scan line  |
|                    |  checks fill, score adds up|
-------------------------------------------------
56 templates | 7 tools | 100% free | <10s   (hairline-divided facts, no cards)
```

## Motion language
Weight, then settle: one curve, `cubic-bezier(.16,1,.3,1)`, with durations of 160, 280 and 900ms.
- **Headlines** rise out of their own line masks, staggered 110ms per line.
- **Pages** slide in 10px on route change.
- **Blocks** enter once, as they scroll into view.
- **Presses** scale to 0.97.
- **The one scroll-linked moment** is the scan.

Only transform and opacity move. With reduced motion, everything is placed in its final state, and the scan is shown complete and unpinned.

## The one thing
The oversized three-line headline. Everything else stays quiet.

## Account page (Dec 2026)
**Question it answers:** what do I still have, and am I all right?

**The one bold thing:** the allowance board, a single ink panel where every use is a tick, lit in volt while it is still yours (`src/auth/AllowanceBoard.tsx`, `board.css`). Nothing used therefore looks full, not empty. Rows are grouped by when they start again, so the reset is said once per group. Above 100 uses the bar is solid. Features with no limit, not included or paused are listed in words.

**Signed in:** the person's name is the title; then the board with the plan as its heading and at most one action (paid plans, only while billing is on); then three quiet sections on paper with the name on the left and the content on the right: Payments (payments, receipts and plan history together), Gmail, Security and data (mildest first, delete last and set apart).

**Signed out:** one sign-in button on the page (the header hides its own here), beside the same board showing what a free account holds. The tools need an account, so the page never suggests otherwise. While sign-ups are closed (`signups_open` in `/config/public`) the private beta is stated as a plain sentence, not an error. The error colour is only for things that failed.

**Phone:** the panel runs edge to edge so the ticks get the full width; buttons are full width.
