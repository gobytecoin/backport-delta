# backport-delta — UI Specification

> Companion to `DESIGN.md` / `SCHEMA.md`. Normative for the stage-1 renderer; the
> non-production prototype in `prototype/index.html` demonstrates every behavior below
> using the PR #50 fixture (`examples/manifest.pr50.json` + `examples/annotations.claude.pr50.json`).
>
> **Prototype divergence note:** production reports precompute intraline opcodes into the
> manifest (`difference.intraline`, DESIGN §5.4/D4) and the UI renders them verbatim. The
> fixture manifest omits `intraline`; the prototype computes a *display-only* token diff in
> JS as a stand-in and labels it as such. That JS never classifies anything — classes come
> from the manifest in both prototype and production. Two further prototype simplifications:
> URL-hash view persistence (§3, §5) is production-spec only — the prototype keeps view
> state in memory; and the prototype's CSP uses `script-src 'unsafe-inline'` for its single
> inline demo script where production hashes its one static script (DESIGN §9.2).

---

## 1. Page anatomy

```
┌──────────────────────────────────────────────────────────────────────────┐
│ HEADER  repo · PR #50 · head 183f168e… (copy) · generated_at · [stale?]  │
│ SUMMARY BAR  ●5 identical ●5 different ●1 upstream-only ●4 dash-only     │
│              ●0 unmapped   · 4 groups (4 ok)  · overlay: claude-fable ⏻  │
├──────────────┬───────────────────────────────────────────────────────────┤
│ COMMIT RAIL  │ MAIN PANE                                                 │
│ (nav, left)  │   group header (upstream PR title, commits, provenance)   │
│  #25308  1Δ  │   ── file section ──────────────────────────────────────  │
│  #24513  1Δ  │     difference card (side-by-side hunk pair)              │
│  #25667  7Δ  │     difference card …                                     │
│  #26828  1Δ  │   collapsed strip: "2 identical hunks hidden — show"      │
├──────────────┴───────────────────────────────────────────────────────────┤
│ FOOTER  generator version · matcher/token-map versions · schema version  │
└──────────────────────────────────────────────────────────────────────────┘
```

- **Header.** Repo, PR number (link), full head SHA (click-to-copy, `<code>` with title
  attribute), `generated_at`, and the freshness affordance (§7).
- **Summary bar.** One count chip per class, colored per §4. Chips are the **status
  filters** (§5). Right side: overlay producer name(s) + the global overlay toggle (§6).
- **Commit rail.** One entry per manifest group, in branch order. Entry shows group key
  (`bitcoin#25667`), commit count (primary + supplements), and a delta badge: number of
  non-identical differences. Groups in `unmapped` / `upstream-unresolved` state show a
  state icon instead of a badge. Current group is highlighted; clicking (or `[`/`]`)
  scrolls the main pane. Rail is `<nav aria-label="Commits">` with `aria-current="true"`.
- **Main pane.** Groups in rail order. Each group: header (upstream title, commit list
  with roles, upstream resolution provenance incl. `verified` badge state), then file
  sections, then per-group count line. Supplement differences render in a visually
  distinct sub-section titled with the supplement commit subject (D5 — never fused).

## 2. Difference card

The atomic unit. One per `differences[]` entry.

```
┌ bd1:5f8a3d10c… #  ●different  score 6/10  src/node/utxo_snapshot.cpp ── ▸provenance ┐
│  UPSTREAM @@ -33,10 +33,14 @@        │  DASH @@ -35,10 +35,19 @@                   │
│  + bool WriteSnapshotBaseBlockhash(  │  + bool WriteSnapshotBaseBlockhash(          │
│  + …                                 │  + …                                          │
│  +                                   │  +     if (afile.fclose() != 0) {  ◄ nested  │
│                                      │  +         LogPrintf(…)              highlight│
│ [🤖 adaptation · high — fclose() handling from bitcoin#29307 … (claude-fable)]      │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

- **Card header:** difference ID (click-to-copy; the annotation key), class chip, score
  (rational string, verbatim), file path(s) — both paths when they differ, `∅` for the
  absent side of one-sided classes — `ordering: crossed` flag, and the `≈ normalized
  match` badge when `class=identical && raw_equal=false` (always visible, §5.6 of DESIGN).
- **Body: side-by-side.** Two columns, upstream left, Dash right. Each column renders its
  hunk: `@@` header, removed lines (`-`), added lines (`+`). One-sided classes render the
  absent column as an empty state ("no upstream counterpart" / "not in Dash patch") —
  the column is *rendered*, not collapsed, so the eye keeps its scan position.
- **Nested (two-level) highlighting** for `class=different`: level 1 is the diff sign
  (whole-line add/remove tint per side); level 2 marks intraline spans where the paired
  hunks disagree with a stronger background + underline (`.tok-d`). Level-2 spans come
  from `difference.intraline` (prototype: display-only JS stand-in, see header note).
  Identical-under-normalization spans are never level-2 highlighted.
- **Annotation chip row** (only when overlay is on, §6): judgment icon + judgment +
  confidence (+ severity when present), producer attribution, rationale as plain escaped
  text (expandable `<details>`), `refs[]` as literal strings (never dereferenced),
  `suggested_upstream_prs` as `bitcoin#N` chips. Chips are visually distinct (dashed
  border + robot glyph + `aria-label="AI annotation"`) so evidence vs judgment is legible
  at a glance.

## 3. View toggles

| Toggle | Key | Default | Effect |
|---|---|---|---|
| Delta-only | `d` | **on** | `identical` differences collapse into a per-file strip: "N identical hunks hidden — show". Strip click (or `d`) expands. Counts in the strip come from manifest counts, never recounted in JS. |
| Raw mode | `r` | off | Re-render hunk bodies from `*_raw` arrays only; normalized view uses `*_norm` when present (falling back to `*_raw` per M7 omission rule). Raw mode also disables level-2 normalization-aware display and shows a "RAW" watermark chip in the header. Classifications do NOT change (both verdicts precomputed; the UI only swaps which text it shows and surfaces `raw_equal`). |
| Full context | `c` | off | Show `context_before`/`context_after` lines (dimmed) around each hunk. Off = change lines only. |
| Overlay | `a` | on when annotations loaded | §6. |

Toggle state is reflected in `aria-pressed` and persisted in `location.hash` so a
shared link reproduces the view (e.g. `#raw,ctx,g=bitcoin%2325667`).

## 4. Class color system

| class | chip | line tint | notes |
|---|---|---|---|
| identical | gray | none (collapsed by default) | `≈` badge when `raw_equal:false` |
| different | amber | add=green/remove=red + amber left border | level-2 spans |
| upstream-only | violet | violet left border, dash column empty-state | "Dash dropped this" reading |
| dash-only | blue | blue left border, upstream column empty-state | supplements are always this |
| unmapped | red | n/a (renders as group state card) | |

Color is never the only signal: every chip carries its class as text, and left-border
shapes differ (solid/dashed) for the one-sided classes (WCAG 1.4.1).

## 5. Status filters

Summary-bar chips act as toggles (multi-select). Active filter set ⇒ only differences of
those classes render; per-file strips show "M hidden by filter". Keyboard: `1`–`5` toggle
the five classes in summary-bar order. Filters compose with delta-only (delta-only is
just "identical filtered off" plus the collapse strip affordance). The URL hash records
the filter set. Filter counts always equal manifest counts (M1) — the UI asserts this at
load and shows a red "manifest inconsistent" banner on mismatch (defense-in-depth; the
generator should make it impossible).

## 6. Annotation overlay

- Off ⇒ zero overlay DOM. The toggle removes chips entirely (not `visibility:hidden`) —
  the evidence layout does not shift because chips occupy their own grid row.
- Multiple producers: one toggle per producer + master toggle; chips carry producer name.
- Overlay load states, rendered in the summary bar: `loaded (N annotations)`,
  `none present`, `rejected: <reason>` (E6 — evidence still renders, banner explains),
  `stale: manifest_head_sha mismatch` (A1 reject).
- Group summaries (`group_summaries[]`) render as a distinct panel at the top of the
  matching group, same dashed AI styling, removable by the same toggle.
- Annotations referencing IDs hidden by current filters are counted in a small "N
  annotations on hidden differences" note so judgments are never silently invisible.

## 7. Provenance, freshness, error/edge states

- **Per-difference provenance:** `▸ provenance` disclosure in the card header reveals
  `upstream_command` / `dash_command` verbatim in `<pre>` with copy buttons.
- **Per-group provenance:** upstream resolution method + exact `resolution_command`;
  `verified:false` ⇒ amber "unverified upstream SHA" badge (fixture default).
- **Freshness:** header shows head SHA + generated_at + static-stage instructions
  ("re-check: `gh pr view … --json headRefOid`"). If an index/newer-head hint is present
  (stage 4: live check), a **stale banner** pins to the top: "This report is for
  183f168e…; PR head is now <sha>. Reports are immutable — open the newer report."
  Old report stays fully functional (G4).
- **Unmapped group:** red-bordered card listing every `mapping_evidence` candidate and
  its rejection reason. No diff content invented.
- **Upstream-unresolved group (E1):** amber card with the exact grep command and the
  0/2+ candidate SHAs; commits listed; no differences (M5).
- **Run error (E3/E4):** full-width banner with error code + detail; groups that did
  resolve still render (partial success is explicit).
- **Skipped file (E5):** file section renders a reason card + `inspect_command`.

## 8. Keyboard navigation

| Key | Action |
|---|---|
| `j` / `k` | next / previous **visible** difference card (respects filters/collapse); card gets focus ring + scroll-into-view |
| `[` / `]` | previous / next group |
| `d` `r` `c` `a` | toggles (§3) |
| `1`–`5` | class filters (§5) |
| `p` | toggle provenance disclosure on the focused card |
| `y` | copy focused difference ID |
| `?` | keyboard help overlay (dismiss: `Esc`) |
| `Esc` | close help / clear focus |

Implementation: roving `tabindex` across cards; `j`/`k` move the roving focus; all keys
ignored while a text input/`<details>` summary has focus except `Esc`. Every key action
has a pointer equivalent (WCAG 2.1.1); no key traps (2.1.2).

## 9. Responsive layout

- **≥1200px:** rail + two-column side-by-side (grid `280px 1fr`; hunk columns `1fr 1fr`).
- **760–1199px:** rail collapses to a top horizontal scroller; hunk columns remain
  side-by-side but paths elide middle (`…/utxo_snapshot.cpp`).
- **<760px:** hunk columns stack vertically (upstream above Dash, each labeled); summary
  bar wraps; toggles move into a "View" popover. Stacked mode keeps level-2 highlighting.
- Long lines: horizontal scroll within a hunk column (`overflow-x:auto`), never page-wide;
  `white-space: pre` (code is evidence — no soft wrapping that could mislead).

## 10. Accessibility

- Landmarks: `<header>`, `<nav>` (rail), `<main>`, `<footer>`; skip-link to main.
- Cards are `<section aria-labelledby>` with an ID-derived heading; class conveyed by
  text chip, not color alone (§4).
- Diff lines: `+`/`-` signs are real text content (not CSS pseudo-elements), so
  screen readers and copy/paste preserve diff semantics.
- Level-2 spans use `<mark>` with `aria-hidden` visual duplication avoided; the card
  header states "N intraline changes" as text.
- Toggles/filters: `<button aria-pressed>`; overlay toggle additionally announces via a
  polite `aria-live` region ("annotations hidden").
- Focus visible (`:focus-visible` ring ≥3:1 contrast); color pairs meet 4.5:1 for text,
  3:1 for chips/borders; prototype palette checked against WCAG AA.
- `prefers-reduced-motion` ⇒ no smooth scrolling.
- `prefers-color-scheme` respected (light/dark palettes defined together; class colors
  keep hue identity across schemes).

## 11. Security constraints on the renderer (restated as UI requirements)

- All data → DOM via `textContent`/`createElement`; no `innerHTML` with data (DESIGN §9).
- Embedded JSON islands escape `</` and U+2028/9; prototype follows the same rule.
- CSP meta as in DESIGN §9.2. No external resources of any kind; report must work from
  `file://` offline.
- `rationale_md`, `refs[]`, paths, subjects, hunk lines: escaped, plain text (no links
  synthesized from annotation content; upstream PR chips are built from validated
  integers only).
