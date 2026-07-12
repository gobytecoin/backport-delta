import unittest

from backport_delta.ids import IdAllocator, compute_base_id, file_pair_key, raw_signature


class TestRawSignature(unittest.TestCase):
    def test_absent_is_empty(self):
        self.assertEqual(raw_signature(None, None), "")

    def test_stable(self):
        a = raw_signature(["x"], ["y"])
        b = raw_signature(["x"], ["y"])
        self.assertEqual(a, b)

    def test_distinguishes_removed_vs_added(self):
        self.assertNotEqual(raw_signature(["x"], []), raw_signature([], ["x"]))


class TestFilePairKey(unittest.TestCase):
    def test_absent_side(self):
        self.assertEqual(file_pair_key(None, "d.cpp"), "U:-\0D:d.cpp")


class TestComputeId(unittest.TestCase):
    def test_format(self):
        i = compute_base_id("bd-manifest/1", 25667, "primary", "a", "a", "R\nA\nx", "R\nA\ny")
        self.assertRegex(i, r"^bd1:[0-9a-f]{16}$")

    def test_content_derived_position_independent(self):
        # Same content, same pr/role/paths -> same base ID regardless of caller.
        i1 = compute_base_id("bd-manifest/1", 1, "primary", "a", "a", "sigU", "sigD")
        i2 = compute_base_id("bd-manifest/1", 1, "primary", "a", "a", "sigU", "sigD")
        self.assertEqual(i1, i2)

    def test_pr_scoped(self):
        i1 = compute_base_id("bd-manifest/1", 1, "primary", "a", "a", "s", "s")
        i2 = compute_base_id("bd-manifest/1", 2, "primary", "a", "a", "s", "s")
        self.assertNotEqual(i1, i2)


class TestIdAllocator(unittest.TestCase):
    def test_occurrence_ordinals(self):
        a = IdAllocator()
        base = "bd1:0123456789abcdef"
        self.assertEqual(a.allocate(base), base)
        self.assertEqual(a.allocate(base), base + "#2")
        self.assertEqual(a.allocate(base), base + "#3")

    def test_distinct_bases_independent(self):
        a = IdAllocator()
        self.assertEqual(a.allocate("bd1:aaaaaaaaaaaaaaaa"), "bd1:aaaaaaaaaaaaaaaa")
        self.assertEqual(a.allocate("bd1:bbbbbbbbbbbbbbbb"), "bd1:bbbbbbbbbbbbbbbb")


if __name__ == "__main__":
    unittest.main()
