# Backport Diff-of-Diffs Visualizer — Design

> **Provenance:** finalized 2026-07-12 from the memory export
> `export-backport-diff-DESIGN.md` (itself derived verbatim from the parked draft of origin
> session `92a5390a-8540-439b-bb74-d893149d71a9`, exported while the workspace was write-blocked).
> Companion artifacts in this package: `SCHEMA.md`, `UI_SPEC.md`, `VALIDATION.md`,
> `examples/manifest.pr50.json`, `examples/annotations.claude.pr50.json`,
> `prototype/index.html`.

**Working name:** `backport-delta`
**Status:** DESIGN (stage 0). No production code exists. A non-production UI prototype lives in `prototype/`.
**Fixture:** https://github.com/PastaPastaPasta/dash/pull/50 (assumeutxo M1), head `183f168ef9d32a809fed0f8b51002f01bfb2bb77`.

---

## 1. Product goals

A Bitcoin Core → Dash Core backport is reviewed by asking one question per upstream PR:
*"Where does the Dash patch differ from the upstream patch, and is each difference an adaptation or a mistake?"*
Today that comparison is done by hand (`skills/backport-review/SKILL.md` steps 1–4) or by ad-hoc
`git diff` piping. The evidence is ephemeral, non-shareable, and re-derived per reviewer.

`backport-delta` makes that comparison a **deterministic, immutable, shareable artifact**:

- **G1 — Delta-first review.** For each commit in a backport PR, show only the places where the
  Dash patch differs from the corresponding upstream patch. Identical hunks collapse to a count.
- **G2 — Deterministic evidence.** The comparison is a pure function of git objects
  (upstream merge commit, Dash commit, mapping rules). Same inputs ⇒ byte-identical manifest.
- **G3 — Strict evidence/judgment separation.** Deterministic labels are *only*:
  `identical`, `different`, `upstream-only`, `dash-only`, `unmapped`. Semantic judgments
  ("adaptation ✅" / "workaround 🚩" / "missing prereq") are a separately produced, separately
  rendered, removable **annotation overlay** written by agents/policy, keyed to stable difference IDs.
- **G4 — Immutable provenance.** A report is addressed by exact head SHA. Force-push ⇒ new report;
  old reports never mutate. Every rendered hunk carries the exact SHAs and git commands that
  produced it.
- **G5 — Pipeline integration.** The manifest is a machine-readable input for the existing review
  lanes (`scripts/review_*.py`, review-coordinator skill, backport-reviewer gate), replacing each
  agent's private re-derivation of "what changed vs upstream".
- **G6 — Optimized for large C++ patches.** Dense side-by-side hunks, token-level intraline
  highlighting, keyboard navigation, per-file/per-commit triage state — not a generic dashboard.

### Non-goals

- **Not a code review tool.** No comments, approvals, or GitHub write operations in stage 1–3.
- **Not a semantic analyzer.** The generator never claims a difference is "safe" or "wrong".
- **Not a replacement for the backport-reviewer gate.** It feeds the gate; the gate still decides.
- **Not a general interdiff service.** Scope is Bitcoin→Dash backports with the Dash squash
  convention (one Dash commit ≈ one upstream merge). Other repo pairs are out of scope until stage 4.
- **Not real-time.** Reports are batch-generated per head SHA; no live GitHub polling in the report.
- **No execution of PR code, ever.** Git plumbing reads only (see §9).

---

## 2. Users and user flows

**Primary user:** Pasta (maintainer) reviewing a backport PR (own or bot-produced).
**Secondary users:** review agents (consume manifest JSON); other Dash reviewers (read-only web report).

### Flow A — maintainer reviews a backport PR
1. CLI (or later the service) is pointed at a PR: `backport-delta report dashpay/dash#7431` or
   `backport-delta report PastaPastaPasta/dash#50`.
2. Generator fetches the PR head ref and required upstream objects into a local mirror
   (git transport only), computes the manifest, renders a static HTML report under
   `reports/<owner>-<repo>/pr-<n>/<head-sha>/`.
3. Reviewer opens the report: commit rail on the left (one entry per upstream PR group), delta-only
   view by default. Walks differences with `j`/`k`, toggles raw mode on anything suspicious,
   flips to full-context when a hunk needs surrounding code.
4. If annotations exist, each difference may show an overlay chip ("adaptation — evodb param is
   Dash-specific"). Overlay can be hidden globally with one toggle; evidence is unchanged.

### Flow B — agents consume the deterministic artifact
1. Review orchestration (review-coordinator / backport gate) runs the generator first.
2. Each reviewer agent receives `manifest.json` instead of raw worktree diffing instructions:
   it iterates `differences[]`, judges each, and emits `annotations.json` conforming to the
   annotation schema, referencing differences **only by stable ID**.
3. A validator (deterministic Python, no LLM) checks: schema validity, every `difference_id`
   exists in the manifest, no evidence fields present, SHA match. Invalid ⇒ rejected whole.
4. The report is re-rendered with the validated overlay ("enriched exact-SHA report").

### Flow C — stale/force-push
1. Reviewer opens a report; the page shows `head 183f168e…` and a "verify freshness" affordance
   (stage 4 service: a live check; stage 1–3 static: instructions + last-generated timestamp).
2. If the PR was force-pushed, the old report remains valid *for its SHA* and is marked stale by
   the index page, which always points at the newest known head. Old reports are never edited.

---

## 3. Architecture

### 3.1 Component overview

```
                       ┌──────────────────────────────────────────────┐
                       │ Stage 1 (CLI, deterministic)                 │
 git mirrors           │                                              │
 ┌──────────────┐      │  ┌────────────┐   ┌────────────┐             │
 │ bitcoin.git  │──────┼─▶│  resolver  │──▶│  matcher   │──┐          │
 │ dash.git     │──────┼─▶│ (mapping)  │   │ (diff-of-  │  │          │
 │ + PR refs    │      │  └────────────┘   │   diffs)   │  ▼          │
 └──────────────┘      │                   └────────────┘ manifest.json
                       │                                     │        │
                       │                   ┌────────────┐    │        │
                       │                   │  renderer  │◀───┘        │
                       │                   └────────────┘             │
                       │                        │                     │
                       └────────────────────────┼─────────────────────┘
                                                ▼
                              reports/<repo>/pr-<n>/<head-sha>/index.html
                                                ▲
        ┌────────────┐    annotations.json      │
        │ agents /   │───────▶┌───────────┐─────┘ (re-render with overlay)
        │ policy     │        │ validator │
        └────────────┘        └───────────┘
             Stage 2/3 (annotation overlay, separately privileged)
```

Components (all stage-1 pieces are one Python package, `scripts/backport_delta/`):

| Component | Responsibility | Determinism |
|---|---|---|
| **fetcher** | Maintain local bare mirrors of `bitcoin/bitcoin` and `dashpay/dash` (+fork PR refs: `refs/pull/*/head`). Git protocol only. | n/a (network), but records exact SHAs fetched |
| **resolver** | Map each Dash PR commit → upstream PR group (trailers → subject fallback → unmapped). Resolve upstream PR N → upstream merge commit SHA. | Pure given refs |
| **extractor** | Produce normalized per-file, per-hunk diff structures for both sides via `git diff-tree` / `git cat-file` plumbing. | Pure |
| **matcher** | Pair files and hunks across the two patches; classify; compute intraline token ops; assign stable IDs. | Pure; stable tie-breaking (§5) |
| **manifest writer** | Emit `manifest.json` (sorted keys, canonical JSON, schema-versioned). | Byte-stable |
| **renderer** | Emit self-contained static HTML from manifest (+ optional validated annotations). All data HTML-escaped; no remote resources. | Pure |
| **validator** | Schema-check `annotations.json`; enforce overlay-only rules; reject on any violation. No LLM. | Pure |
| **publisher** (stage 3+) | Copy rendered directory to hosting. Separate credential set from generator. | n/a |
| **service** (stage 4) | Paste-a-URL wrapper: queue → generator → static hosting. | n/a |

### 3.2 Data flow (exact)

Input: `(dash_repo, pr_number)`.

1. `fetcher`: `git fetch origin refs/pull/<n>/head` in the dash mirror; record `head_sha`.
   `git merge-base upstream_base head_sha` → `base_sha` (upstream base = PR's declared base branch
   from GitHub metadata; metadata is used *only* for base branch name + PR number, never for patch
   content — GitHub's generated `.patch`/`.diff` endpoints are explicitly not used, see D7).
2. `resolver`, for each commit `c` in `git rev-list --reverse base_sha..head_sha` (first-parent;
   a PR branch is linear in the Dash squash convention; merge commits inside the range ⇒ error state E3,
   except a merge that only brings the target base branch into the PR head, which is excluded):
   - Parse trailers (`git interpret-trailers --parse`); accept `Backport-Of:`/`Backported-From:`
     (see D8) with value `bitcoin/bitcoin#NNNNN` or a full upstream commit SHA.
   - Fallback: subject regexes, in priority order:
     `^Merge bitcoin/bitcoin#(\d+)`, `^Merge #(\d+):` (bitcoin-era),
     `^backport:? .*bitcoin#(\d+)` (supplemental/adaptation commits → *supplement* role),
     `^(partial )?backport:? Merge bitcoin(?:/bitcoin)?#(\d+)`.
   - Two commits claiming the *same* upstream PR with role=primary, or one commit matching two
     regex captures with different PR numbers ⇒ **unmapped** (ambiguity is never guessed).
   - Result: ordered list of **groups**: `{upstream_pr, primary_commit, supplements[]}` and
     ungrouped commits (each its own `unmapped` group). Supplements attach to the nearest
     *preceding* primary whose PR number they name; a supplement naming a PR not present in the
     branch ⇒ unmapped group with reason.
3. `resolver`, upstream side, per group: in the bitcoin mirror,
   `git log --merges --first-parent --grep='^Merge bitcoin/bitcoin#N\b' --grep='^Merge #N\b' master`
   (fixed-string PR-number match, anchored). Exactly one hit required; zero or >1 ⇒ group state
   `upstream-unresolved` (rendered as an error state, never guessed). Record `merge_sha`,
   `merge_parent1`, and the upstream patch range `merge^1...merge`.
4. `extractor`: for each side produce `FilePatch[]`:
   - Upstream: `git diff-tree -r -M --no-color --unified=3 -p merge^1 merge`, parsed from plumbing
     output, *not* porcelain `git show`.
   - Dash primary: `git diff-tree -r -M -p commit^ commit`. Supplements are extracted separately
     and rendered as their own sub-section of the group (never merged into the primary's patch —
     merging would fabricate a combined diff nobody authored; see D5).
   - Context lines are kept (needed for full-context toggle) but excluded from matching input.
5. `matcher` (§5) → `differences[]` with stable IDs, per-group and per-file summary counts.
6. `manifest writer` → canonical JSON. `renderer` → static HTML embedding the manifest verbatim.
7. Stage 2/3: agents read the manifest, write `annotations.json`; `validator` gates it;
   `renderer` re-runs with `--annotations validated.json` producing the enriched report *in a new
   output directory for the same SHA* (`.../<head-sha>/r2/`), leaving `r1` intact (immutability
   includes render revisions; the SHA directory's index pointer file names the latest revision).

### 3.3 Repository layout of outputs

```
reports/
  index.html                      # lists PRs, newest head per PR, stale flags
  pastapastapasta-dash/
    pr-50/
      index.json                  # {heads: [{sha, generated_at, revisions:[r1,r2]}]}
      183f168ef9d32a809fed0f8b51002f01bfb2bb77/
        manifest.json             # deterministic evidence (canonical)
        annotations/              # zero or more validated overlay files
          claude-opus.r2.json
        r1/index.html             # evidence-only render
        r2/index.html             # enriched render (evidence + overlay)
```

---

## 4. Mapping resolution (commit → upstream PR)

Precedence (hard-ordered; first hit wins; later evidence never overrides earlier):

1. **Explicit trailer** (preferred; to be adopted in the backport orchestrator):
   `Backport-Of: bitcoin/bitcoin#25667` or `Backport-Of: <40-hex upstream sha>`.
   Multiple `Backport-Of` trailers on one commit ⇒ ambiguous ⇒ unmapped (Dash convention is one
   upstream PR per squashed commit; a multi-PR commit like `Merge #7431: backport: Merge
   bitcoin#25077, 26533` on develop is exactly why ambiguity must surface, not resolve silently).
2. **Subject parse** (fallback, covers the existing corpus): patterns in §3.2 step 2.
3. **Body parse** (last resort): a single unambiguous `bitcoin/bitcoin#NNNNN` reference in the
   body *and* subject beginning with `backport`/`Merge`. Two distinct PR numbers in body ⇒ unmapped.
4. Otherwise: **unmapped**, with `mapping_evidence` recording every candidate considered and why
   it was rejected. Unmapped is a first-class rendered state, not an error.

Supplemental commits (fixture: `ea68d3b2ed0 backport: adapt Dash chainstate init and tests for
bitcoin#25667`) resolve via the same precedence but are assigned `role: "supplement"` because the
subject starts with `backport: adapt`/`backport: fix`/similar non-`Merge` forms. A supplement's
diff has **no upstream counterpart by definition**: all its hunks are deterministically
`dash-only`. That is correct and expected — the overlay layer is where "this dash-only code is a
legitimate adaptation" gets said.

Upstream PR → merge commit resolution is §3.2 step 3. **Why merge commits:** the Dash squashed
commit corresponds to the *entire* upstream PR effect, so the upstream patch must be
`merge^1...merge` (full first-parent effect), not any individual upstream child commit. This is
also why `git range-diff` alone is insufficient: range-diff pairs *commits* 1:1, but here one Dash
commit maps to an upstream *merge of k commits*; range-diff would pair the Dash commit with at
most one upstream child and mark the rest lost. (Constraint acknowledged; see D2.)

---

## 5. Deterministic matching algorithm (diff-of-diffs)

### 5.1 Problem

Traditional `interdiff` assumes both patches apply to near-identical bases; across
bitcoin-master-at-2022 vs dash-develop-at-2026 it produces noise dominated by context drift.
`git range-diff` compares commit series, not squash-vs-merge. We need a matcher that:
(a) is insensitive to context-line drift, (b) tolerates systematic renames
(`bitcoin`→`dash`, `CChainState`→`Chainstate` era differences), (c) never produces different
output for the same input (stable tie-breaking), and (d) has an **exact/raw mode** with zero
normalization for auditing the matcher itself.

### 5.2 Definitions

For each side S ∈ {U (upstream), D (dash)} and file F, the extractor yields hunks; each hunk is
reduced to its **change signature**: the ordered list of removed lines and added lines
(context excluded). Two normalization profiles:

- **`normalized` (default):** per line: strip trailing whitespace; collapse internal runs of
  spaces/tabs to one space **outside of string literals** (lexer-free heuristic: split on `"`,
  even segments collapse, odd segments verbatim — deterministic and cheap, documented as
  heuristic); apply the **token map** (below) to the *upstream* side only.
- **`raw`:** the bytes of the line, verbatim. No token map.

**Token map:** a versioned, checked-in, ordered list of exact string substitutions applied to
upstream lines before comparison, e.g. `CChainState→Chainstate` (only for groups *after* the
24513 rename commit in the same PR — the map is applied per-group with an explicit
`applies_from_group` guard listed in the manifest), `BITCOIND→DASHD` etc. The map used is
embedded in the manifest (`matcher.token_map_version` + full contents) so results are reproducible
and auditable. The map is data, not code; changing it changes manifest hashes (new report).

### 5.3 File pairing

1. Exact path match.
2. Else apply the **path map** (versioned like the token map; e.g. `src/util/system.h`
   equivalences if Dash lags upstream file moves), then exact match.
3. Else use git's own rename detection *within each side's patch* (`-M` similarity from
   `diff-tree`), pairing U's `old→new` with D's `old→new` when either endpoint matches.
4. Unpaired files ⇒ every hunk in them is `upstream-only` / `dash-only` respectively.
No fuzzy content-based file pairing (nondeterminism risk); anything cleverer belongs in the
overlay layer as a *suggestion*, never in evidence.

### 5.4 Hunk pairing within a paired file

Let `U = [u1..um]`, `D = [d1..dn]` be the hunks (document order). Score every pair:

```
score(u,d) = 0.5 * J(removed(u), removed(d))
           + 0.5 * J(added(u),  added(d))          # J = Jaccard over normalized-line multisets
```

Pairs with `score < 0.30` are discarded (threshold is a manifest-recorded constant; chosen so a
pure context-drift pair — different removed lines, different added lines — cannot pair; to be
tuned in stage 1 experiments and versioned as `matcher.params_version`).

**Stable greedy assignment:** sort candidate pairs by
`(-score, u.index, d.index)` — i.e. descending score; ties broken by upstream hunk order, then
dash hunk order (both are document positions, fully deterministic — no hash-order, no float
ambiguity: score comparison is cross-multiplied integer arithmetic, **no floating point**).
Greedily accept pairs whose `u` and `d` are both unassigned. Crossing pairs are allowed but
flagged (`ordering: "crossed"`) since hunk reordering across a backport is itself review-worthy.

Result classes per hunk:
- paired + signatures equal under active profile ⇒ **identical**
- paired + not equal ⇒ **different** (with intraline token ops computed by
  `difflib.SequenceMatcher` over tokens — split on C++ identifier boundaries
  `[A-Za-z_][A-Za-z0-9_]*|::|->|\S` — deterministic, stdlib; autojunk disabled)
- unpaired in U ⇒ **upstream-only**
- unpaired in D ⇒ **dash-only**
- file/group level failures (unresolved upstream merge, ambiguous mapping) ⇒ **unmapped**

`identical` is profile-relative: a hunk identical under `normalized` but not under `raw` is
labeled `identical` with `raw_equal: false`, and the UI's raw toggle re-derives the display from
the stored raw signatures (both profiles' verdicts are precomputed into the manifest; the UI never
computes classifications).

### 5.5 Stable difference IDs

```
id = "bd1:" + sha256(
        schema_version + "\0" +
        upstream_pr_or_"none" + "\0" +
        role + "\0" +                       # primary|supplement
        file_pair_key + "\0" +              # "U:path\0D:path" ("-" when absent)
        raw_signature(U hunk or "") + "\0" +
        raw_signature(D hunk or "")
     )[:16 hex]
```

Content-derived (raw signatures, not normalized ⇒ ID survives token-map version bumps only when
actual content is unchanged), position-independent (no line numbers ⇒ survives context drift in
*other* hunks), and collision-scoped (two textually identical differences in different files or
PR groups get distinct IDs; two identical ones in the same file+group are genuinely the same
difference repeated — disambiguated by an `occurrence` ordinal appended for the 2nd+: `#2`).
Annotations reference these IDs; a force-push that doesn't touch a hunk keeps its ID, so
annotations can be *proposed* for carry-forward to the new report — but carried annotations are
re-validated against the new manifest and marked `carried_from: <old_head_sha>`.

### 5.6 Exact/raw mode

`--raw` disables the token map, path map, and whitespace normalization everywhere. The manifest
always contains both profiles' verdicts (storage cost is just the two boolean verdicts plus one
shared raw signature store), so the UI toggle is instant and offline. Raw mode exists so the
matcher can never *hide* a real difference behind normalization: any `identical`-normalized /
`different`-raw hunk renders with a subtle badge (`≈ normalized match`) even in default view.

### 5.7 Failure modes (deterministic layer)

| Code | Condition | Manifest representation | UI |
|---|---|---|---|
| E1 | upstream PR merge commit not found / multiple | group `state: "upstream-unresolved"` | error card w/ exact grep command shown |
| E2 | commit unmapped (no/ambiguous evidence) | group `state: "unmapped"` + `mapping_evidence` | unmapped card, evidence listed |
| E3 | merge commit inside PR range | run `state: "error"`, code E3 | report-level error banner, no partial silence |
| E4 | fetch failure / missing object | run `state: "error"`, code E4 + object id | banner |
| E5 | binary or >1 MiB file in patch | file `state: "skipped-binary"/"skipped-oversize"` | file card with reason, raw `git` command to inspect |
| E6 | annotation file invalid | annotations rejected wholesale; report renders evidence-only + `overlay_status: rejected(reason)` | overlay banner |
| E7 | head SHA at render time ≠ manifest SHA | render refuses | n/a (generator bug guard) |

Partial success is explicit: a report with one E1 group still renders the other groups; the
summary bar shows `1 group unresolved`. Nothing is silently dropped (no-silent-caps principle).

---

## 6. Annotation overlay (agents/policy)

- Producers: review agents (Claude/Codex lanes), `review_policy.py`-style deterministic policy
  rules (e.g. "dash-only hunk in `src/evo/` inside a supplement ⇒ suggest label adaptation").
  Each producer writes its own file; overlays are attributed, never merged anonymously.
- An annotation may only: attach `judgment` (`adaptation | workaround | missing-prereq |
  regression-risk | question | note`), `confidence`, `rationale_md`, `refs[]` to differences
  by ID; propose group-level summaries; propose `suggested_upstream_prs[]`.
- An annotation may **not**: create/remove/reorder differences, alter counts, supply patch text,
  or change any evidence field. The validator enforces this structurally: the annotation schema
  simply *has no fields* for evidence, and unknown fields are a validation error
  (`additionalProperties: false`). Renderer renders overlay chips exclusively from validated
  files and evidence exclusively from the manifest — two disjoint code paths to the DOM.
- Removability: single UI toggle; also `r1/` render never includes overlays at all.
- `rationale_md` is rendered as **plain text** (no markdown engine in stage 1–3; the `_md` suffix
  is aspirational for a later sanitizing renderer) and escaped like all other untrusted content.

Sequencing contract (per the staged plan): deterministic artifact exists first; agents consume it;
annotations validate against it; only then does an enriched exact-SHA report exist.

The judgment vocabulary intentionally mirrors `skills/backport-review/SKILL.md`: its
adaptation-vs-workaround test ("different because Dash does something differently, or because
Dash doesn't have something yet?") and its classify-by-origin prereq principle are exactly what
annotation producers apply to `differences[]`; `missing-prereq` annotations carry
`suggested_upstream_prs[]` so the gate's "NEEDS PREREQS" verdict is machine-derivable.

---

## 7. Recommended implementation stack

**Language: Python 3 (stdlib-only), as `scripts/backport_delta/` in the workspace.**
Rationale: the entire existing orchestration surface (`backport_orchestrate.py`,
`review_state.py`, `review_policy.py`, `review_poster.py`) is stdlib-only Python 3 invoked by
cron and skills; the generator must slot into `review-coordinator` and the backport gate without
a new toolchain. Specifically:

- git access: `subprocess` → `git` plumbing (`rev-list`, `diff-tree`, `cat-file`,
  `interpret-trailers`, `for-each-ref`). No GitPython/pygit2 (native deps, another failure
  surface, and plumbing output is already stable/documented).
- diffing: signatures via our own hunk parser (diff-tree `-p` format is stable); intraline via
  `difflib.SequenceMatcher` (deterministic with `autojunk=False`).
- JSON: `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False)` → canonical.
- HTML: a small template module with a single `esc()` choke point (`html.escape`, quote=True).
  No Jinja (dependency) — the renderer emits one HTML file embedding `manifest.json` in a
  `<script type="application/json">` island (JSON-escaped `</`), plus a static JS/CSS payload
  that is part of the codebase, not derived from data.
- schema validation: hand-rolled structural validator (stdlib; ~200 lines) rather than
  `jsonschema` dep; the JSON Schema files in `SCHEMA.md` remain the normative spec and are used
  in CI where deps are allowed.
- GitHub metadata (PR base branch, head SHA cross-check): `gh api` subprocess, already the
  house pattern; used for metadata only, never patch content.

Explicitly rejected: Node/TS generator (foreign to pipeline), rust (build overhead unjustified for
I/O-bound git text processing), GitHub `.patch` endpoints as input (D7).

---

## 8. Hosting & deployment

- **Stage 1–3:** output directory `reports/` in the workspace; served locally
  (`python3 -m http.server` or direct `file://` — report is fully self-contained, zero remote
  fetches, works offline) and optionally published to a private GitHub Pages branch of a
  dedicated repo (`thepastaclaw/backport-reports`) by the **publisher** step.
- **Publisher privilege separation:** the generator runs with read-only git access and no GitHub
  write credentials. The publisher is a separate invocation (separate cron entry / separate
  token scoped to the reports repo only) that copies *already-rendered* directories. A compromised
  or prompt-injected annotation agent can therefore at worst produce a rejected overlay file — it
  never holds publish credentials, and the validator sits between it and the renderer.
- **Immutability enforcement:** publisher refuses to overwrite an existing `<head-sha>/rN/` path
  (compare-and-fail, not compare-and-replace). New render revision ⇒ next `rN`.
- **Stage 4 service:** small queue worker wrapping the same CLI: paste a PR URL, job fetches into
  a per-job bare mirror namespace, renders, uploads to static hosting behind auth. No new
  architecture — the CLI *is* the engine (staged plan, §12). The service never checks out
  worktrees and never runs anything from the fetched repos (git transport + plumbing only), so
  arbitrary-PR ingestion adds no code-execution surface beyond git itself (kept patched).

---

## 9. Security

Threat model: PR branches, commit messages, file paths, and file contents are **attacker
controlled** (anyone can open a PR). Annotation files are **semi-trusted** (our agents, but
prompt-injectable via PR content — treat as untrusted for rendering purposes).

1. **No code execution from PRs.** Only git plumbing against bare mirrors. Never `checkout`,
   never build, never run hooks (`git -c core.hooksPath=/dev/null -c core.fsmonitor=false`,
   bare mirrors have no worktree; `--no-replace-objects` to ignore replace refs; mirrors created
   with `git init --bare` + explicit `fetch`, no `clone` of untrusted URLs — remotes are pinned
   to the two canonical repos + the fork under review, by allowlist).
2. **Escaping:** every string that originates in git objects or annotations passes through the
   single `esc()` choke point before HTML. The embedded JSON island escapes `</` and U+2028/9.
   CSP meta tag: `default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-<hash of the
   one static script>'; img-src data:`. No external fonts/CDNs. Report JS never uses
   `innerHTML` with data (textContent + createElement only).
3. **pull_request_target / CI:** if generation ever runs in GitHub Actions, it runs on
   `pull_request` (unprivileged, no secrets) producing an artifact; a separate
   `workflow_run`-triggered privileged job publishes the artifact **after** re-validating that
   the artifact's recorded head SHA matches the triggering PR head and that the artifact contains
   only expected file types (html/json). Never `pull_request_target` with PR-controlled ref
   checkout; the privileged job checks out only trusted `main` tooling.
4. **Path safety:** output paths are built from `owner-repo` (allowlisted charset `[a-z0-9-]`),
   PR number (int), and head SHA (40-hex validated) — attacker-controlled branch/file names never
   become filesystem paths; file names appear only as escaped display strings inside HTML/JSON.
5. **Resource bounds:** per-file 1 MiB / per-report 200-file caps (E5, explicit in UI);
   generator wall-clock timeout; mirrors on a dedicated disk quota.
6. **Provenance integrity:** manifest embeds `generator_version` (git SHA of tooling),
   token/path map versions, and full command provenance per group, so any report can be
   re-derived and byte-compared.

---

## 10. Observability

- Generator emits one structured JSON log line per phase (fetch/resolve/extract/match/render)
  to `logs/backport-delta/<date>.jsonl` — same pattern as existing pipeline logs; includes
  timings, object counts, cache hits, and the E-codes raised.
- Each report's `manifest.json` doubles as the observability record for *content* (counts per
  class per group are queryable with `jq` across `reports/**/manifest.json`).
- Heartbeat integration: a `heartbeat/backport-delta.md` check (stage 3) asserting: newest report
  per open backport PR is ≤ N hours behind the PR head (via `gh` metadata), publisher error count
  zero, disk quota headroom. Failures surface through the existing heartbeat escalation path.
- Metrics that matter (reviewed weekly, not dashboards for their own sake): % hunks identical
  (normalized) across recent backports (matcher health — a sudden drop = token map rot),
  unmapped-group rate (convention drift), annotation rejection rate (agent contract health).

---

## 11. Testing strategy

1. **Golden-manifest tests (core).** Fixture git repos built *in the test* by scripted
   `git commit-tree` plumbing (no binary fixtures, no network): synthetic upstream+dash pairs
   covering: identical backport, token-map-only differences, dropped hunk (upstream-only),
   added guard (dash-only), supplemental commit, ambiguous double-mapping, missing upstream
   merge, crossed hunks, binary file, oversize file. Assert byte-identical manifests
   (canonical JSON) against checked-in goldens. Any intentional matcher change ⇒ golden bump in
   the same commit (reviewable diff of behavior).
2. **Determinism harness.** Run generator twice (fresh process, shuffled `PYTHONHASHSEED`),
   assert byte equality; run under `LC_ALL=C` and a UTF-8 locale, assert equality.
3. **Property tests (stdlib `random` with fixed seeds).** Random line-multiset perturbations:
   classification must be stable under hunk reordering of the *other* file; IDs must not change
   when unrelated hunks change.
4. **Real-corpus regression (stage 2).** Nightly: regenerate manifests for the fixture PR #50 SHA
   and 3–5 historical dashpay/dash backport PRs at pinned SHAs; diff against stored goldens.
   Network-dependent, so isolated from unit CI.
5. **Validator tests.** Adversarial annotation files: extra fields, unknown IDs, evidence
   smuggling (`differences` key present), wrong SHA, huge strings — all must reject wholesale.
6. **Renderer/XSS tests.** Fixture repo with hostile content: file named
   `<img src=x onerror=alert(1)>.cpp`, commit subject with `</script>`, hunk containing
   `<script>` and U+2028. Assert rendered HTML contains only escaped forms; run report through a
   headless DOM (stage 3, optional puppeteer in CI-with-deps) asserting zero console errors and
   zero executed injected scripts.
7. **UI prototype validation** is manual (this stage); production UI gets Playwright smoke tests
   in stage 3 (keyboard nav, filter counts consistent with manifest counts).

---

## 12. Staged implementation plan

| Stage | Deliverable | Definition of done |
|---|---|---|
| **1. Deterministic CLI** | `backport_delta.py report <repo>#<pr>` → `manifest.json` + evidence-only static report (`r1`) | Golden tests green; determinism harness green; PR #50 report renders all 4 groups + supplement correctly; E1–E5 states exercised on synthetic fixtures |
| **2. Agents consume** | Manifest handed to review lanes; annotation schema + validator; agents emit `annotations.json` | Backport gate and review-coordinator read manifest instead of ad-hoc diffing for the "compare vs upstream" step; validator rejects adversarial fixtures |
| **3. Enriched report + publish** | `r2` enriched render; publisher with separate credentials; heartbeat check | Immutability enforced (overwrite refused); overlay toggle verified; XSS suite green |
| **4. Paste-a-URL service** | Queue worker + auth'd static hosting; index page freshness/stale marking | Arbitrary allowlisted-repo PR URL → report ≤ 5 min; stale marking on force-push observed |

Each stage lands behind the existing quality gates (code-review-validator, code-simplifier) and,
because stage 1 output feeds a publication-adjacent pipeline, the backport-reviewer gate rules in
CLAUDE.md continue to apply unchanged to any *backport content* it touches (the tool itself is not
a backport and follows normal review).

---

## 13. Architectural decisions & tradeoffs

- **D1 — Diff-of-diffs on change signatures, not interdiff.** Interdiff over divergent bases
  drowns signal in context drift. We compare only removed/added line multisets per hunk.
  Tradeoff: we lose interdiff's line-precise "the patch changed *here*" within context; intraline
  token ops on paired hunks recover most of it.
- **D2 — Upstream side is always the merge's first-parent effect.** Because Dash squashes whole
  upstream PRs (`Merge bitcoin/bitcoin#N` one-commit convention), commit-series tools
  (range-diff) mismatch structurally. Tradeoff: per-child-commit granularity of the upstream PR
  is not shown; deemed acceptable — Dash review operates at PR granularity (per the
  backport-review skill), and a drill-down link to upstream child commits is provenance metadata.
- **D3 — Greedy integer-scored matching with document-order tie-breaks**, not optimal assignment
  (Hungarian). Optimal assignment can flip globally on tiny score changes (instability across
  regenerations after trivial rebases) and is harder to explain to a reviewer. Greedy+stable
  order is predictable, explainable ("highest similarity wins; ties go top-down") and O(m·n)
  which is fine at hunk counts (≤ a few hundred). Tradeoff: rare suboptimal pairings; mitigated
  by the crossed/low-score flags and raw mode.
- **D4 — Both normalization profiles precomputed; UI computes nothing.** Keeps the UI a pure
  presentation layer, keeps all classification server-side/deterministic, makes the raw toggle
  instant offline. Tradeoff: bigger manifest (~1.5×); acceptable (reports are per-PR, not global).
- **D5 — Supplements rendered as sibling sections, never fused into the primary patch.**
  Fusing would synthesize a diff no one authored and break "evidence = git objects". Tradeoff:
  reviewer mentally joins primary+supplement; UI mitigates by grouping them under one commit-rail
  entry with shared summary counts.
- **D6 — Annotations are files keyed by stable IDs, validated structurally, rendered from a
  disjoint code path.** This is the enforcement mechanism for "AI can never modify evidence" —
  it's not a policy statement, it's an information-flow property of the renderer.
- **D7 — GitHub patch/diff endpoints are never canonical.** They are lossy (rename/copy info,
  encoding normalization), rate-limited, and mutable in format. Canonical inputs are git objects
  fetched over git transport; `gh` is used for PR metadata only (base branch name, head SHA
  cross-check) and even that is cross-checked against `refs/pull/<n>/head`.
- **D8 — Trailers preferred, subjects grandfathered.** New orchestrator commits will add
  `Backport-Of:` trailers (one-line change in `backport_orchestrate.py`, out of scope here);
  the resolver's subject fallback keeps the historical corpus working. Ambiguity is *always*
  unmapped rather than best-guessed — a wrong mapping is worse than a missing one in a review
  tool.
- **D9 — Immutable by head SHA with render revisions (`rN`).** Separating *evidence identity*
  (SHA) from *presentation iterations* (rN) lets overlay updates land without violating
  immutability or conflating "code changed" with "annotations arrived".
- **D10 — Stdlib-only Python.** Matches every existing script the team (and crons) already run;
  zero new deployment surface. Tradeoff: hand-rolled schema validation and HTML emission;
  bounded, well-tested code (~2–3k lines total est.) considered cheaper than dependency
  management inside this workspace.
