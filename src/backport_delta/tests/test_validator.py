import copy
import json
import unittest
from pathlib import Path

from backport_delta.manifest import check_invariants
from backport_delta.validator import validate_annotations, validate_manifest

_REPO = Path(__file__).resolve().parents[3]
_EX = _REPO / "docs" / "backport-diff-visualizer" / "examples"


def _load(name):
    return json.loads((_EX / name).read_text())


class TestPR50Fixture(unittest.TestCase):
    def setUp(self):
        self.manifest = _load("manifest.pr50.json")
        self.annot = _load("annotations.claude.pr50.json")

    def test_manifest_passes_invariants(self):
        errs = check_invariants(self.manifest)
        self.assertEqual(errs, [], f"invariant violations: {errs}")

    def test_manifest_structural_valid(self):
        ok, errs = validate_manifest(self.manifest)
        self.assertTrue(ok, f"manifest invalid: {errs}")

    def test_annotations_valid_against_manifest(self):
        ok, errs = validate_annotations(self.annot, self.manifest)
        self.assertTrue(ok, f"annotations rejected: {errs}")

    def test_summary_counts(self):
        c = self.manifest["summary"]["counts"]
        self.assertEqual(c, {"identical": 5, "different": 5, "upstream_only": 1,
                             "dash_only": 4, "unmapped": 0})


class TestAdversarialAnnotations(unittest.TestCase):
    def setUp(self):
        self.manifest = _load("manifest.pr50.json")
        self.base = _load("annotations.claude.pr50.json")

    def _reject(self, mutate):
        annot = copy.deepcopy(self.base)
        mutate(annot)
        ok, errs = validate_annotations(annot, self.manifest)
        self.assertFalse(ok, "expected rejection")
        return errs

    def test_evidence_smuggling_rejected(self):
        errs = self._reject(lambda a: a.__setitem__("differences", [{"x": 1}]))
        self.assertTrue(any("unknown key 'differences'" in e for e in errs))

    def test_unknown_id_rejected(self):
        def m(a):
            a["annotations"][0]["difference_id"] = "bd1:0000000000000000"
        errs = self._reject(m)
        self.assertTrue(any(e.startswith("A2") for e in errs))

    def test_wrong_head_sha_rejected(self):
        errs = self._reject(lambda a: a.__setitem__(
            "manifest_head_sha", "0" * 40))
        self.assertTrue(any(e.startswith("A1") for e in errs))

    def test_extra_field_on_annotation_rejected(self):
        def m(a):
            a["annotations"][0]["patch"] = "evil"
        errs = self._reject(m)
        self.assertTrue(any("unknown key 'patch'" in e for e in errs))

    def test_huge_rationale_rejected(self):
        def m(a):
            a["annotations"][0]["rationale_md"] = "x" * 4001
        errs = self._reject(m)
        self.assertTrue(any("maxLength" in e for e in errs))

    def test_too_many_refs_rejected(self):
        def m(a):
            a["annotations"][0]["refs"] = ["r"] * 17
        errs = self._reject(m)
        self.assertTrue(any(e.startswith("A6") for e in errs))

    def test_bad_judgment_rejected(self):
        def m(a):
            a["annotations"][0]["judgment"] = "approve"
        errs = self._reject(m)
        self.assertTrue(any("judgment" in e for e in errs))

    def test_unknown_group_key_rejected(self):
        def m(a):
            a["group_summaries"][0]["group_key"] = "bitcoin#99999"
        errs = self._reject(m)
        self.assertTrue(any(e.startswith("A3") for e in errs))


if __name__ == "__main__":
    unittest.main()
