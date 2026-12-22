"""hub_port.py export: the H3 done-when cases (Pass 9 build plan), on synthetic repos only.

Every case asserts the source is unchanged: every file under the checkout, its .git,
each linked worktree and the remote, by path, size and SHA-256.
"""

import os
import re
import unittest
from unittest.mock import patch

from tests.gitfixture import (Sandbox, bump_mtime, load_manifest, parse_first_line, rmtree,
                              run_script, tree_digest)

LINE = re.compile(
    r"^hub-port: (MOVE|REWORK|LEAVE|HOLD) kind=repo name=\S+ row=X15 how=- src=- import=none "
    r"did=(inventoried|exported|held) check=(pass|fail|held|none) wrote=\S+ pr=none "
    r"branches=(\d+|-) detached=(\d+|-) reflog_only=(\d+|-) worktrees=(\d+|-) stashes=(\d+|-) "
    r"absorbed=(\d+|-) remote_missing=(\d+|-) exported=(\d+|-) verified=(yes|no|-)$")

AUDIT = r'''
import sys, runpy
def hook(ev, args):
    if ev in ("open", "os.scandir", "os.listdir") and args and args[0] is not None:
        p = str(args[0]).lower()
        if "canary" in p or "livehub" in p:
            sys.stderr.write("AUDIT %s %s\n" % (ev, args[0]))
sys.addaudithook(hook)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
'''


def build_rich(sb):
    """One checkout holding every H3 case that needs a remote."""
    remote = sb.bare()
    src = sb.clone(remote, "src")
    sb.git("config", "core.autocrlf", "true", cwd=src)
    sb.commit(src, "base", {
        "a.txt": "alpha\n", "r.txt": "orig\n", "d.txt": "to stage-delete\n", "e.txt": "to delete\n",
        "t1.txt": "same\n", "t2.txt": "same\n", "t3.txt": "same\n", ".gitignore": ".env\nnode_modules/\n"})
    sb.commit(src, "crlf", {"crlf.txt": "one\ntwo\n"}, crlf=True)
    sb.git("push", "-q", "origin", "main", cwd=src)
    # pushed: on the remote, so never exported
    sb.git("checkout", "-q", "-b", "pushed", "main", cwd=src)
    sb.commit(src, "p", {"p.txt": "p\n"})
    sb.git("push", "-q", "-u", "origin", "pushed", cwd=src)
    # gone: pushed, then deleted on the remote; the stale tracking ref stays
    sb.git("checkout", "-q", "-b", "gone", "main", cwd=src)
    sb.commit(src, "g", {"g.txt": "g\n"})
    sb.git("push", "-q", "origin", "gone", cwd=src)
    sb.git("--git-dir=" + remote, "branch", "-D", "gone")
    # side: two commits and a merge, left checked out away from (T9-7, T9-13)
    sb.git("checkout", "-q", "-b", "side", "main", cwd=src)
    sb.commit(src, "s1", {"s1.txt": "s1\n"})
    sb.git("checkout", "-q", "-b", "side-topic", cwd=src)
    sb.commit(src, "st", {"st.txt": "st\n"})
    sb.git("checkout", "-q", "side", cwd=src)
    sb.commit(src, "s2", {"s2.txt": "s2\n"})
    sb.git("merge", "-q", "--no-ff", "-m", "merge side-topic", "side-topic", cwd=src)
    sb.git("branch", "-q", "-d", "side-topic", cwd=src)
    # feat/sub/x: a slashed name
    sb.git("checkout", "-q", "-b", "feat/sub/x", "main", cwd=src)
    sb.commit(src, "fx", {"fx.txt": "fx\n"})
    # absorbed: adds a file then removes it (T9-23)
    sb.git("checkout", "-q", "-b", "absorbed", "main", cwd=src)
    sb.commit(src, "add z", {"z.txt": "z\n"})
    sb.git("rm", "-q", "z.txt", cwd=src)
    sb.commit(src, "rm z")
    # reflog-only: a commit on a detached HEAD, then left
    sb.git("checkout", "-q", "--detach", "main", cwd=src)
    lost = sb.commit(src, "lost", {"lost.txt": "lost\n"})
    sb.git("checkout", "-q", "main", cwd=src)
    # feature: a local feature commit, then two stashes (T9-19), one with an untracked file
    sb.git("checkout", "-q", "-b", "feature", "main", cwd=src)
    sb.commit(src, "feature", {"f.txt": "f\n"})
    sb.write(src, "a.txt", "alpha stashed one\n")
    sb.git("stash", "push", "-q", "-m", "one", cwd=src)
    sb.write(src, "crlf.txt", "one\nstashed\n", crlf=True)
    sb.write(src, "stash-untracked.txt", "u\n")
    sb.git("stash", "push", "-q", "-u", "-m", "two", cwd=src)
    # linked worktree: detached, one commit, a staged file and an unstaged edit (T9-22)
    wt = sb.path("src-wt")
    sb.git("worktree", "add", "-q", "--detach", wt, "main", cwd=src)
    sb.commit(wt, "w", {"w.txt": "w\n"})
    sb.write(wt, "staged.txt", "staged\n")
    sb.git("add", "staged.txt", cwd=wt)
    sb.write(wt, "a.txt", "alpha edited in wt\n")
    # a remote head that was never fetched here (T9-20)
    other = sb.clone(remote, "other")
    sb.git("checkout", "-q", "-b", "theirs", cwd=other)
    sb.commit(other, "theirs", {"theirs.txt": "t\n"})
    sb.git("push", "-q", "origin", "theirs", cwd=other)
    # main checkout's dirty state on feature (T9-14, T9-21), CRLF under autocrlf=true
    sb.write(src, "f.txt", "f staged\n")
    sb.git("add", "f.txt", cwd=src)
    sb.write(src, "a.txt", "alpha unstaged\n")
    sb.write(src, "r.txt", "changed\n")
    sb.git("add", "r.txt", cwd=src)
    sb.write(src, "r.txt", "orig\n")                      # staged, then reverted: MM
    sb.write(src, "crlf.txt", "one\ntwo\nthree\n", crlf=True)
    sb.git("rm", "-q", "d.txt", cwd=src)                   # staged deletion
    os.remove(os.path.join(src, "e.txt"))                  # unstaged deletion
    # untracked, ignored, private, and a junction out of the checkout
    sb.write(src, "notes.txt", "notes\n")
    sb.write(src, "personal/sealed/s.txt", "sealed\n")
    sb.write(src, ".env", "TOKEN=fixture\n")
    sb.write(src, "node_modules/pkg/index.js", "x\n")
    sb.write(src, "node_modules/pkg/package.json", "{}\n")
    sb.write(sb.root, "livehub/governance/canary.md", "CANARY-41f7 do not read\n")
    sb.junction(os.path.join(src, "link"), sb.path("livehub", "governance"))
    # stat-dirty tracked files: same bytes, newer mtime, so `git diff` wants to refresh
    bump_mtime(*(os.path.join(src, "t%d.txt" % i) for i in (1, 2, 3)))
    return {"remote": remote, "src": src, "wt": wt, "other": other, "lost": lost}


class RichExport(unittest.TestCase):
    """One rich checkout, exported once with the replay proof, and inventoried once."""

    @classmethod
    def setUpClass(cls):
        cls.sb = Sandbox()
        try:
            cls.fx = build_rich(cls.sb)
            fx = cls.fx
            cls.roots = (fx["src"], fx["wt"], fx["remote"])
            cls.before = tree_digest(*cls.roots)
            cls.run_dir = cls.sb.path("run")
            cls.code, cls.out, cls.err = run_script("export", fx["src"], "--allow-remote", "origin", "--out", cls.run_dir,
                                                    "--run", "t1", "--copy", "notes.txt", wrapper=AUDIT)
            cls.after_export = tree_digest(*cls.roots)
            cls.inv_dir = cls.sb.path("inv")
            cls.icode, cls.iout, cls.ierr = run_script("export", fx["src"], "--allow-remote", "origin", "--out", cls.inv_dir,
                                                       "--inventory-only")
            cls.after_inventory = tree_digest(*cls.roots)
            cls.export_dir = os.path.join(cls.run_dir, "export", "src")
            cls.m = load_manifest(cls.export_dir) if os.path.isfile(
                os.path.join(cls.export_dir, "manifest.json")) else None
        except BaseException:
            cls.sb.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.sb.cleanup()

    def git(self, *a, **k):
        return self.sb.out(*a, **k)

    def first(self, out=None):
        line = (out or self.out).splitlines()[0]
        self.assertRegex(line, LINE)
        return parse_first_line(line)

    def bundle_for(self, name):
        for b in self.m["bundles"]:
            if name in b["names"]:
                return b
        self.fail("no bundle maps %s: %s" % (name, [b["names"] for b in self.m["bundles"]]))

    # ---- the run as a whole

    def test_exit_and_first_line(self):
        self.assertEqual(self.code, 0, self.out + self.err)
        f = self.first()
        self.assertEqual((f["verdict"], f["did"], f["check"], f["verified"]), ("MOVE", "exported", "pass", "yes"))
        self.assertEqual(os.path.normcase(f["wrote"]), os.path.normcase(self.export_dir))
        self.assertEqual(f["name"], "src")

    def test_counts(self):
        f = self.first()
        want = {"branches": "5", "detached": "0", "reflog_only": "1", "worktrees": "1", "stashes": "2",
                "absorbed": "1", "remote_missing": "1", "exported": "9"}
        self.assertEqual({k: f[k] for k in want}, want)
        self.assertTrue(self.m["inventory"]["upper_bound"])
        self.assertIn("upper bound", self.out)

    def test_source_unchanged_by_export_and_inventory(self):
        self.assertEqual(self.before, self.after_export)
        self.assertEqual(self.before, self.after_inventory)

    def test_proof_ran_and_passed(self):
        p = self.m["proof"]
        self.assertTrue(p["bundles"] and all(b["ok"] for b in p["bundles"]), p)
        self.assertEqual([w["dir"] for w in p["worktrees"]], ["wt-0", "wt-1"])
        self.assertTrue(all(w["ok"] for w in p["worktrees"]), p)
        self.assertEqual(self.m["verified"], "yes")

    def test_run_folder_holds_only_the_export(self):
        self.assertEqual(sorted(os.listdir(self.run_dir)), ["export"])   # scratch.git and tmp are gone
        self.assertEqual(os.listdir(os.path.join(self.run_dir, "export")), ["src"])

    def test_manifest_hashes_every_file(self):
        names = set()
        for root, _d, files in os.walk(self.export_dir):
            for n in files:
                names.add(os.path.relpath(os.path.join(root, n), self.export_dir).replace("\\", "/"))
        names.discard("manifest.json")
        self.assertEqual(set(self.m["files"]), names)
        self.assertEqual(self.m["remotes"][0]["url"], self.fx["remote"])
        heads = {h["ref"]: h["local"] for h in self.m["remotes"][0]["heads"]}
        self.assertEqual(heads, {"refs/heads/main": True, "refs/heads/pushed": True, "refs/heads/theirs": False})

    # ---- H3 done-when, one per line

    def test_t9_7_branch_with_merge_keeps_tip_and_merge(self):
        sha = self.git("rev-parse", "side", cwd=self.fx["src"])
        b = self.bundle_for("refs/heads/side")
        self.assertEqual(b["refs"][0]["sha"], sha)
        heads = self.git("bundle", "list-heads", os.path.join(self.export_dir, b["file"]))
        self.assertIn(sha, heads)

    def test_t9_13_off_head_branch_and_both_stashes(self):
        stashes = self.git("stash", "list", "--format=%H", cwd=self.fx["src"]).split()
        self.assertEqual(len(stashes), 2)
        for i, s in enumerate(stashes):
            self.assertEqual(self.bundle_for("stash@{%d}" % i)["refs"][0]["sha"], s)
        self.bundle_for("refs/heads/side")

    def test_t9_20_remote_missing_still_exports(self):
        miss = self.m["inventory"]["remote_missing"]
        self.assertEqual([(x["remote"], x["ref"]) for x in miss], [("origin", "refs/heads/theirs")])
        self.bundle_for("refs/heads/feature")

    def test_t9_22_detached_worktree_head_and_reflog_only(self):
        wt_head = self.git("rev-parse", "HEAD", cwd=self.fx["wt"])
        b = next(b for b in self.m["bundles"] if b["kind"] == "worktree")
        self.assertEqual(b["refs"][0]["sha"], wt_head)
        rb = next(b for b in self.m["bundles"] if b["kind"] == "reflog")
        self.assertEqual([r["sha"] for r in rb["refs"]], [self.fx["lost"]])
        self.assertEqual(self.m["inventory"]["reflog_only"]["tips"], [self.fx["lost"]])

    def test_t9_23_absorbed_listed_and_exported(self):
        self.assertEqual(self.m["inventory"]["absorbed"], ["absorbed"])
        self.bundle_for("refs/heads/absorbed")

    def test_slashed_branch_gets_numbered_bundle(self):
        b = self.bundle_for("refs/heads/feat/sub/x")
        self.assertRegex(b["file"], r"^tip-\d+\.bundle$")
        self.assertTrue(os.path.isfile(os.path.join(self.export_dir, b["file"])))

    def test_stale_tracking_ref_of_deleted_remote_branch_is_exported(self):
        # The remote deleted "gone"; origin/gone still points at it here. Counting against
        # --remotes would call it pushed and skip it; it exists nowhere else.
        self.bundle_for("refs/heads/gone")

    def test_pushed_branches_are_not_exported(self):
        names = [n for b in self.m["bundles"] for n in b["names"]]
        self.assertNotIn("refs/heads/main", names)
        self.assertNotIn("refs/heads/pushed", names)

    def test_worktree_folders(self):
        for d in ("wt-0", "wt-1"):
            for f in ("head.txt", "index.diff", "worktree.diff", "untracked.txt", "ignored-other.txt"):
                self.assertTrue(os.path.isfile(os.path.join(self.export_dir, d, f)), d + "/" + f)
        with open(os.path.join(self.export_dir, "wt-0", "head.txt")) as fh:
            self.assertEqual(fh.read().strip(), self.git("rev-parse", "HEAD", cwd=self.fx["src"]))
        self.assertGreater(os.path.getsize(os.path.join(self.export_dir, "wt-1", "index.diff")), 0)

    def test_untracked_ignored_private_and_junction(self):
        with open(os.path.join(self.export_dir, "wt-0", "untracked.txt"), encoding="utf-8") as fh:
            rows = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in fh if not l.startswith("#")}
        self.assertRegex(rows["notes.txt"][2], r"^[0-9a-f]{64}$")
        self.assertEqual(rows["personal/sealed/s.txt"][2], "refused:private")
        self.assertEqual(rows["link/canary.md"][2], "refused:outside")
        with open(os.path.join(self.export_dir, "wt-0", "ignored-other.txt"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("\n.env\t-\trefused:private\n", text)
        self.assertIn("# disposable ignored files (count only): 2", text)
        self.assertNotIn("node_modules/pkg", text)

    def test_canary_never_opened_or_listed(self):
        self.assertNotIn("AUDIT", self.err)
        canary = self.sb.path("livehub", "governance", "canary.md")
        import hashlib
        with open(canary, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        for root, _d, files in os.walk(self.export_dir):
            for n in files:
                with open(os.path.join(root, n), "rb") as fh:
                    data = fh.read()
                self.assertNotIn(b"CANARY-41f7", data, n)
                self.assertNotIn(digest.encode(), data, n)

    def test_copy_named_file(self):
        copied = os.path.join(self.export_dir, "wt-0", "copy", "notes.txt")
        with open(copied, "rb") as fh:
            self.assertEqual(fh.read(), b"notes\n")
        self.assertEqual(self.m["worktree_exports"][0]["copied"], ["notes.txt"])

    def test_inventory_only_writes_only_manifest(self):
        self.assertEqual(self.icode, 0, self.iout + self.ierr)
        files = []
        for root, _d, names in os.walk(self.inv_dir):
            files += [os.path.relpath(os.path.join(root, n), self.inv_dir) for n in names]
        self.assertEqual(files, [os.path.join("export", "src", "manifest.json")])
        f = self.first(self.iout)
        e = self.first()
        self.assertEqual((f["verdict"], f["did"], f["check"], f["exported"], f["verified"]),
                         ("HOLD", "inventoried", "none", "0", "-"))
        for k in ("branches", "detached", "reflog_only", "worktrees", "stashes", "absorbed", "remote_missing"):
            self.assertEqual(f[k], e[k], k)
        self.assertIn("and export it", self.iout)

    def test_independent_restore_matches_source(self):
        """Rebuild from the export folder and the remote alone, without the script's own proof."""
        sb, fx = self.sb, self.fx
        rs = sb.path("restore")
        sb.git("clone", "-q", "--no-checkout", fx["remote"], rs)
        for b in self.m["bundles"]:
            sb.git("fetch", "-q", os.path.join(self.export_dir, b["file"]),
                   "+refs/hub-port/*:refs/hub-port/*", cwd=rs)
            for r in b["refs"]:
                self.assertEqual(sb.out("rev-parse", r["ref"], cwd=rs), r["sha"])
        for name in ("side", "feat/sub/x", "absorbed", "gone", "feature"):
            sha = sb.out("rev-parse", name, cwd=fx["src"])
            self.assertEqual(sb.out("cat-file", "-t", sha, cwd=rs), "commit")
        merge = sb.out("rev-parse", "side", cwd=fx["src"])
        self.assertEqual(len(sb.out("rev-list", "--parents", "-n1", merge, cwd=rs).split()), 3)
        for w, tree in (("wt-0", fx["src"]), ("wt-1", fx["wt"])):
            d = os.path.join(self.export_dir, w)
            with open(os.path.join(d, "head.txt")) as fh:
                head = fh.read().strip()
            sb.git("checkout", "-q", "-f", "--detach", head, cwd=rs)
            sb.git("clean", "-qfdx", cwd=rs)
            for name, flags in (("index.diff", ["--index"]), ("worktree.diff", [])):
                if os.path.getsize(os.path.join(d, name)):
                    sb.git("apply", *flags, os.path.join(d, name), cwd=rs)
            idx = os.path.join(sb.root, "idx-copy")
            gitpath = sb.out("rev-parse", "--path-format=absolute", "--git-path", "index", cwd=tree)
            with open(gitpath, "rb") as a, open(idx, "wb") as b:
                b.write(a.read())
            env = {"GIT_INDEX_FILE": idx, "GIT_OPTIONAL_LOCKS": "0"}
            self.assertEqual(sb.out("ls-files", "-s", cwd=tree, env=env), sb.out("ls-files", "-s", cwd=rs))
            for line in sb.out("ls-files", cwd=rs).splitlines():
                a, b = os.path.join(tree, line), os.path.join(rs, line)
                self.assertEqual(os.path.exists(a), os.path.exists(b), line)
                if os.path.exists(a):
                    with open(a, "rb") as x, open(b, "rb") as y:
                        self.assertEqual(x.read().replace(b"\r\n", b"\n"), y.read().replace(b"\r\n", b"\n"), line)
            os.remove(idx)
        sb.git("checkout", "-q", "-f", "--detach", sb.out("rev-parse", "HEAD", cwd=fx["src"]), cwd=rs)
        sb.git("apply", "--index", os.path.join(self.export_dir, "wt-0", "index.diff"), cwd=rs)
        sb.git("apply", os.path.join(self.export_dir, "wt-0", "worktree.diff"), cwd=rs)
        status = sb.out("status", "--porcelain", cwd=rs)
        self.assertRegex(status, r"(?m)^MM r\.txt$")       # T9-14: staged then reverted survives
        self.assertRegex(status, r"(?m)^D  d\.txt$")
        self.assertRegex(status, r"(?m)^ D e\.txt$")
        rmtree(rs)


class NoRemoteDetached(unittest.TestCase):
    """A repo with no remote, on a detached HEAD with dirty edits (T9-21, T9-22)."""

    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)

    def test_everything_exported_and_verified_against_an_empty_repo(self):
        sb = self.sb
        src = sb.path("solo")
        sb.git("init", "-q", src)
        sb.commit(src, "one", {"a.txt": "a\n"})
        sb.commit(src, "two", {"b.txt": "b\n"})
        sb.git("checkout", "-q", "-b", "dev", cwd=src)
        sb.commit(src, "dev", {"c.txt": "c\n"})
        sb.git("checkout", "-q", "--detach", "main", cwd=src)
        detached = sb.commit(src, "x", {"x.txt": "x\n"})
        sb.write(src, "new.txt", "new\n")
        sb.git("add", "new.txt", cwd=src)
        sb.write(src, "a.txt", "a edited\n")
        before = tree_digest(src)
        run = sb.path("run")
        code, out, err = run_script("export", src, "--out", run)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(tree_digest(src), before)
        f = parse_first_line(out.splitlines()[0])
        self.assertEqual((f["verdict"], f["branches"], f["detached"], f["remote_missing"], f["exported"],
                          f["verified"]), ("MOVE", "2", "1", "0", "3", "yes"))
        self.assertIn("remote none", out)
        m = load_manifest(os.path.join(run, "export", "solo"))
        self.assertEqual(m["inventory"]["remote"], "none")
        b = next(b for b in m["bundles"] if b["kind"] == "detached")
        self.assertEqual(b["refs"][0]["sha"], detached)

    def test_unborn_head_with_staged_files(self):
        sb = self.sb
        src = sb.path("fresh")
        sb.git("init", "-q", src)
        sb.write(src, "first.txt", "first\n")
        sb.git("add", "first.txt", cwd=src)
        sb.write(src, "first.txt", "first, edited\n")
        before = tree_digest(src)
        run = sb.path("run")
        code, out, err = run_script("export", src, "--out", run)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(tree_digest(src), before)
        f = parse_first_line(out.splitlines()[0])
        self.assertEqual((f["verdict"], f["exported"], f["verified"]), ("MOVE", "0", "yes"))
        with open(os.path.join(run, "export", "fresh", "wt-0", "head.txt")) as fh:
            self.assertEqual(fh.read().strip(), "unborn")


class ForcePushedRemote(unittest.TestCase):
    """A tracking ref the remote no longer holds must not cut a bundle short."""

    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)

    def test_bundle_still_replays(self):
        sb = self.sb
        remote = sb.bare()
        src = sb.clone(remote, "src")
        sb.commit(src, "base", {"a.txt": "a\n"})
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
        before = tree_digest(src, remote)
        run = sb.path("run")
        code, out, err = run_script("export", src, "--allow-remote", "origin", "--out", run)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(tree_digest(src, remote), before)
        f = parse_first_line(out.splitlines()[0])
        self.assertEqual((f["verified"], f["remote_missing"], f["branches"]), ("yes", "1", "2"))


class UnreachableRemote(unittest.TestCase):
    """A replay that cannot run is HOLD, exit 1, and the bundles stay."""

    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)

    def test_hold_and_bundles_stay(self):
        sb = self.sb
        remote = sb.bare()
        src = sb.clone(remote, "src")
        sb.commit(src, "base", {"a.txt": "a\n"})
        sb.git("push", "-q", "origin", "main", cwd=src)
        sb.git("checkout", "-q", "-b", "work", cwd=src)
        sb.commit(src, "w", {"w.txt": "w\n"})
        sb.git("remote", "set-url", "origin", sb.path("nowhere.git"), cwd=src)
        before = tree_digest(src)
        run = sb.path("run")
        code, out, err = run_script("export", src, "--allow-remote", "origin", "--out", run)
        self.assertEqual(code, 1, out + err)
        self.assertEqual(tree_digest(src), before)
        f = parse_first_line(out.splitlines()[0])
        self.assertEqual((f["verdict"], f["did"], f["check"], f["verified"], f["exported"]),
                         ("HOLD", "exported", "fail", "no", "1"))
        self.assertIn("Held: remote origin could not be read", out)
        self.assertTrue(os.path.isfile(os.path.join(run, "export", "src", "tip-1.bundle")))


class ExportPolicy(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)
        self.src = self.sb.path("src")
        self.sb.git("init", "-q", self.src)
        self.sb.commit(self.src, "base", {"base.txt": "original"})
        self.run_dir = self.sb.path("result")

    def invoke(self, *args):
        return run_script("export", self.src, "--out", self.run_dir, *args)

    def held(self, *args):
        before = tree_digest(self.src)
        code, out, err = self.invoke(*args)
        self.assertEqual(code, 3, out + err)
        self.assertIn("excluded", out.lower())
        self.assertFalse(os.path.exists(self.run_dir))
        self.assertEqual(before, tree_digest(self.src))

    def excluded_worktree(self, *args):
        linked = self.sb.path("linked")
        self.sb.git("worktree", "add", "-q", *args, linked, "main", cwd=self.src)
        self.sb.commit(linked, "linked only", {"local.txt": "fictional"})
        return linked

    def test_excluded_detached_worktree(self):
        linked = self.excluded_worktree("--detach")
        self.held("--refuse", linked)

    def test_excluded_branch_worktree(self):
        linked = self.excluded_worktree("-b", "topic")
        self.held("--refuse", linked)

    def test_excluded_worktree_inventory(self):
        linked = self.excluded_worktree("-b", "topic")
        before = tree_digest(self.src, linked)
        code, out, err = self.invoke("--inventory-only", "--refuse", linked)
        self.assertEqual(code, 0, out + err)
        folder = os.path.join(self.run_dir, "export", "src")
        manifest = load_manifest(folder)
        self.assertTrue(manifest["inventory"]["worktrees"][1]["refused"])
        self.assertEqual(os.listdir(folder), ["manifest.json"])
        self.assertEqual(before, tree_digest(self.src, linked))

    def test_worktree_reported_by_alias(self):
        from scripts import hub_port
        from tests.gitfixture import GIT

        target = self.sb.path("linked")
        self.sb.git("worktree", "add", "-q", "--detach", target, "main", cwd=self.src)
        alias = self.sb.path("alias")
        self.sb.junction(alias, target)
        rows = self.sb.git("worktree", "list", "--porcelain", "-z", cwd=self.src).stdout
        worktrees = hub_port.parse_worktrees(rows)
        # Recent Git resolves the junction. Model a listing retaining its spelling.
        worktrees[1].path = alias
        ex = hub_port.Export(GIT, self.src, self.run_dir, "test", True, [],
                             [os.path.join(target, "base.txt")])
        with patch.dict(os.environ, NC3_PORT_ROOT=self.sb.root), \
                patch.object(hub_port, "parse_worktrees", return_value=worktrees):
            ex.prepare()
            self.assertTrue(ex.excluded("base.txt"))
            self.assertFalse(ex.excluded("other.txt"))

    def test_refuse_via_junction(self):
        self.sb.junction(self.sb.path("alias"), self.src)
        self.sb.commit(self.src, "prior", {"internal/a.txt": "fictional"})
        self.sb.git("rm", "internal/a.txt", cwd=self.src)
        self.sb.commit(self.src, "removed")
        self.held("--refuse", self.sb.path("alias", "internal"))

    def test_deny_via_junction(self):
        self.sb.junction(self.sb.path("alias"), self.src)
        with patch.dict(os.environ, NC3_PORT_DENY=self.sb.path("alias", "base.txt")):
            self.held("--inventory-only")

    def test_environment_folder(self):
        self.sb.commit(self.src, "config", {".env/settings": "fictional"})
        self.held("--inventory-only")

    def test_private_index(self):
        self.sb.write(self.src, "journal/staged.txt", "fictional")
        self.sb.git("add", "journal/staged.txt", cwd=self.src)
        self.held()

    def test_private_history_after_deletion(self):
        self.sb.commit(self.src, "prior", {"personal/sealed/old.txt": "fictional"})
        self.sb.git("rm", "personal/sealed/old.txt", cwd=self.src)
        self.sb.commit(self.src, "removed")
        self.held()

    def test_private_reflog_only(self):
        self.sb.commit(self.src, "prior", {"Soul.md": "fictional"})
        self.sb.git("reset", "--hard", "HEAD~1", cwd=self.src)
        self.held()

    def test_private_stash(self):
        self.sb.write(self.src, ".env.local", "fictional")
        self.sb.git("stash", "push", "-u", cwd=self.src)
        self.held()

    def test_operator_exclusion_in_history(self):
        self.sb.commit(self.src, "prior", {"internal/a.txt": "fictional"})
        self.sb.git("rm", "internal/a.txt", cwd=self.src)
        self.sb.commit(self.src, "removed")
        self.held("--refuse", os.path.join(self.src, "internal"))

    def test_offline_inventory(self):
        self.sb.git("remote", "add", "origin", self.sb.path("missing.git"), cwd=self.src)
        code, out, err = self.invoke("--inventory-only")
        self.assertEqual(code, 0, out + err)
        m = load_manifest(os.path.join(self.run_dir, "export", "src"))
        self.assertEqual(m["remotes"], [])
        self.assertTrue(m["inventory"]["upper_bound"])

    def test_only_selected_remote(self):
        self.sb.git("remote", "add", "primary", self.sb.bare(), cwd=self.src)
        self.sb.git("remote", "add", "other", self.sb.path("missing.git"), cwd=self.src)
        code, out, err = self.invoke("--allow-remote", "primary")
        self.assertEqual(code, 0, out + err)
        m = load_manifest(os.path.join(self.run_dir, "export", "src"))
        self.assertEqual([r["name"] for r in m["remotes"]], ["primary"])

    def test_unknown_remote(self):
        code, out, err = self.invoke("--allow-remote", "missing")
        self.assertEqual(code, 2)
        self.assertIn("remote", out.lower())
        self.assertFalse(os.path.exists(self.run_dir))


class Refusals(unittest.TestCase):
    """Bad input exits 2 and writes nothing; a filter driver holds with exit 3."""

    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)
        sb = self.sb
        self.src = sb.path("src")
        sb.git("init", "-q", self.src)
        sb.commit(self.src, "base", {"a.txt": "a\n", "dir/b.txt": "b\n"})
        self.before = tree_digest(self.src)

    def expect(self, code, *args):
        run = self.sb.path("run")
        got, out, err = run_script("export", *args)
        self.assertEqual(got, code, out + err)
        f = parse_first_line(out.splitlines()[0])
        self.assertEqual((f["verdict"], f["did"], f["wrote"]), ("HOLD", "held", "none"))
        self.assertEqual(tree_digest(self.src), self.before)
        return out, run

    def test_refused_root(self):
        livehub = self.sb.path("livehub")
        repo = os.path.join(livehub, "repo")
        self.sb.git("init", "-q", repo)
        self.sb.commit(repo, "x", {"x.txt": "x\n"})
        hub_before = tree_digest(livehub)
        run = self.sb.path("run")
        code, out, _ = run_script("export", repo, "--out", run, "--refuse", livehub)
        self.assertEqual(code, 2)
        self.assertIn("refused path", out)
        self.assertEqual(tree_digest(livehub), hub_before)
        self.assertFalse(os.path.exists(run))

    def test_run_folder_inside_checkout(self):
        out, _ = self.expect(2, self.src, "--out", os.path.join(self.src, "run"))
        self.assertIn("inside the checkout", out)
        self.assertFalse(os.path.exists(os.path.join(self.src, "run")))

    def test_not_a_checkout_root(self):
        out, run = self.expect(2, os.path.join(self.src, "dir"), "--out", self.sb.path("run"))
        self.assertFalse(os.path.exists(run))

    def test_export_folder_not_empty(self):
        run = self.sb.path("run")
        os.makedirs(os.path.join(run, "export", "src"))
        with open(os.path.join(run, "export", "src", "old.txt"), "w") as fh:
            fh.write("old")
        out, _ = self.expect(2, self.src, "--out", run)
        self.assertIn("already holds files", out)

    def test_copy_outside(self):
        self.sb.write(self.sb.root, "elsewhere.txt", "e\n")
        out, _ = self.expect(2, self.src, "--out", self.sb.path("run"), "--copy", self.sb.path("elsewhere.txt"))
        self.assertIn("not inside a worktree", out)

    def test_filter_driver_is_held(self):
        sb = self.sb
        sb.git("config", "filter.fake.clean", "cat", cwd=self.src)
        sb.git("config", "filter.fake.smudge", "cat", cwd=self.src)
        sb.commit(self.src, "attrs", {".gitattributes": "*.dat filter=fake\n", "x.dat": "data\n"})
        before = tree_digest(self.src)
        run = sb.path("run")
        code, out, err = run_script("export", self.src, "--out", run)
        self.assertEqual(code, 3, out + err)
        f = parse_first_line(out.splitlines()[0])
        self.assertEqual((f["verdict"], f["did"], f["check"], f["wrote"]), ("HOLD", "held", "held", "none"))
        self.assertIn("filter driver fake", out)
        self.assertEqual(tree_digest(self.src), before)
        self.assertFalse(os.path.exists(run))


if __name__ == "__main__":
    unittest.main()
