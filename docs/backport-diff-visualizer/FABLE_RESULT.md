# Fable design-completion result — backport-delta

Date: 2026-07-12. Scope: complete and validate the interrupted design package. No
production generator/service code was written.

## Created this session

- `examples/annotations.claude.pr50.json` — 10 annotations + 2 group summaries from the
  `claude-fable` producer; carries both real prior gate findings (HIGH shared-EvoDB,
  MEDIUM ReadSnapshotBaseBlockhash deser) plus one `question` (dropped
  DetectSnapshotChainstate) and one `workaround` with `suggested_upstream_prs`.
- `UI_SPEC.md` — normative stage-1 renderer spec: page anatomy, difference cards with
  nested highlighting, toggles, class colors, filters, overlay behavior, provenance/
  freshness/error states, keyboard map, responsive breakpoints, accessibility, and the
  renderer security constraints restated as UI requirements.
- `prototype/index.html` — self-contained (offline, `file://`-safe, zero external
  resources, textContent-only DOM) interactive prototype embedding the real PR #50
  manifest + annotations verbatim, demonstrating every required behavior including
  simulated stale and synthetic unmapped/unresolved/E4/E5 states (clearly labeled).
- `VALIDATION.md` — full record of checks run and fixes applied.

## Fixes applied to existing artifacts

1. `manifest.pr50.json`: removed an `added_norm` byte-equal to `added_raw` on
   `bd1:77c01de2b5aa9e14` (M7 canonical-form violation).
2. `UI_SPEC.md` divergence note names the prototype's two intentional simplifications
   (no URL-hash persistence; inline-script CSP) so spec and prototype stay consistent.

## Validation summary

- JSON syntax, schema conditionals, and all invariants M1–M3/M7 and A1–A4/A6 pass by
  script; M4/M5 exercised via the prototype's synthetic demo fixtures.
- Prototype data islands deep-equal the example files; `node --check` passes; all
  keyboard handlers/DOM ids/render paths statically verified; evidence and annotation
  rendering are disjoint code paths (D6).
- Fixture matches the verified PR #50 ground truth (5 commits, SHAs, supplement
  grouping, unverifiable-offline upstream SHAs flagged `verified:false`).
- All four package documents read back for cross-consistency; DESIGN's companion-artifact
  list is now fully satisfied.

## Known residuals (not blockers)

- In-browser interaction was not machine-verified (design stage; node syntax check +
  static wiring assertions only) — first manual step for the implementer.
- Upstream bitcoin merge SHAs remain `merge_sha: null / verified:false` by design until
  the resolution commands are run against a bitcoin mirror (stage-1 generator work).
- Fixture difference IDs are hand-assigned placeholders in the production format;
  production IDs come from the §5.5 hash.

READY_FOR_OPUS_IMPLEMENTATION
