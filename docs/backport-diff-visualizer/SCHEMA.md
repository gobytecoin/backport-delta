# backport-delta — Data Schemas (normative)

> Companion to `DESIGN.md` in this package. Schema draft: JSON Schema 2020-12.
> Two documents exist. They are produced by different actors, validated by different rules,
> and rendered by disjoint code paths:
>
> 1. **Manifest** (`bd-manifest/1`) — deterministic evidence. Written only by the generator.
> 2. **Annotations** (`bd-annotations/1`) — semantic judgment overlay. Written by agents/policy.
>
> **Separation invariant (the whole point):** the annotations schema contains **no field that can
> carry evidence** — no patch text, no hunks, no lines, no counts, no classes, no file lists.
> Annotations reference evidence **only** by `difference_id` and group key. With
> `additionalProperties: false` at every level, an annotation file that attempts to smuggle
> evidence (e.g. a `differences` key, a `patch` field, a `hunk` object) is a structural schema
> violation and the whole file is rejected (E6). The renderer draws evidence exclusively from the
> manifest and overlay chips exclusively from validated annotation files; there is no code path by
> which annotation content becomes diff content in the DOM.

---

## 1. Manifest schema (`bd-manifest/1`)

Canonical serialization: `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.
Same inputs ⇒ byte-identical file.

`dash-only` is a legacy manifest/1 wire value. Renderers should label it using the target's
name (for example, `GoByte-only` for `gobytecoin/gobyte`), without changing the stored class or
`dash_only` count key.

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "bd-manifest-1.schema.json",
  "title": "backport-delta manifest",
  "type": "object",
  "additionalProperties": false,
  "required": ["schema_version", "run", "source", "generator", "matcher", "groups", "summary"],
  "properties": {
    "schema_version": { "const": "bd-manifest/1" },

    "run": {
      "type": "object",
      "additionalProperties": false,
      "required": ["state", "generated_at"],
      "properties": {
        "state": { "enum": ["ok", "partial", "error"] },
        "error_code": { "enum": ["E3", "E4"] },
        "error_detail": { "type": "string" },
        "generated_at": { "type": "string", "format": "date-time" }
      }
    },

    "source": {
      "type": "object",
      "additionalProperties": false,
      "required": ["repo", "pr", "head_sha", "base_branch", "base_sha"],
      "properties": {
        "repo": { "type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$" },
        "pr": { "type": "integer", "minimum": 1 },
        "head_sha": { "type": "string", "pattern": "^[0-9a-f]{40}$" },
        "base_branch": { "type": "string" },
        "base_sha": { "type": "string", "pattern": "^[0-9a-f]{7,40}$" },
        "base_sha_status": { "enum": ["verified", "abbreviated-as-recorded"] }
      }
    },

    "generator": {
      "type": "object",
      "additionalProperties": false,
      "required": ["version"],
      "properties": {
        "version": { "type": "string", "description": "git SHA of the tooling, or fixture tag" },
        "fixture_note": { "type": "string", "description": "present only on hand-built fixtures; production manifests never set this" }
      }
    },

    "matcher": {
      "type": "object",
      "additionalProperties": false,
      "required": ["params_version", "score_threshold", "token_map_version", "token_map", "path_map_version", "path_map"],
      "properties": {
        "params_version": { "type": "string" },
        "score_threshold": { "type": "string", "pattern": "^[0-9]+/[0-9]+$", "description": "rational, e.g. \"3/10\" — no floats anywhere (D3)" },
        "token_map_version": { "type": "string" },
        "token_map": {
          "type": "array",
          "items": {
            "type": "object",
            "additionalProperties": false,
            "required": ["from", "to"],
            "properties": {
              "from": { "type": "string" },
              "to": { "type": "string" },
              "applies_from_group": { "type": "string", "description": "group key gating era-dependent substitutions (§5.2)" }
            }
          }
        },
        "path_map_version": { "type": "string" },
        "path_map": {
          "type": "array",
          "items": {
            "type": "object",
            "additionalProperties": false,
            "required": ["upstream", "dash"],
            "properties": { "upstream": { "type": "string" }, "dash": { "type": "string" } }
          }
        }
      }
    },

    "groups": { "type": "array", "items": { "$ref": "#/$defs/group" } },

    "summary": {
      "type": "object",
      "additionalProperties": false,
      "required": ["groups_total", "groups_ok", "groups_unmapped", "groups_upstream_unresolved", "counts"],
      "properties": {
        "groups_total": { "type": "integer" },
        "groups_ok": { "type": "integer" },
        "groups_unmapped": { "type": "integer" },
        "groups_upstream_unresolved": { "type": "integer" },
        "counts": { "$ref": "#/$defs/classCounts" }
      }
    }
  },

  "$defs": {
    "classCounts": {
      "type": "object",
      "additionalProperties": false,
      "required": ["identical", "different", "upstream_only", "dash_only", "unmapped"],
      "properties": {
        "identical": { "type": "integer", "minimum": 0 },
        "different": { "type": "integer", "minimum": 0 },
        "upstream_only": { "type": "integer", "minimum": 0 },
        "dash_only": { "type": "integer", "minimum": 0 },
        "unmapped": { "type": "integer", "minimum": 0 }
      }
    },

    "group": {
      "type": "object",
      "additionalProperties": false,
      "required": ["key", "state", "commits"],
      "properties": {
        "key": { "type": "string", "description": "\"bitcoin#NNNNN\", \"dash#NNNNN\", \"dash:<sha12>\", or \"unmapped:<target-sha12>\"" },
        "state": { "enum": ["ok", "unmapped", "upstream-unresolved"] },
        "upstream_pr": { "type": "integer" },
        "upstream_title": { "type": "string" },
        "upstream": {
          "type": "object",
          "additionalProperties": false,
          "required": ["resolution_method", "resolution_command", "verified"],
          "properties": {
            "merge_sha": { "type": ["string", "null"], "pattern": "^[0-9a-f]{40}$" },
            "merge_parent1": { "type": ["string", "null"], "pattern": "^[0-9a-f]{40}$" },
            "resolution_method": { "enum": ["merge-log-grep", "trailer-sha", "commit-sha", "unresolved"], "description": "commit-sha is a Dash upstream commit referenced directly in a GoByte backport subject or body" },
            "resolution_command": { "type": "string", "description": "exact command a reviewer can rerun" },
            "verified": { "type": "boolean", "description": "false ⇒ UI shows an amber 'unverified upstream SHA' badge; provenance not yet confirmed against a bitcoin mirror" },
            "candidates": { "type": "array", "items": { "type": "string" }, "description": "present when unresolved: the 0 or 2+ SHAs found" }
          }
        },
        "mapping_evidence": {
          "type": "array",
          "description": "every candidate mapping considered and its accept/reject reason; required when state=unmapped",
          "items": {
            "type": "object",
            "additionalProperties": false,
            "required": ["source", "value", "outcome"],
            "properties": {
              "source": { "enum": ["trailer", "subject", "body"] },
              "value": { "type": "string" },
              "outcome": { "type": "string" }
            }
          }
        },
        "commits": {
          "type": "array",
          "minItems": 1,
          "items": {
            "type": "object",
            "additionalProperties": false,
            "required": ["sha", "role", "subject"],
            "properties": {
              "sha": { "type": "string", "pattern": "^[0-9a-f]{7,40}$" },
              "role": { "enum": ["primary", "supplement", "unmapped"] },
              "subject": { "type": "string" }
            }
          }
        },
        "files": {
          "type": "array",
          "items": {
            "type": "object",
            "additionalProperties": false,
            "required": ["state"],
            "properties": {
              "upstream_path": { "type": ["string", "null"] },
              "dash_path": { "type": ["string", "null"] },
              "state": { "enum": ["ok", "skipped-binary", "skipped-oversize"] },
              "skip_reason": { "type": "string" },
              "inspect_command": { "type": "string", "description": "raw git command to inspect a skipped file" }
            }
          }
        },
        "differences": { "type": "array", "items": { "$ref": "#/$defs/difference" } },
        "counts": { "$ref": "#/$defs/classCounts" }
      }
    },

    "hunk": {
      "type": "object",
      "additionalProperties": false,
      "required": ["header", "removed_raw", "added_raw"],
      "properties": {
        "header": { "type": "string", "description": "@@ line from git diff-tree -p output" },
        "removed_raw": { "type": "array", "items": { "type": "string" } },
        "added_raw": { "type": "array", "items": { "type": "string" } },
        "removed_norm": { "type": "array", "items": { "type": "string" }, "description": "OMITTED when byte-equal to removed_raw (canonical-form rule)" },
        "added_norm": { "type": "array", "items": { "type": "string" }, "description": "OMITTED when byte-equal to added_raw" },
        "context_before": { "type": "array", "items": { "type": "string" } },
        "context_after": { "type": "array", "items": { "type": "string" } }
      }
    },

    "difference": {
      "type": "object",
      "additionalProperties": false,
      "required": ["id", "class", "role", "provenance"],
      "properties": {
        "id": { "type": "string", "pattern": "^bd1:[0-9a-f]{16}(#[0-9]+)?$" },
        "class": { "enum": ["identical", "different", "upstream-only", "dash-only", "unmapped"] },
        "role": { "enum": ["primary", "supplement"] },
        "upstream_path": { "type": ["string", "null"] },
        "dash_path": { "type": ["string", "null"] },
        "ordering": { "enum": ["in-order", "crossed"] },
        "raw_equal": { "type": "boolean", "description": "required when class=identical; identical+raw_equal:false renders the '≈ normalized match' badge" },
        "score": { "type": "string", "pattern": "^[0-9]+/[0-9]+$", "description": "pairing score as a rational; present on paired classes" },
        "upstream_hunk": { "$ref": "#/$defs/hunk" },
        "dash_hunk": { "$ref": "#/$defs/hunk" },
        "intraline": {
          "type": "array",
          "description": "SequenceMatcher opcodes over C++ tokens for class=different pairs",
          "items": {
            "type": "object",
            "additionalProperties": false,
            "required": ["op", "u", "d"],
            "properties": {
              "op": { "enum": ["equal", "replace", "delete", "insert"] },
              "u": { "type": "array", "items": { "type": "integer" }, "minItems": 2, "maxItems": 2 },
              "d": { "type": "array", "items": { "type": "integer" }, "minItems": 2, "maxItems": 2 }
            }
          }
        },
        "provenance": {
          "type": "object",
          "additionalProperties": false,
          "required": ["dash_command"],
          "properties": {
            "upstream_command": { "type": "string" },
            "dash_command": { "type": "string" }
          }
        }
      },
      "allOf": [
        { "if": { "properties": { "class": { "const": "identical" } } },
          "then": { "required": ["raw_equal", "upstream_hunk", "dash_hunk"] } },
        { "if": { "properties": { "class": { "const": "different" } } },
          "then": { "required": ["upstream_hunk", "dash_hunk"] } },
        { "if": { "properties": { "class": { "const": "upstream-only" } } },
          "then": { "required": ["upstream_hunk"], "not": { "required": ["dash_hunk"] } } },
        { "if": { "properties": { "class": { "const": "dash-only" } } },
          "then": { "required": ["dash_hunk"], "not": { "required": ["upstream_hunk"] } } }
      ]
    }
  }
}
```

### Manifest invariants (validator-enforced beyond schema)

- M1: for every group, `counts.<class>` equals the number of `differences[]` entries of that class
  in that group; `summary.counts` equals the per-group sums. Counts are derived, never authored.
- M2: every `id` unique across the whole manifest (occurrence ordinals `#2`, `#3`… make repeats unique).
- M3: `role: "supplement"` differences may only have class `dash-only` (supplements have no
  upstream counterpart by definition, DESIGN §4).
- M4: `state: "unmapped"` groups have `mapping_evidence` non-empty and no `upstream` object.
- M5: `state: "upstream-unresolved"` groups have `upstream.resolution_method: "unresolved"` and
  `merge_sha: null`; they carry no `differences[]`.
- M6: canonical JSON (sorted keys, no whitespace) — byte-comparable across regenerations.
- M7: `_norm` arrays are omitted when byte-equal to `_raw` (single canonical form; two ways to
  encode the same data would break byte-stability).

---

## 2. Annotations schema (`bd-annotations/1`)

One file per producer. Validated wholesale: any violation rejects the entire file (E6).

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "bd-annotations-1.schema.json",
  "title": "backport-delta annotation overlay",
  "type": "object",
  "additionalProperties": false,
  "required": ["schema_version", "producer", "manifest_head_sha", "annotations"],
  "properties": {
    "schema_version": { "const": "bd-annotations/1" },

    "producer": {
      "type": "object",
      "additionalProperties": false,
      "required": ["name", "kind"],
      "properties": {
        "name": { "type": "string", "maxLength": 128 },
        "kind": { "enum": ["agent", "policy", "human"] },
        "session": { "type": "string", "maxLength": 128 }
      }
    },

    "manifest_head_sha": { "type": "string", "pattern": "^[0-9a-f]{40}$" },
    "carried_from": { "type": "string", "pattern": "^[0-9a-f]{40}$" },

    "annotations": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["difference_id", "judgment", "confidence", "rationale_md"],
        "properties": {
          "difference_id": { "type": "string", "pattern": "^bd1:[0-9a-f]{16}(#[0-9]+)?$" },
          "judgment": { "enum": ["adaptation", "workaround", "missing-prereq", "regression-risk", "question", "note"] },
          "confidence": { "enum": ["high", "medium", "low"] },
          "severity": { "enum": ["high", "medium", "low"], "description": "optional reviewer-facing severity for regression-risk/missing-prereq" },
          "rationale_md": { "type": "string", "maxLength": 4000, "description": "rendered as PLAIN TEXT in stage 1-3, escaped like all untrusted content" },
          "refs": {
            "type": "array",
            "maxItems": 16,
            "items": { "type": "string", "maxLength": 256, "description": "human-readable pointers (file:line, PR URLs); display-only strings, never dereferenced by the renderer" }
          },
          "suggested_upstream_prs": { "type": "array", "maxItems": 8, "items": { "type": "integer", "minimum": 1 } }
        }
      }
    },

    "group_summaries": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["group_key", "summary_md"],
        "properties": {
          "group_key": { "type": "string" },
          "summary_md": { "type": "string", "maxLength": 4000 },
          "suggested_upstream_prs": { "type": "array", "maxItems": 8, "items": { "type": "integer", "minimum": 1 } }
        }
      }
    }
  }
}
```

### Annotation invariants (validator-enforced beyond schema)

- A1: `manifest_head_sha` must equal the manifest's `source.head_sha` — else reject (stale overlay).
- A2: every `difference_id` must exist in the manifest — else reject the whole file.
- A3: every `group_key` in `group_summaries` must exist in `manifest.groups[].key` — else reject.
- A4: **no evidence fields exist to validate** — this is by construction. There is no property in
  this schema that can hold a line of code, a hunk, a count, a class, or a path pairing. The
  closest thing, `refs[]`/`rationale_md`, are bounded display-only strings, escaped at render.
  Annotations therefore cannot create, remove, reorder, reclassify, or mutate evidence; the
  renderer's evidence DOM is built from the manifest alone (DESIGN D6).
- A5: `carried_from` (if present) marks annotations proposed for carry-forward after a force-push;
  they were still re-validated (A1–A3) against the **new** manifest.
- A6: size caps (`maxLength`, `maxItems`) are hard rejects, not truncations — truncation would be
  silent data alteration.

### Judgment vocabulary ↔ backport-review skill

| judgment | skill concept |
|---|---|
| `adaptation` | "Dash does something differently" → ✅ expected |
| `workaround` | "Dash doesn't have something yet" → 🚩 missing prerequisite signal |
| `missing-prereq` | traced missing upstream PR (skill step 4); pair with `suggested_upstream_prs` |
| `regression-risk` | Dash-specific interaction hazard (in-scope per skill scope guard) |
| `question` | reviewer needs a human answer before verdict |
| `note` | context that is out of gate scope (e.g. upstream-faithful latent issue) |

---

## 3. Example instances

Normative examples for the PR #50 fixture live beside this file:

- `examples/manifest.pr50.json` — evidence only. Note `generator.fixture_note` and
  `upstream.verified: false` on every group: upstream merge SHAs were **not** verifiable offline
  in the fixture session and are recorded as unresolved-but-expected (`merge_sha: null`,
  `resolution_command` shows the exact command to run against a bitcoin mirror). Fixture
  difference IDs are hand-assigned placeholders in the correct format; production IDs come from
  the §5.5 hash.
- `examples/annotations.claude.pr50.json` — overlay only. Contains zero evidence fields;
  references manifest IDs including two real prior gate findings (HIGH shared-EvoDB risk,
  MEDIUM ReadSnapshotBaseBlockhash deser handling).
