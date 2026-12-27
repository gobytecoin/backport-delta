# backport-delta

Deterministic **diff-of-diffs** generator + static report renderer for
Dash Core → GoByte Core backports. Existing Bitcoin Core → Dash Core reports
and CLI options remain supported.

For each commit in a backport PR it answers one question — *"where does the
GoByte patch differ from the upstream patch, and is each difference an adaptation
or a mistake?"* — by producing an **immutable, shareable, byte-reproducible**
manifest of the deterministic differences, plus a self-contained, accessible,
fully offline HTML report. Semantic judgments live in a separate, removable
annotation overlay that can never mutate the evidence.

The full design package lives under [`docs/backport-diff-visualizer/`](docs/backport-diff-visualizer/).

## Requirements

- Python ≥ 3.8 (**stdlib only** — no third-party runtime dependencies, per DESIGN §7/D10).
- `git` (plumbing is invoked read-only and hardened; PR code is never executed).
- Online report mode additionally uses `gh` for PR metadata only (never patch content).
- `node` is optional (only used by a test / CI step to syntax-check the rendered app JS).

## Install

Editable install from the repo root exposes the `backport-delta` console entry point:

```sh
pip install -e .
backport-delta --help
```

You can also run it without installing, straight from the source tree:

```sh
PYTHONPATH=src python3 -m backport_delta --help
```

## Usage

### Generate a report (online)

```sh
backport-delta report gobytecoin/gobyte#<PR> --out site
```

Fetches the PR head ref + required upstream objects into local bare mirrors
(git transport only), computes the manifest, and writes an **immutable per-head**
report tree:

The GoByte defaults are upstream `dashpay/dash` on `develop`, target
`gobytecoin/gobyte` (whose PR base branch is read from GitHub), and a
`dashd` → `gobyted` / `Dash Core` → `GoByte Core` normalization map.
The resolver recognizes GoByte's `Dash #PR`, `dashpay/dash#PR`, and `Dash <commit-sha>`
references. Other target repositories retain the previous Bitcoin Core → Dash defaults.
GoByte reports preserve the `bd-manifest/1` wire format, including its legacy
`dash_path` and `dash-only` target-side field/class names.

```
site/<owner>-<repo>/pr-<n>/<head-sha>/manifest.json   # canonical evidence
site/<owner>-<repo>/pr-<n>/<head-sha>/r1/index.html   # evidence-only report
site/<owner>-<repo>/pr-<n>/index.json                 # head/revision index
```

### Generate offline (from existing mirrors)

Useful for CI, tests, and air-gapped review:

```sh
backport-delta report gobytecoin/gobyte#<PR> --out site \
  --target-mirror /path/to/gobyte.git --upstream-mirror /path/to/dash.git \
  --upstream-repo dashpay/dash --upstream-branch develop \
  --head <40-hex> --base <base-sha> --base-branch develop
```

`--dash-mirror` and `--bitcoin-mirror` remain aliases for the old target and
upstream mirror options. To override the inferred upstream, pass
`--upstream-repo <owner/repo> --upstream-branch <branch>`.

### Build the static landing index

After generating one or more reports into a tree, build a single static
`index.html` at its root that lists every report with its repo, PR, exact head
SHA, generated time, run state, group/difference counts, and a link:

```sh
backport-delta build-index --root site
```

The index is **fully static** — server-side rendered here, containing no
JavaScript and no external resources — so it is safe to serve verbatim from
GitHub Pages.

### Render / validate

```sh
backport-delta render --manifest manifest.json \
  --annotations claude.json --out report.html          # r2 (enriched)
backport-delta validate-manifest --manifest manifest.json
backport-delta validate-annotations --manifest manifest.json \
  --annotations claude.json
```

Every report is fully self-contained: open `index.html` from `file://` — no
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
  U+2028/9; exactly one executable script in each report, pinned by sha256 in
  the CSP; all data reaches the DOM via `textContent`/`createElement` (never
  `innerHTML`). The landing index ships **zero** JavaScript.

## Module map

| Module | Responsibility |
|---|---|
| `gitutil.py` | Hardened read-only git plumbing + remote allowlist |
| `resolver.py` | commit → upstream-PR mapping for Dash and Bitcoin histories (trailer/subject/body; ambiguity ⇒ unmapped); PR → merge commit |
| `extractor.py` | `git diff-tree -p` → file/hunk/change-block structures; binary/oversize (E5) |
| `normalize.py` | raw + normalized profiles; per-group-gated upstream token map |
| `matcher.py` | file/hunk pairing, rational scoring, classification, intraline ops |
| `ids.py` | stable content-derived difference IDs with occurrence ordinals |
| `build.py` | pure assembly of the `bd-manifest/1` dict + derived counts |
| `manifest.py` | canonical JSON + M1–M7 invariant checks |
| `validator.py` | hand-rolled structural validators + A1–A6 (annotations) |
| `renderer.py` | self-contained accessible static HTML report |
| `siteindex.py` | static landing/index generator for a report tree |
| `generate.py` | end-to-end orchestration (plumbing → manifest) |
| `cli.py` | `report` / `render` / `validate-*` / `build-index` commands |

## Testing

Canonical command — run from the repository root with the package on `PYTHONPATH`:

```sh
PYTHONPATH=src python3 -W error -m unittest discover -s src/backport_delta/tests -p 'test_*.py'
```

Equivalently, after `pip install -e .`:

```sh
python3 -W error -m unittest discover -s src/backport_delta/tests -p 'test_*.py'
```

Covers: normalization, extractor parsing, Dash/Bitcoin resolver precedence and ambiguity,
matcher scoring/pairing/IDs, manifest invariants, annotation validation
(incl. adversarial evidence-smuggling), renderer XSS/escaping, the static site
index generator, a **byte-identical golden manifest** built from real synthetic
git repos, determinism across hash seeds, the E-states (unmapped /
upstream-unresolved / binary skip), the PR #50 design fixture, and the CLI.
Regenerate the golden after an intentional matcher change with
`BD_UPDATE_GOLDEN=1`.

## Continuous integration & publishing

- [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs the test suite
  (warnings as errors), `py_compile`, a CLI smoke test, a deterministic
  regeneration check, and `node --check` on the rendered report JS. It never
  executes PR-supplied code and uses no secrets.
- [`.github/workflows/pages.yml`](.github/workflows/pages.yml) deploys the
  committed `site/` tree to GitHub Pages **from Actions** (no branch serving,
  no `pull_request_target`, least-privilege `pages: write` / `id-token: write`).

The report website is intended to be served at
[`https://gobytecoin.github.io/backport-delta/`](https://gobytecoin.github.io/backport-delta/).
Enable **Settings → Pages → Build and deployment → GitHub Actions** once for
the repository; after that, pushes to `main` that update `site/` deploy the
static report index and generated reports. Generate a GoByte report with the
`report` command above and commit its `site/` output for it to appear there.

## Scope

Stage 1: the deterministic CLI + evidence-only static report + static landing
index. The annotation overlay schema/validator is implemented and rendered
(r2); the live publisher, paste-a-URL service, and freshness checks (stages
3–4) are out of scope. See
[`docs/backport_delta_internal_notes.md`](docs/backport_delta_internal_notes.md)
for deliberate deviations from the design and their rationale.

## License

[MIT](LICENSE).
