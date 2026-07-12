# backport-delta — Design Package Validation

Validated 2026-07-12 (Fable design-completion session). All checks below were executed
against the artifacts in this directory at the time FABLE_RESULT.md was written; the
check scripts are reproducible from the descriptions (plain python3/node, no deps).

## 1. Package completeness

| Artifact | Status |
|---|---|
| `DESIGN.md` | present (finalized earlier), read back in full |
| `SCHEMA.md` | present (finalized earlier), read back in full |
| `examples/manifest.pr50.json` | present, **1 fix applied** (see §4) |
| `examples/annotations.claude.pr50.json` | created this session |
| `UI_SPEC.md` | created this session |
| `prototype/index.html` | created this session (self-contained, 65 KiB) |
| `VALIDATION.md` | this file |

## 2. JSON syntax & schema-level checks

- Both example files parse with `json.load` (strict). ✔
- **Manifest structural checks** (mirroring `bd-manifest/1` conditionals):
  - every `id` matches `^bd1:[0-9a-f]{16}(#[0-9]+)?$` ✔
  - `identical` ⇒ has `raw_equal`, `upstream_hunk`, `dash_hunk` ✔
  - `upstream-only` ⇒ no `dash_hunk`; `dash-only` ⇒ no `upstream_hunk` ✔
- **Annotations structural checks** (mirroring `bd-annotations/1`):
  - only allowed keys present on every annotation (A4 — no evidence fields) ✔
  - judgment/confidence/severity values within enums ✔
  - `maxLength`/`maxItems` bounds respected (A6) ✔

## 3. Invariants (validator-enforced beyond schema)

- **M1** — per-group `counts` re-derived from `differences[]` match stored counts for all
  4 groups; `summary.counts` equals per-group sums
  (identical 5, different 5, upstream-only 1, dash-only 4, unmapped 0; 15 differences). ✔
- **M2** — all 15 difference IDs unique. ✔
- **M3** — both `role: supplement` differences are `dash-only`. ✔
- **M4/M5** — vacuously satisfied (no unmapped/unresolved groups in the fixture);
  exercised instead by the prototype's synthetic demo-state fixtures. ✔
- **M7** — no `_norm` array byte-equal to its `_raw` counterpart. ✔ (after §4 fix)
- **A1** — `manifest_head_sha` = `183f168ef9d32a809fed0f8b51002f01bfb2bb77` = manifest
  `source.head_sha`. ✔
- **A2** — all 10 `difference_id` references exist in the manifest. ✔
- **A3** — both `group_summaries[].group_key` values (`bitcoin#25667`, `bitcoin#26828`)
  exist in `manifest.groups[].key`. ✔

## 4. Fixes applied this session

1. **manifest.pr50.json / `bd1:77c01de2b5aa9e14`** — the upstream hunk carried an
   `added_norm` byte-equal to `added_raw`, violating M7's canonical-form rule
   (`_norm` omitted when byte-equal). Removed the redundant `added_norm`;
   `removed_norm` (genuinely different: token-map `bitcoind→dashd`) retained.
2. **UI_SPEC.md prototype-divergence note** — extended to name the two intentional
   prototype simplifications (no URL-hash persistence; `'unsafe-inline'` CSP for the
   single demo script) so spec and prototype cannot be read as contradicting.

## 5. Fixture ground-truth cross-check (memory: backport-delta-fixture-pr50-facts)

- 5 commits, oldest→newest, SHAs and subjects match the verified facts exactly
  (`ed8e2def7c9`→25308, `e81ace2c3d2`→24513, `19c3ee07885`→25667,
  `ea68d3b2ed0` supplement grouped under 25667, `183f168ef9d`→26828). ✔
- head `183f168ef9d32a809fed0f8b51002f01bfb2bb77`, base develop @ `13b9071880b`
  (`base_sha_status: abbreviated-as-recorded`). ✔
- Upstream merge SHAs recorded as unresolved-but-expected (`merge_sha: null`,
  `verified: false`, exact `resolution_command`) per the facts file's "not locally
  verifiable" constraint; `generator.fixture_note` flags this. ✔
- Both prior gate findings represented in the overlay: HIGH shared-EvoDB/chain-helper
  (`bd1:91ad5b3f07e6c284` + `bd1:38e6f7a2d09154cb`, severity high) and MEDIUM
  ReadSnapshotBaseBlockhash deser handling (`bd1:2b64e0d95c1a78f3`, severity medium). ✔

## 6. Prototype validation

- **Data islands**: `bd-manifest` and `bd-annotations` islands parse and are
  **deep-equal to the example files** (injected mechanically, `</` escaped to `<\/`,
  U+2028/9 escaped; verified no raw `</` inside any island). ✔
- **JS syntax**: `node --check` on the extracted script — OK. ✔
- **Wiring** (static assertions): all render functions present
  (`renderCard`/`renderAnnot` are disjoint code paths per DESIGN D6); key handlers for
  `j k [ ] d r c a p y ? Esc 1–5` all present; every element ID referenced by JS exists
  in the markup; **zero `innerHTML` usage** (textContent/createElement only). ✔
- **Requirement coverage** (by construction, verified in source):
  commit rail with per-group delta badges + `aria-current`; delta-only default with
  per-file "N identical hidden — show" strips; side-by-side columns with two-level
  (line + intraline `<mark>`) highlighting; class filter chips = summary counts
  (M1 re-asserted at load with a visible "manifest inconsistent" banner on mismatch);
  raw toggle swapping `_norm`→`_raw` with RAW watermark and `≈ normalized match` badge;
  full-context toggle; overlay toggle removing annotation DOM entirely (plus per-producer
  attribution and A1-stale rejection banner path); click-to-copy head SHA and
  difference IDs; per-difference and per-group provenance commands verbatim;
  `verified:false` amber badge; simulated force-push stale banner; synthetic
  (clearly-labeled) unmapped / upstream-unresolved / E4 run-error / E5 skipped-file
  demo states; responsive breakpoints at 1200/760 px with column stacking;
  skip-link, landmarks, `aria-pressed`, `aria-live` announcements, focus-visible rings,
  `prefers-color-scheme` and `prefers-reduced-motion` support.
- **Not machine-verified** (manual step for implementation stage): actual in-browser
  rendering/interaction. `node --check` proves syntax, not runtime; opening
  `prototype/index.html` from `file://` and walking §8 of UI_SPEC.md is the remaining
  manual pass (stage-3 Playwright smoke tests cover this in production per DESIGN §11.7).

## 7. Cross-document consistency read-back

- DESIGN.md provenance header lists exactly the artifacts that now exist. ✔
- SCHEMA.md §3's description of the two examples matches their content (fixture_note,
  `verified:false` everywhere, hand-assigned IDs in production format, two gate findings
  in the overlay). ✔
- Evidence/judgment separation holds end-to-end: manifest has no judgment fields,
  annotations have no evidence fields, UI_SPEC §6 + prototype render them from disjoint
  functions into disjoint DOM slots, overlay fully removable. ✔
- Judgment vocabulary used (`adaptation`, `workaround`, `regression-risk`, `question`)
  ⊂ schema enum, and mirrors `skills/backport-review/SKILL.md`'s adaptation-vs-workaround
  test (the `bd1:1a2c6de8f4507b93` workaround annotation follows the skill's
  missing-API signature exactly, with `suggested_upstream_prs`). ✔
- Keyboard table in UI_SPEC §8 = prototype handler set. ✔
- No production generator/service code was written (design/prototype only). ✔
