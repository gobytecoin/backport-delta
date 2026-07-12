# backport-delta — internal notes

> **Note:** This file preserves the original package README from the source
> implementation for its design commentary and *deliberate-deviation* notes
> (see the final section). Authoritative install/usage/test instructions for
> this standalone repository live in the root [`README.md`](../README.md); where
> paths below say `scripts/` read `src/` and where they say
> `designs/backport-diff-visualizer/` read `docs/backport-diff-visualizer/`.

Deterministic **diff-of-diffs** generator + static report renderer for
Bitcoin Core → Dash Core backports. Stage-1/MVP implementation of the design
package in `docs/backport-diff-visualizer/`.

For each commit in a backport PR it answers one question — *"where does the
Dash patch differ from the upstream patch, and is each difference an adaptation
or a mistake?"* — by producing an **immutable, shareable, byte-reproducible**
manifest of the deterministic differences, plus a self-contained accessible
HTML report. Semantic judgments live in a separate, removable annotation
overlay that can never mutate the evidence.

## Requirements

- Python 3 (stdlib only — no third-party packages, per DESIGN §7/D10).
- `git` (plumbing is invoked read-only, hardened; PR code is never executed).
- Online mode additionally uses `gh` for PR metadata only (never patch content).
- `node` is optional (only used by a test to syntax-check the rendered app JS).

## Install / run

There is nothing to install. Put `scripts/` on `PYTHONPATH` and invoke the
package:

```sh
cd scripts
python3 -m backport_delta --help
```

## Usage

### Generate a report (online)

```sh
python3 -m backport_delta report PastaPastaPasta/dash#50
```

Fetches the PR head ref + required upstream objects into local bare mirrors
(git transport only), computes the manifest, and writes:

```
reports/<owner>-<repo>/pr-<n>/<head-sha>/manifest.json   # canonical evidence
reports/<owner>-<repo>/pr-<n>/<head-sha>/r1/index.html   # evidence-only report
reports/<owner>-<repo>/pr-<n>/index.json                 # head/revision index
```

### Generate offline (from existing mirrors)

Useful for CI, tests, and air-gapped review:

```sh
python3 -m backport_delta report PastaPastaPasta/dash#50 \
  --dash-mirror /path/to/dash.git --bitcoin-mirror /path/to/bitcoin.git \
  --head <40-hex> --base <base-sha> --base-branch develop
```

### Render / validate

```sh
python3 -m backport_delta render --manifest manifest.json \
  --annotations claude.json --out report.html          # r2 (enriched)
python3 -m backport_delta validate-manifest --manifest manifest.json
python3 -m backport_delta validate-annotations --manifest manifest.json \
  --annotations claude.json
```

The report is fully self-contained: open `index.html` from `file://` — no
network, no external fonts/scripts/styles.

## What it guarantees

- **Deterministic evidence (G2).** The manifest is a pure function of git
  objects + versioned maps. Same inputs ⇒ byte-identical `manifest.json`
  (`sort_keys`, no whitespace, no floats — pairing scores are exact rationals).
  Verified stable across `PYTHONHASHSEED` and re-runs.
- **Evidence/judgment separation (G3/D6).** The manifest has no judgment
  fields; annotations have no evidence fields (`additionalProperties:false` at
  every level). The renderer builds diff DOM from the manifest and annotation
  chips from validated overlays via *disjoint* functions — annotations can
  never create, remove, reclassify, or mutate a difference.
- **No PR code execution (§9).** Only hardened git plumbing against bare
  mirrors: no checkout/build/hooks, replace-refs ignored, remotes allowlisted.
- **Safe rendering.** Single `esc()` choke point; JSON islands escape `</` and
  U+2028/9; exactly one executable script, pinned by sha256 in the CSP; all
  data reaches the DOM via `textContent`/`createElement` (never `innerHTML`).

## Module map

| Module | Responsibility |
|---|---|
| `gitutil.py` | Hardened read-only git plumbing + remote allowlist |
| `resolver.py` | commit → upstream-PR mapping (trailer/subject/body; ambiguity ⇒ unmapped); PR → merge commit |
| `extractor.py` | `git diff-tree -p` → file/hunk/change-block structures; binary/oversize (E5) |
| `normalize.py` | raw + normalized profiles; per-group-gated upstream token map |
| `matcher.py` | file/hunk pairing, rational scoring, classification, intraline ops |
| `ids.py` | stable content-derived difference IDs with occurrence ordinals |
| `build.py` | pure assembly of the `bd-manifest/1` dict + derived counts |
| `manifest.py` | canonical JSON + M1–M7 invariant checks |
| `validator.py` | hand-rolled structural validators + A1–A6 (annotations) |
| `renderer.py` | self-contained accessible static HTML |
| `generate.py` | end-to-end orchestration (plumbing → manifest) |
| `cli.py` | `report` / `render` / `validate-*` commands |

## Testing

Canonical command — run from the repository root (`backport_delta` lives under
`scripts/`, so `scripts/` must be on `PYTHONPATH`):

```sh
PYTHONPATH=scripts python3 -m unittest discover -s scripts/backport_delta/tests -p 'test_*.py'
```

Equivalently, from inside `scripts/`:

```sh
cd scripts
python3 -m unittest discover -s backport_delta/tests -p 'test_*.py'
```

Covers: normalization, extractor parsing, resolver precedence/ambiguity,
matcher scoring/pairing/IDs, manifest invariants, annotation validation
(incl. adversarial evidence-smuggling), renderer XSS/escaping, a **byte-
identical golden manifest** built from real synthetic git repos, determinism
across hash seeds, the E-states (unmapped / upstream-unresolved / binary
skip), the PR #50 design fixture, and the CLI. Regenerate the golden after an
intentional matcher change with `BD_UPDATE_GOLDEN=1`.

## Implementation notes (deliberate deviations / interpretations)

Where the design was internally inconsistent or under-specified, the safest
deterministic interpretation was chosen and documented here and in code:

1. **Pairing score.** DESIGN §5.4 writes `0.5·J(removed)+0.5·J(added)`, which
   is inconsistent at the empty-dimension edge (identical pure-additions need
   score 1, forcing `J(∅,∅)=1`, which then makes *disjoint* pure-additions
   score 0.5 and wrongly pair). Implemented as a content-weighted combined
   Jaccard `(∑inter)/(∑union)` — reduces to the design formula when both
   dimensions are equal-sized, and behaves correctly at the edges. Still exact
   rationals, no floats. See `matcher.score_pair`.
2. **Subject patterns reordered** so `backport: Merge bitcoin#N` is recognised
   as a *primary* before the generic `backport: …` supplement pattern.
3. **Trailers** are parsed with a regex over the trailer block (not
   `git interpret-trailers`) to keep the resolver pure/testable; equivalent for
   the two accepted keys.
4. **Bare-SHA `Backport-Of:` trailers** (no PR number) are recorded but treated
   as unmapped for PR-keyed grouping in stage 1 (documented limitation).
5. **Internal upstream merge grep** uses a portable POSIX-ERE anchor
   (`#N([^0-9]|$)`) because macOS git's ERE lacks `\b`; the reviewer-facing
   `resolution_command` string keeps the design's `\b` form.
6. **The PR #50 example manifest** (`docs/.../examples/manifest.pr50.json`)
   cannot be regenerated offline — its upstream merge SHAs were not resolvable
   in the design session (`merge_sha:null`, `verified:false`). It is used here
   as a renderer/validator fixture; the byte-golden coverage instead uses
   synthetic repos built in-test.
7. A generated manifest never emits the fixture's `state:ok` +
   `verified:false` + `merge_sha:null` combination — that is a hand-authored
   fixture state. The generator emits either `ok` with a verified merge SHA,
   or `upstream-unresolved` (E1), or `unmapped`.

## Scope

Stage 1 only: the deterministic CLI + evidence-only static report. The
annotation overlay schema/validator is implemented and rendered (r2), but the
publisher, paste-a-URL service, and live freshness checks (stages 3–4) are out
of scope.
