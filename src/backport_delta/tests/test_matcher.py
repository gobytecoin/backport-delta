import unittest
from fractions import Fraction

from backport_delta.matcher import (
    _intraline,
    _mark_crossed,
    _multiset_jaccard,
    hunk_dict,
    pair_files,
    pair_hunks,
    score_pair,
)
from backport_delta.model import ChangeBlock, FilePatch
from backport_delta.normalize import Normalizer

NORM = Normalizer([], "g1", ["g1"])


def blk(removed=None, added=None, header="@@ -1,1 +1,1 @@", cb=None, ca=None):
    return ChangeBlock(
        header=header,
        removed_raw=removed or [],
        added_raw=added or [],
        context_before=cb or [],
        context_after=ca or [],
    )


class TestScoring(unittest.TestCase):
    def test_empty_multisets_score_one(self):
        self.assertEqual(_multiset_jaccard([], []), Fraction(1))

    def test_disjoint_score_zero(self):
        self.assertEqual(_multiset_jaccard(["a"], ["b"]), Fraction(0))

    def test_identical_added_score_one(self):
        u = blk(added=["x", "y"])
        d = blk(added=["x", "y"])
        self.assertEqual(score_pair(u, d, NORM), Fraction(1))

    def test_no_float(self):
        u = blk(removed=["a", "b"], added=["c"])
        d = blk(removed=["a"], added=["c", "e"])
        s = score_pair(u, d, NORM)
        self.assertIsInstance(s, Fraction)


class TestPairHunks(unittest.TestCase):
    def test_greedy_pairs_best_first(self):
        us = [blk(added=["alpha"]), blk(added=["beta"])]
        ds = [blk(added=["beta"]), blk(added=["alpha"])]
        accepted, uu, du = pair_hunks(us, ds, NORM, Fraction(3, 10))
        # u0(alpha)->d1(alpha), u1(beta)->d0(beta)
        self.assertEqual(sorted(accepted[i][:2] for i in range(len(accepted))),
                         [(0, 1), (1, 0)])
        self.assertEqual(uu, [])
        self.assertEqual(du, [])

    def test_below_threshold_unpaired(self):
        us = [blk(added=["only_upstream"])]
        ds = [blk(added=["totally_different"])]
        accepted, uu, du = pair_hunks(us, ds, NORM, Fraction(3, 10))
        self.assertEqual(accepted, [])
        self.assertEqual(uu, [0])
        self.assertEqual(du, [0])

    def test_crossed_detection(self):
        accepted = [(0, 1, Fraction(1)), (1, 0, Fraction(1))]
        ordering = _mark_crossed(accepted)
        self.assertEqual(ordering[0], "crossed")
        self.assertEqual(ordering[1], "crossed")

    def test_in_order(self):
        accepted = [(0, 0, Fraction(1)), (1, 1, Fraction(1))]
        ordering = _mark_crossed(accepted)
        self.assertEqual(set(ordering.values()), {"in-order"})


class TestHunkDict(unittest.TestCase):
    def test_norm_omitted_when_equal(self):
        b = blk(added=["int x = 1;"])
        h = hunk_dict(b, "D", NORM)
        self.assertNotIn("added_norm", h)
        self.assertNotIn("removed_norm", h)

    def test_norm_present_when_differs(self):
        n = Normalizer([{"from": "bitcoind", "to": "dashd"}], "g1", ["g1"])
        b = blk(added=['restart bitcoind now'])
        h = hunk_dict(b, "U", n)
        self.assertEqual(h["added_norm"], ["restart dashd now"])


class TestIntraline(unittest.TestCase):
    def test_opcodes_shape(self):
        u = blk(added=["foo(a, b)"])
        d = blk(added=["foo(a, c)"])
        ops = _intraline(u, d)
        self.assertTrue(all(set(o) == {"op", "u", "d"} for o in ops))
        self.assertTrue(any(o["op"] == "replace" for o in ops))


class TestPairFiles(unittest.TestCase):
    def test_exact_path(self):
        us = [FilePatch(old_path="a.cpp", new_path="a.cpp")]
        ds = [FilePatch(old_path="a.cpp", new_path="a.cpp")]
        pairs, uu, du = pair_files(us, ds, [])
        self.assertEqual(pairs, [(0, 0)])

    def test_unpaired_both_sides(self):
        us = [FilePatch(old_path="u.cpp", new_path="u.cpp")]
        ds = [FilePatch(old_path="d.cpp", new_path="d.cpp")]
        pairs, uu, du = pair_files(us, ds, [])
        self.assertEqual(pairs, [])
        self.assertEqual(uu, [0])
        self.assertEqual(du, [0])

    def test_path_map(self):
        us = [FilePatch(old_path="src/util/system.h", new_path="src/util/system.h")]
        ds = [FilePatch(old_path="src/util/system2.h", new_path="src/util/system2.h")]
        pmap = [{"upstream": "src/util/system.h", "dash": "src/util/system2.h"}]
        pairs, uu, du = pair_files(us, ds, pmap)
        self.assertEqual(pairs, [(0, 0)])


if __name__ == "__main__":
    unittest.main()
