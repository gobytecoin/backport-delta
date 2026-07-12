import unittest

from backport_delta.extractor import parse_patch


PATCH = """diff --git a/src/foo.cpp b/src/foo.cpp
index 111..222 100644
--- a/src/foo.cpp
+++ b/src/foo.cpp
@@ -10,7 +10,8 @@ int main()
 context0
-removed_a
-removed_b
+added_a
+added_b
+added_c
 context1
@@ -40,4 +41,5 @@ void other()
 keep
+lone_add
 tail
"""

RENAME_PATCH = """diff --git a/old/name.h b/new/name.h
similarity index 90%
rename from old/name.h
rename to new/name.h
--- a/old/name.h
+++ b/new/name.h
@@ -1,2 +1,2 @@
-int a;
+int b;
"""

BINARY_PATCH = """diff --git a/logo.png b/logo.png
index 333..444 100644
Binary files a/logo.png and b/logo.png differ
"""

ADD_FILE_PATCH = """diff --git a/new.cpp b/new.cpp
new file mode 100644
index 000..555
--- /dev/null
+++ b/new.cpp
@@ -0,0 +1,2 @@
+line1
+line2
"""


class TestParsePatch(unittest.TestCase):
    def test_two_hunks_and_blocks(self):
        files = parse_patch(PATCH)
        self.assertEqual(len(files), 1)
        fp = files[0]
        self.assertEqual(fp.old_path, "src/foo.cpp")
        self.assertEqual(fp.new_path, "src/foo.cpp")
        # first hunk: one change block; second hunk: one change block
        self.assertEqual(len(fp.blocks), 2)
        b0 = fp.blocks[0]
        self.assertEqual(b0.removed_raw, ["removed_a", "removed_b"])
        self.assertEqual(b0.added_raw, ["added_a", "added_b", "added_c"])
        self.assertEqual(b0.context_before, ["context0"])
        self.assertEqual(b0.context_after, ["context1"])
        self.assertTrue(b0.header.startswith("@@ -10,7 +10,8 @@"))
        b1 = fp.blocks[1]
        self.assertEqual(b1.removed_raw, [])
        self.assertEqual(b1.added_raw, ["lone_add"])
        self.assertEqual(b1.context_before, ["keep"])
        self.assertEqual(b1.context_after, ["tail"])

    def test_rename_paths(self):
        files = parse_patch(RENAME_PATCH)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].old_path, "old/name.h")
        self.assertEqual(files[0].new_path, "new/name.h")

    def test_binary_marked_skipped(self):
        files = parse_patch(BINARY_PATCH)
        self.assertEqual(files[0].state, "skipped-binary")
        self.assertEqual(files[0].blocks, [])

    def test_added_file_null_old_path(self):
        files = parse_patch(ADD_FILE_PATCH)
        fp = files[0]
        self.assertIsNone(fp.old_path)
        self.assertEqual(fp.new_path, "new.cpp")
        self.assertEqual(fp.blocks[0].added_raw, ["line1", "line2"])


if __name__ == "__main__":
    unittest.main()
