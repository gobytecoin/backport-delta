import base64
import hashlib
import json
import re
import unittest
from pathlib import Path

from backport_delta.renderer import _APP_JS, esc, render_html

_REPO = Path(__file__).resolve().parents[3]
_EX = _REPO / "docs" / "backport-diff-visualizer" / "examples"


def _island(html_text, ident):
    m = re.search(
        r'<script type="application/json" id="%s">(.*?)</script>' % ident,
        html_text, re.DOTALL)
    assert m, "island %s not found" % ident
    return m.group(1)


class TestRenderPR50(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((_EX / "manifest.pr50.json").read_text())
        self.annot = json.loads((_EX / "annotations.claude.pr50.json").read_text())
        self.html = render_html(self.manifest, self.annot,
                                "loaded (10 annotations)")

    def test_manifest_island_roundtrips(self):
        island = _island(self.html, "bd-manifest")
        self.assertEqual(json.loads(island), self.manifest)

    def test_annotations_island_roundtrips(self):
        island = _island(self.html, "bd-annotations")
        self.assertEqual(json.loads(island), self.annot)

    def test_islands_have_no_script_breakout(self):
        for ident in ("bd-manifest", "bd-annotations", "bd-status"):
            island = _island(self.html, ident)
            self.assertNotIn("</", island)

    def test_csp_hash_matches_app_script(self):
        m = re.search(r"script-src 'sha256-([^']+)'", self.html)
        self.assertTrue(m)
        expect = base64.b64encode(hashlib.sha256(_APP_JS.encode("utf-8")).digest()).decode()
        self.assertEqual(m.group(1), expect)

    def test_no_innerhtml_in_app(self):
        self.assertNotIn("innerHTML", _APP_JS)

    def test_self_contained_no_remote(self):
        self.assertNotIn("http://", self.html.replace("http-equiv", ""))
        self.assertNotIn("https://json-schema", self.html)  # island escapes, but sanity
        self.assertNotIn("src=\"http", self.html)

    def test_offline_landmarks(self):
        for tag in ("<header", "<nav", "<main", "<footer"):
            self.assertIn(tag, self.html)
        self.assertIn('class="skip"', self.html)

    def test_target_only_label_uses_target_brand(self):
        status = json.loads(_island(self.html, "bd-status"))
        self.assertEqual(status["target_only_label"], "Dash-only")

        manifest = json.loads(json.dumps(self.manifest))
        manifest["source"]["repo"] = "gobytecoin/gobyte"
        html_text = render_html(manifest)
        status = json.loads(_island(html_text, "bd-status"))
        self.assertEqual(status["target_only_label"], "GoByte-only")
        self.assertIn("statusData.target_only_label", _APP_JS)


class TestXSS(unittest.TestCase):
    def _hostile_manifest(self):
        return {
            "schema_version": "bd-manifest/1",
            "run": {"state": "ok", "generated_at": "2026-07-12T00:00:00Z"},
            "source": {"repo": "PastaPastaPasta/dash", "pr": 1,
                       "head_sha": "a" * 40, "base_branch": "develop",
                       "base_sha": "b" * 40},
            "generator": {"version": "test"},
            "matcher": {"params_version": "t", "score_threshold": "3/10",
                        "token_map_version": "t", "token_map": [],
                        "path_map_version": "t", "path_map": []},
            "groups": [{
                "key": "bitcoin#1", "state": "ok", "upstream_pr": 1,
                "upstream": {"merge_sha": None, "merge_parent1": None,
                             "resolution_method": "merge-log-grep",
                             "resolution_command": "git log </script>",
                             "verified": False},
                "commits": [{"sha": "a" * 12, "role": "primary",
                             "subject": "</script><img src=x onerror=alert(1)>"}],
                "files": [{"upstream_path": None,
                           "dash_path": "<img src=x onerror=alert(1)>.cpp",
                           "state": "ok"}],
                "differences": [{
                    "id": "bd1:0123456789abcdef", "class": "dash-only",
                    "role": "primary", "upstream_path": None,
                    "dash_path": "<img src=x onerror=alert(1)>.cpp",
                    "dash_hunk": {"header": "@@ -1 +1 @@",
                                  "removed_raw": [],
                                  "added_raw": ["<script>alert(1)</script> evil"]},
                    "provenance": {"dash_command": "git </script>"},
                }],
                "counts": {"identical": 0, "different": 0, "upstream_only": 0,
                           "dash_only": 1, "unmapped": 0},
            }],
            "summary": {"groups_total": 1, "groups_ok": 1, "groups_unmapped": 0,
                        "groups_upstream_unresolved": 0,
                        "counts": {"identical": 0, "different": 0,
                                   "upstream_only": 0, "dash_only": 1,
                                   "unmapped": 0}},
        }

    def test_no_executable_injection_in_skeleton(self):
        html_text = render_html(self._hostile_manifest())
        # The only raw </script> occurrences must be the real island/app tags,
        # never one originating from data. Data '</script>' is escaped to <\/.
        island = _island(html_text, "bd-manifest")
        self.assertNotIn("</script>", island)
        self.assertNotIn("<img src=x onerror", html_text.replace(
            _island(html_text, "bd-manifest"), ""))

    def test_hostile_data_survives_as_escaped_json(self):
        m = self._hostile_manifest()
        html_text = render_html(m)
        island = _island(html_text, "bd-manifest")
        self.assertEqual(json.loads(island), m)


class TestEsc(unittest.TestCase):
    def test_escapes_all(self):
        self.assertEqual(esc('<a href="x">&'), "&lt;a href=&quot;x&quot;&gt;&amp;")


if __name__ == "__main__":
    unittest.main()
