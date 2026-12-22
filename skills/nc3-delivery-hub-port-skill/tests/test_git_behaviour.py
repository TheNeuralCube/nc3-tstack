"""The git behaviours the export rests on, rechecked on this machine's git.

Arbiter tests T9-18 to T9-23 and T9-26, plus two found while building hub_port.py:
- `git diff` rewrites a stat-dirty index even with GIT_OPTIONAL_LOCKS=0; reading
  through a copied index (GIT_INDEX_FILE) leaves it alone;
- `--not --remotes` lets a stale tracking ref cut a bundle short after a force-push.

T9-24 (a Read deny rule) and T9-25 (trigger loads) concern the model, not git; they
belong to H4's trigger corpus.
"""

import hashlib
import os
import shutil
import unittest

from tests.gitfixture import Sandbox, bump_mtime


def sha_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class GitBehaviour(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)

    def repo(self, name="src"):
        path = self.sb.path(name)
        self.sb.git("init", "-q", path)
        return path

    def scratch(self, src, name="scratch.git"):
        s = self.sb.path(name)
        self.sb.git("init", "-q", "--bare", s)
        objects = self.sb.out("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=src) + "/objects"
        os.makedirs(os.path.join(s, "objects", "info"), exist_ok=True)
        # LF only: git for Windows reads a CR as part of the path.
        with open(os.path.join(s, "objects", "info", "alternates"), "w", newline="\n") as fh:
            fh.write(objects + "\n")
        return s

    def objects(self, repo):
        return self.sb.out("count-objects", "-v", cwd=repo)

    def index_hash(self, repo):
        return sha_file(os.path.join(repo, ".git", "index"))

    def test_t9_18_merge_tree_and_write_tree_write_unless_run_in_scratch(self):
        sb, src = self.sb, self.repo()
        sb.commit(src, "a", {"a.txt": "a\n"})
        sb.git("checkout", "-q", "-b", "side", cwd=src)
        sb.commit(src, "b", {"b.txt": "b\n"})
        sb.git("checkout", "-q", "main", cwd=src)
        sb.commit(src, "c", {"c.txt": "c\n"})
        before = self.objects(src)
        sb.git("merge-tree", "--write-tree", "main", "side", cwd=src)
        self.assertNotEqual(self.objects(src), before, "merge-tree in the source wrote an object")

        sb.git("checkout", "-q", "-b", "side2", "side", cwd=src)
        sb.commit(src, "d", {"d.txt": "d\n"})
        sb.git("checkout", "-q", "main", cwd=src)
        scratch = self.scratch(src)
        before, idx = self.objects(src), self.index_hash(src)
        sb.git("--git-dir=" + scratch, "merge-tree", "--write-tree", sb.out("rev-parse", "main", cwd=src),
               sb.out("rev-parse", "side2", cwd=src))
        self.assertEqual((self.objects(src), self.index_hash(src)), (before, idx))

        sb.write(src, "new.txt", "new\n")
        sb.git("add", "new.txt", cwd=src)
        copy = sb.path("index-copy")
        shutil.copyfile(os.path.join(src, ".git", "index"), copy)
        before, idx = self.objects(src), self.index_hash(src)
        sb.git("--git-dir=" + scratch, "write-tree", env={"GIT_INDEX_FILE": copy})
        self.assertEqual((self.objects(src), self.index_hash(src)), (before, idx))
        sb.git("write-tree", cwd=src)
        self.assertNotEqual((self.objects(src), self.index_hash(src)), (before, idx),
                            "write-tree in the source wrote an object and the index")

    def test_t9_19_only_the_newest_stash_bundles_directly(self):
        sb, src = self.sb, self.repo()
        sb.commit(src, "a", {"a.txt": "a\n"})
        for text in ("one\n", "two\n"):
            sb.write(src, "a.txt", text)
            sb.git("stash", "push", "-q", cwd=src)
        older = sb.out("rev-parse", "stash@{1}", cwd=src)
        p = sb.git("bundle", "create", sb.path("direct.bundle"), "stash@{1}", cwd=src, check=False)
        self.assertNotEqual(p.returncode, 0)
        refs = sb.out("for-each-ref", cwd=src)
        scratch = self.scratch(src)
        sb.git("--git-dir=" + scratch, "update-ref", "refs/hub-port/tip-1", older)
        sb.git("--git-dir=" + scratch, "bundle", "create", "-q", sb.path("tip.bundle"), "refs/hub-port/tip-1")
        self.assertIn(older, sb.out("bundle", "list-heads", sb.path("tip.bundle")))
        self.assertEqual(sb.out("for-each-ref", cwd=src), refs)

    def test_t9_20_not_an_unfetched_remote_head_fails(self):
        sb = self.sb
        remote = sb.bare()
        src = sb.clone(remote, "src")
        sb.commit(src, "a", {"a.txt": "a\n"})
        sb.git("push", "-q", "origin", "main", cwd=src)
        sb.git("checkout", "-q", "-b", "work", cwd=src)
        sb.commit(src, "w", {"w.txt": "w\n"})
        other = sb.clone(remote, "other")
        sb.git("checkout", "-q", "-b", "theirs", cwd=other)
        sb.commit(other, "t", {"t.txt": "t\n"})
        sb.git("push", "-q", "origin", "theirs", cwd=other)
        heads = [l.split("\t")[0] for l in sb.out("ls-remote", "--heads", "origin", cwd=src).splitlines()]
        p = sb.git("bundle", "create", sb.path("all.bundle"), "work", "--not", *heads, cwd=src, check=False)
        self.assertNotEqual(p.returncode, 0)
        local = [h for h in heads if sb.git("cat-file", "-e", h + "^{commit}", cwd=src, check=False).returncode == 0]
        self.assertEqual(len(local), 1)
        sb.git("bundle", "create", "-q", sb.path("local.bundle"), "work", "--not", *local, cwd=src)

    def test_t9_21_apply_index_needs_the_source_head(self):
        sb = self.sb
        remote = sb.bare()
        src = sb.clone(remote, "src")
        sb.commit(src, "a", {"a.txt": "a\n"})
        sb.git("push", "-q", "origin", "main", cwd=src)
        sb.git("checkout", "-q", "-b", "feature", cwd=src)
        head = sb.commit(src, "f", {"f.txt": "f\n"})
        sb.write(src, "f.txt", "f staged\n")
        sb.git("add", "f.txt", cwd=src)
        sb.write(src, "f.txt", "f staged\nand unstaged\n")
        sb.git("bundle", "create", "-q", sb.path("f.bundle"), "feature", "--not", "origin/main", cwd=src)
        with open(sb.path("index.diff"), "wb") as fh:
            fh.write(sb.git("diff", "--cached", "--binary", "HEAD", cwd=src).stdout)
        with open(sb.path("worktree.diff"), "wb") as fh:
            fh.write(sb.git("diff", "--binary", cwd=src).stdout)
        clone = sb.clone(remote, "clone")
        sb.git("fetch", "-q", sb.path("f.bundle"), "feature:refs/x/feature", cwd=clone)
        p = sb.git("apply", "--index", sb.path("index.diff"), cwd=clone, check=False)
        self.assertNotEqual(p.returncode, 0, "apply on the clone's default should fail")
        sb.git("checkout", "-q", "--detach", head, cwd=clone)
        sb.git("apply", "--index", sb.path("index.diff"), cwd=clone)
        sb.git("apply", sb.path("worktree.diff"), cwd=clone)
        self.assertEqual(sb.out("ls-files", "-s", cwd=clone), sb.out("ls-files", "-s", cwd=src))

    def test_t9_22_detached_commits_and_worktrees_are_invisible_to_plain_reads(self):
        sb, src = self.sb, self.repo()
        sb.commit(src, "a", {"a.txt": "a\n"})
        sb.git("checkout", "-q", "--detach", cwd=src)
        lost = sb.commit(src, "d", {"d.txt": "d\n"})
        sb.git("checkout", "-q", "main", cwd=src)
        self.assertNotIn(lost, sb.out("rev-list", "--branches", cwd=src).split())
        self.assertIn(lost, sb.out("log", "-g", "--format=%H", "HEAD", cwd=src).split())
        wt = sb.path("wt")
        sb.git("worktree", "add", "-q", "--detach", wt, cwd=src)
        sb.write(wt, "s.txt", "s\n")
        sb.git("add", "s.txt", cwd=wt)
        sb.write(wt, "a.txt", "edited\n")
        self.assertEqual(sb.out("status", "--porcelain", cwd=src), "")
        self.assertEqual(len(sb.out("worktree", "list", cwd=src).splitlines()), 2)

    def test_t9_23_absorbed_branch_still_holds_unique_commits(self):
        sb, src = self.sb, self.repo()
        sb.commit(src, "a", {"a.txt": "a\n"})
        sb.git("checkout", "-q", "-b", "side", cwd=src)
        sb.commit(src, "add", {"z.txt": "z\n"})
        sb.git("rm", "-q", "z.txt", cwd=src)
        sb.commit(src, "rm")
        self.assertEqual(sb.out("rev-list", "--count", "side", "--not", "main", cwd=src), "2")
        scratch = self.scratch(src)
        tree = sb.out("--git-dir=" + scratch, "merge-tree", "--write-tree",
                      sb.out("rev-parse", "main", cwd=src), sb.out("rev-parse", "side", cwd=src))
        self.assertEqual(tree.splitlines()[0], sb.out("rev-parse", "main^{tree}", cwd=src))

    def test_t9_26_autocrlf_changes_bytes_not_blobs(self):
        sb = self.sb
        src = self.repo()
        sb.git("config", "core.autocrlf", "false", cwd=src)
        sb.commit(src, "lf", {"t.txt": "line one\nline two\n"})
        crlf = sb.path("crlf")
        sb.git("clone", "-q", "-c", "core.autocrlf=true", src, crlf)
        with open(os.path.join(src, "t.txt"), "rb") as a, open(os.path.join(crlf, "t.txt"), "rb") as b:
            self.assertNotEqual(a.read(), b.read())
        self.assertEqual(sb.out("hash-object", "--path=t.txt", "t.txt", cwd=src),
                         sb.out("hash-object", "--path=t.txt", "t.txt", cwd=crlf))
        self.assertEqual(sb.out("rev-parse", "HEAD:t.txt", cwd=src), sb.out("rev-parse", "HEAD:t.txt", cwd=crlf))

    def test_diff_rewrites_a_stat_dirty_index_unless_read_through_a_copy(self):
        sb, src = self.sb, self.repo()
        files = {"t%d.txt" % i: "same\n" for i in range(3)}
        sb.commit(src, "a", files)
        paths = [os.path.join(src, f) for f in files]
        lockless = {"GIT_OPTIONAL_LOCKS": "0"}
        bump_mtime(*paths)
        before = self.index_hash(src)
        copy = sb.path("index-copy")
        shutil.copyfile(os.path.join(src, ".git", "index"), copy)
        sb.git("diff", "--binary", cwd=src, env={**lockless, "GIT_INDEX_FILE": copy})
        sb.git("status", "--porcelain", cwd=src, env=lockless)
        self.assertEqual(self.index_hash(src), before)
        sb.git("diff", "--binary", cwd=src, env=lockless)
        self.assertNotEqual(self.index_hash(src), before, "git diff rewrote the index despite optional locks off")

    def test_not_remotes_can_cut_a_bundle_short_after_a_force_push(self):
        sb = self.sb
        remote = sb.bare()
        src = sb.clone(remote, "src")
        sb.commit(src, "a", {"a.txt": "a\n"})
        sb.git("push", "-q", "origin", "main", cwd=src)
        sb.git("checkout", "-q", "-b", "topic", cwd=src)
        sb.commit(src, "x", {"x.txt": "x\n"})
        sb.git("push", "-q", "-u", "origin", "topic", cwd=src)
        sb.git("checkout", "-q", "-b", "topic2", cwd=src)
        sb.commit(src, "y", {"y.txt": "y\n"})
        other = sb.clone(remote, "other")
        sb.git("checkout", "-q", "--orphan", "topic", cwd=other)
        sb.commit(other, "z", {"z.txt": "z\n"})
        sb.git("push", "-q", "-f", "origin", "topic", cwd=other)
        main = sb.out("rev-parse", "main", cwd=src)
        sb.git("bundle", "create", "-q", sb.path("remotes.bundle"), "topic2", "--not", main, "--remotes", cwd=src)
        sb.git("bundle", "create", "-q", sb.path("heads.bundle"), "topic2", "--not", main, cwd=src)
        # --no-local: a local clone copies unreachable objects; a real remote serves only reachable ones.
        clone = sb.path("clone")
        sb.git("clone", "-q", "--no-local", remote, clone)
        self.assertNotEqual(sb.git("bundle", "verify", sb.path("remotes.bundle"), cwd=clone, check=False).returncode, 0)
        sb.git("bundle", "verify", "-q", sb.path("heads.bundle"), cwd=clone)


if __name__ == "__main__":
    unittest.main()
