#!/usr/bin/env python3
"""hub_port.py: the mechanical half of the hub-port skill (nc3-delivery-hub-port-skill).

The local assessment and export commands do not migrate projects.

    python -I <abs path>\\hub_port.py export <checkout> [--out <run folder>] [--run <id>]
                                             [--inventory-only] [--copy <path>]...

It counts the work in a code checkout that no remote head holds (branches, a
detached HEAD, reflog-only commits, linked worktrees, stashes), writes it as git
bundles and diffs into the run folder, and proves the export replays in a temp
clone of the remote. The first line of stdout is the report line (spec section 10).

The source checkout is never written:
- every git call on it sets GIT_OPTIONAL_LOCKS=0 and GIT_NO_LAZY_FETCH=1 and reads
  the index through a copy (GIT_INDEX_FILE), because `git diff` rewrites a
  stat-dirty index even with optional locks off;
- every git step that writes (temp refs, merge-tree, bundle) runs in
  <run>\\scratch.git, a bare repo whose objects\\info\\alternates names the
  source's object folder; the proof runs in a temp folder;
- a checkout whose tracked files use a filter driver (Git LFS, for example) is
  held, because git runs the driver on reads and the driver may write under .git.

Exit codes: 0 done (inventory written, or export verified); 1 export not verified
(HOLD, the bundles stay) or an unexpected git error; 2 refused input; 3 held
before anything was exported.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

VERSION = "0.4.0"
STAMP = "nc3-tstack hub-port " + VERSION


def exclusion_roots(paths):
    # Keep the requested spelling and the resolved target. For historical
    # entries a parent junction may still exist even if the leaf is gone.
    return tuple(dict.fromkeys(alias for path in paths if path
                               for alias in (os.path.abspath(path), os.path.realpath(path))))


REFUSED_ROOTS = exclusion_roots(os.environ.get("NC3_PORT_DENY", "").split(os.pathsep))


def authorized(path):
    boundary = os.environ.get("NC3_PORT_ROOT")
    if not boundary or not os.path.isabs(boundary) or os.path.dirname(os.path.realpath(boundary)) == os.path.realpath(boundary):
        raise Refused("Set NC3_PORT_ROOT to an approved non-root staging directory")
    for candidate in (os.path.abspath(path), os.path.realpath(path)):
        if not is_under(candidate, os.path.realpath(boundary)) or is_private(candidate) or any(
                is_under(candidate, p) for p in REFUSED_ROOTS):
            raise Refused("Outside approved scope or excluded")
    return os.path.realpath(path)


# Ignored folders and files that are listed by count only (spec 9.2, "disposable").
DISPOSABLE_DIRS = frozenset({
    "node_modules", "__pycache__", ".venv", "venv", ".tox", ".nox", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".next", ".nuxt", ".turbo", ".parcel-cache",
    ".gradle", ".cache", "target", "bin", "obj", "dist", "build", "coverage",
})
DISPOSABLE_SUFFIXES = (".pyc", ".pyo")
DISPOSABLE_NAMES = frozenset({".ds_store", "thumbs.db"})

EMPTY_TREE = {
    "sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
    "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321",
}
NET_TIMEOUT = 600
HEX = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")

# Repo-location variables a caller may have set; the script names every repo itself.
_STRIP_ENV = frozenset({
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_PREFIX",
    "GIT_QUARANTINE_PATH", "GIT_INTERNAL_SUPER_PREFIX",
})
_FIXED_ENV = {
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_NO_REPLACE_OBJECTS": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "never",
    "GIT_PAGER": "cat",
    "LC_ALL": "C",
    "LANG": "C",
}
_READ_CFG = ("core.fsmonitor=false", "gc.auto=0", "maintenance.auto=false", "core.pager=cat")
_DIFF_FLAGS = (
    "--binary", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
    "--no-relative", "--src-prefix=a/", "--dst-prefix=b/", "--submodule=short",
    "--ignore-submodules=dirty",
)


class Refused(Exception):
    """Bad input. Exit 2; nothing is exported."""


class Held(Exception):
    """The checkout cannot be read without risk of a write. Exit 3."""


class GitError(Exception):
    def __init__(self, args, code, stderr):
        self.code = code
        msg = "git %s exited %s: %s" % (" ".join(args[:3]), code, stderr.strip()[:400])
        super().__init__(redact(msg))


# ---------------------------------------------------------------- helpers

def redact(text):
    """Drop user:password from any URL in the text."""
    return re.sub(r"(\w+://)[^/@\s]+@", r"\1", text)


def norm(path):
    return os.path.normcase(os.path.abspath(path))


def is_under(path, root):
    p, r = norm(path), norm(root)
    try:
        return os.path.commonpath([p, r]) == r
    except ValueError:  # different drives
        return False


def _parts(rel):
    return [p.lower() for p in re.split(r"[\\/]+", rel) if p]


def is_private(rel):
    """Private environment files, soul.md, journals and personal/sealed."""
    parts = _parts(rel)
    if not parts:
        return False
    if any(part == ".env" or (part.startswith(".env.") and part not in (".env.example", ".env.sample"))
           for part in parts):
        return True
    if parts[-1] == "soul.md" or "journal" in parts:
        return True
    return any(a == "personal" and b == "sealed" for a, b in zip(parts, parts[1:]))


def is_disposable(rel):
    parts = _parts(rel)
    if not parts:
        return False
    if any(p in DISPOSABLE_DIRS for p in parts):
        return True
    return parts[-1].endswith(DISPOSABLE_SUFFIXES) or parts[-1] in DISPOSABLE_NAMES


def is_link(path):
    try:
        if os.path.islink(path):
            return True
        return bool(getattr(os.path, "isjunction", lambda _p: False)(path))
    except OSError:
        return False


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rmtree(path):
    def onexc(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass
    if os.path.lexists(path):
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=onexc)
        else:  # pragma: no cover
            shutil.rmtree(path, onerror=onexc)


def decode(b):
    return b.decode("utf-8", "surrogateescape")


def zsplit(b):
    return [decode(x) for x in b.split(b"\0") if x]


class Git:
    """Runs git by its full path with a fixed, read-safe environment."""

    def __init__(self, exe, cfg=()):
        self.exe = exe
        self.cfg = []
        for c in _READ_CFG + tuple(cfg):
            self.cfg += ["-c", c]
        env = {k: v for k, v in os.environ.items() if k.upper() not in _STRIP_ENV}
        env.update(_FIXED_ENV)
        self.env = env

    def run(self, *args, cwd=None, env=None, stdin=None, check=True, timeout=None, out=None):
        cmd = [self.exe, *self.cfg, *args]
        e = {**self.env, **env} if env else self.env
        kw = dict(cwd=cwd, env=e, timeout=timeout, stderr=subprocess.PIPE)
        if stdin is None:
            kw["stdin"] = subprocess.DEVNULL
        else:
            kw["input"] = stdin
        try:
            if out:
                with open(out, "wb") as fh:
                    p = subprocess.run(cmd, stdout=fh, **kw)
                stdout = b""
            else:
                p = subprocess.run(cmd, stdout=subprocess.PIPE, **kw)
                stdout = p.stdout
        except subprocess.TimeoutExpired:
            if check:
                raise GitError(list(args), "timeout", "no answer in %ss" % timeout)
            return -1, b"", b"timeout"
        if check and p.returncode != 0:
            raise GitError(list(args), p.returncode, decode(p.stderr))
        return p.returncode, stdout, p.stderr

    def text(self, *args, **kw):
        return decode(self.run(*args, **kw)[1])


class Worktree:
    def __init__(self, path):
        self.path = os.path.normpath(path)
        self.head = None        # None when unborn
        self.branch = None
        self.detached = False
        self.bare = False
        self.missing = False
        self.refused = False
        self.locked = False
        self.prunable = False
        self.main = False
        self.dirty = None
        self.index_path = None
        self.reflog_path = None
        self.index_copy = None

    @property
    def readable(self):
        return not (self.bare or self.missing or self.refused)

    @property
    def env(self):
        return {"GIT_INDEX_FILE": self.index_copy}


def parse_worktrees(raw):
    wts, cur = [], None
    for field in raw.split(b"\0"):
        if not field:
            cur = None
            continue
        key, _, val = decode(field).partition(" ")
        if key == "worktree":
            cur = Worktree(val)
            wts.append(cur)
        elif cur is None:
            continue
        elif key == "HEAD":
            cur.head = None if set(val) == {"0"} else val
        elif key == "branch":
            cur.branch = val
        elif key == "detached":
            cur.detached = True
        elif key == "bare":
            cur.bare = True
        elif key == "locked":
            cur.locked = True
        elif key == "prunable":
            cur.prunable = True
    if wts:
        wts[0].main = True
    return wts


# ---------------------------------------------------------------- export

class Export:
    def __init__(self, git_exe, checkout, run_dir, run_id, inventory_only, copies, refuse, allow_remote=()):
        self.git_exe = git_exe
        self.checkout_arg = checkout
        self.run_dir = os.path.abspath(run_dir)
        self.run_id = run_id
        self.inventory_only = inventory_only
        self.copy_args = list(copies)
        self.allow_remote = tuple(dict.fromkeys(allow_remote))
        self.roots = REFUSED_ROOTS + exclusion_roots(refuse)
        self.src = Git(git_exe)
        self.name = os.path.basename(os.path.normpath(os.path.abspath(checkout))) or "-"
        self.holds = []
        self.notes = []
        self.fails = []
        self.wrote = None
        self.created_run_dir = False
        self.tmp = None
        self.scratch = None
        self.export_dir = None
        self.copies = []          # (worktree, rel, real path)
        self.inv = {}
        self.tips = []
        self.reflog_tips = []
        self.bundles = []         # dict(file, refs:[(ref, sha)], ...)
        self.wt_exports = []
        self.proof = None
        self.files = {}

    # .......................................................... preparation

    def _refused(self, path):
        # Outside the approved boundary aborts the export. Additional operator
        # exclusions within it can instead be reported as refused worktrees.
        authorized(path)
        return any(is_under(path, r) for r in self.roots)

    def _guard(self, path, what):
        if self._refused(path):
            raise Refused("%s is a refused path or under one: %s" % (what, path))

    def prepare(self):
        authorized(self.checkout_arg)
        cp = os.path.abspath(self.checkout_arg)
        self._guard(cp, "the checkout")
        if not os.path.isdir(cp):
            raise Refused("not a folder: %s" % cp)
        real = os.path.realpath(cp)
        self._guard(real, "the checkout (resolved)")
        dotgit = os.path.join(real, ".git")
        if os.path.isfile(dotgit):
            with open(dotgit, "r", encoding="utf-8", errors="replace") as fh:
                line = fh.readline().strip()
            if not line.startswith("gitdir:"):
                raise Refused("unreadable .git file in %s" % real)
            gitdir = os.path.abspath(os.path.join(real, line[7:].strip()))
            self._guard(gitdir, "the checkout's git folder")
            gitdir = os.path.realpath(gitdir)
            self._guard(gitdir, "the checkout's git folder (resolved)")
            commondir = os.path.join(gitdir, "commondir")
            if os.path.isfile(commondir):
                with open(commondir, "r", encoding="utf-8", errors="replace") as fh:
                    common = os.path.abspath(os.path.join(gitdir, fh.readline().strip()))
                self._guard(common, "the checkout's common git folder")
        elif not os.path.isdir(dotgit):
            raise Refused("not a checkout root (no .git): %s" % real)
        self.checkout = real
        try:
            lines = self.src.text("rev-parse", "--path-format=absolute", "--show-toplevel",
                                  "--git-common-dir", "--show-object-format", cwd=real).splitlines()
        except GitError as e:
            raise Refused("git cannot read %s: %s" % (real, e))
        top, common, self.fmt = os.path.normpath(lines[0]), os.path.normpath(lines[1]), lines[2]
        if norm(top) != norm(real):
            raise Refused("give the checkout's root folder (%s), not %s" % (top, real))
        self.common = os.path.realpath(common)
        self._guard(self.common, "the common git folder")
        self.objects = os.path.join(self.common, "objects")

        self.worktrees = parse_worktrees(self.src.run("worktree", "list", "--porcelain", "-z", cwd=real)[1])
        if not self.worktrees:
            raise Refused("git listed no worktrees for %s" % real)
        for wt in self.worktrees:
            if self._refused(wt.path):
                wt.refused = True
            elif not wt.bare and not os.path.isdir(wt.path):
                wt.missing = True
            elif not wt.bare and self._refused(os.path.realpath(wt.path)):
                wt.refused = True
        # Worktrees share history. Skipping one folder cannot exclude its commits
        # from other branch, stash or reflog bundles.
        if not self.inventory_only and any(w.refused for w in self.worktrees):
            raise Held("An excluded worktree shares repository history. No export written.")
        # Worktree listings can use a different spelling from operator exclusions.
        self.worktree_roots = exclusion_roots(w.path for w in self.worktrees if w.readable)
        main = self.worktrees[0]
        if main.bare:
            base = os.path.basename(self.common.rstrip("\\/"))
            self.name = base[:-4] if base.lower().endswith(".git") else base
        else:
            self.name = os.path.basename(main.path) or "-"
        self.home = main.path if main.readable else real

        # The run folder: never inside the source, never under a refused root.
        self._guard(self.run_dir, "the run folder")
        run_real = os.path.realpath(self.run_dir)
        self._guard(run_real, "the run folder (resolved)")
        for wt in self.worktrees:
            if not wt.bare and (is_under(run_real, wt.path) or is_under(self.run_dir, wt.path)):
                raise Refused("the run folder is inside the checkout %s" % wt.path)
        if is_under(run_real, self.common):
            raise Refused("the run folder is inside the git folder %s" % self.common)
        self.export_dir = os.path.join(self.run_dir, "export", self.name)
        if os.path.isdir(self.export_dir) and os.listdir(self.export_dir):
            raise Refused("the export folder already holds files: %s" % self.export_dir)
        self.scratch = os.path.join(self.run_dir, "scratch.git")
        if os.path.lexists(self.scratch):
            raise Refused("%s is left from an earlier run; remove it first" % self.scratch)

        # --copy: each must be a plain file inside a worktree, outside .git, not private.
        for c in self.copy_args:
            full = os.path.abspath(c if os.path.isabs(c) else os.path.join(self.home, c))
            owners = [w for w in self.worktrees if w.readable and is_under(full, w.path)]
            if not owners:
                raise Refused("--copy %s is not inside a worktree of this checkout" % c)
            wt = max(owners, key=lambda w: len(w.path))
            rel = os.path.relpath(full, wt.path).replace("\\", "/")
            if self.excluded(rel) or ".git" in _parts(rel):
                raise Refused("--copy %s names a private or git path" % c)
            if is_link(full) or not is_under(os.path.realpath(full), os.path.realpath(wt.path)):
                raise Refused("--copy %s resolves outside its worktree" % c)
            if not os.path.isfile(full):
                raise Refused("--copy %s is not a file" % c)
            self.copies.append((wt, rel, os.path.realpath(full)))

    def make_dirs(self):
        if not os.path.isdir(self.run_dir):
            os.makedirs(self.run_dir)
            self.created_run_dir = True
        self.tmp = tempfile.mkdtemp(prefix="tmp-", dir=self.run_dir)
        self.nohooks = os.path.join(self.tmp, "nohooks")
        os.makedirs(self.nohooks)
        self.tg = Git(self.git_exe, cfg=(
            "core.hooksPath=" + self.nohooks.replace("\\", "/"), "advice.detachedHead=false",
            "apply.whitespace=nowarn", "fetch.recurseSubmodules=false", "submodule.recurse=false",
            "fetch.writeCommitGraph=false",
        ))
        for i, wt in enumerate(self.worktrees):
            if not wt.readable:
                continue
            lines = self.src.text("rev-parse", "--path-format=absolute", "--git-path", "index",
                                  "--git-path", "logs/HEAD", cwd=wt.path).splitlines()
            wt.index_path, wt.reflog_path = (os.path.normpath(x) for x in lines[:2])
            wt.index_copy = os.path.join(self.tmp, "index-%d" % i)
            if os.path.isfile(wt.index_path):
                shutil.copyfile(wt.index_path, wt.index_copy)
        # Belt and braces: a source call that names no index of its own gets one in tmp.
        self.src.env["GIT_INDEX_FILE"] = os.path.join(self.tmp, "index-guard")

    def excluded(self, rel):
        if is_private(rel):
            return True
        return any(is_under(os.path.join(path, rel), root)
                   for root in self.roots for path in self.worktree_roots)

    def check_tracked(self):
        # Both sides of staged changes matter, including deleted files.
        for wt in self.worktrees:
            if not wt.readable:
                continue
            for args in [("ls-files", "-z")] + ([("ls-tree", "-rz", "--name-only", wt.head)] if wt.head else []):
                names = self.src.run(*args, cwd=wt.path, env=wt.env)[1]
                if any(self.excluded(rel) for rel in zsplit(names)):
                    raise Held("An excluded path is tracked. No export written.")

    def check_history(self):
        # Use the scratch repository and the same positive and negative commits
        # as the bundles. Include merge sides, deleted names and reflog tips.
        tips = {t["sha"] for t in self.tips} | set(self.reflog_tips)
        if not tips:
            return
        revs = sorted(tips) + ["^" + sha for sha in self.not_set]
        cmd = [self.tg.exe, *self.tg.cfg, "--git-dir=" + self.scratch, "log", "--stdin",
               "--root", "-m", "--full-history", "--no-renames", "--no-ext-diff",
               "--no-textconv", "--no-show-signature", "--format=", "--name-only", "-z"]
        with tempfile.TemporaryFile(dir=self.tmp) as source:
            source.write(("\n".join(revs) + "\n").encode("ascii"))
            source.seek(0)
            with subprocess.Popen(cmd, env=self.tg.env, stdin=source, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL) as proc:
                pending = b""
                try:
                    for block in iter(lambda: proc.stdout.read(65536), b""):
                        *paths, pending = (pending + block).split(b"\0")
                        if any(self.excluded(decode(path)) for path in paths if path):
                            raise Held("An excluded path occurs in export history. No export written.")
                    if proc.wait() or pending:
                        raise Held("Cannot verify the export history. No export written.")
                finally:
                    if proc.poll() is None:
                        proc.kill()

    def check_filters(self):
        rc, out, _ = self.src.run("config", "--get-regexp", r"^filter\..*\.(clean|process)$",
                                  cwd=self.home, check=False)
        drivers = set()
        for line in decode(out).splitlines():
            key = line.split(" ", 1)[0]
            drivers.add(key[len("filter."):].rsplit(".", 1)[0])
        if not drivers:
            return
        hits, used = 0, set()
        for wt in self.worktrees:
            if not wt.readable:
                continue
            files = self.src.run("ls-files", "-z", cwd=wt.path, env=wt.env)[1]
            if not files:
                continue
            attrs = zsplit(self.src.run("check-attr", "-z", "--stdin", "filter", cwd=wt.path,
                                        env=wt.env, stdin=files)[1])
            for i in range(0, len(attrs) - 2, 3):
                if attrs[i + 2] in drivers:
                    hits += 1
                    used.add(attrs[i + 2])
        if hits:
            raise Held("%d tracked files use the filter driver %s; git runs it on reads and "
                       "it may write under .git, so the export is not run" % (hits, ", ".join(sorted(used))))

    def snapshot(self, tag):
        g, snap = self.src, {}
        snap["refs"] = g.text("for-each-ref", "--format=%(refname) %(objectname)", cwd=self.home)
        snap["worktrees"] = g.run("worktree", "list", "--porcelain", "-z", cwd=self.home)[1]
        snap["objects"] = g.text("count-objects", "-v", cwd=self.home)
        for i, wt in enumerate(self.worktrees):
            if not wt.readable:
                continue
            snap["index-%d" % i] = sha256_file(wt.index_path) if os.path.isfile(wt.index_path) else None
            copy = os.path.join(self.tmp, "snap-%s-%d" % (tag, i))
            if os.path.isfile(wt.index_path):
                shutil.copyfile(wt.index_path, copy)
            snap["status-%d" % i] = g.run("status", "--porcelain=v2", "-z", "--branch",
                                          "--untracked-files=normal", cwd=wt.path,
                                          env={"GIT_INDEX_FILE": copy})[1]
        return snap

    def init_scratch(self):
        self.tg.run("init", "-q", "--bare", "--template=", "--object-format=" + self.fmt, self.scratch)
        info = os.path.join(self.scratch, "objects", "info")
        os.makedirs(info, exist_ok=True)
        with open(os.path.join(info, "alternates"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(self.objects.replace("\\", "/") + "\n")

    def scr(self, *args, **kw):
        return self.tg.run("--git-dir=" + self.scratch, *args, **kw)

    # ............................................................ inventory

    def _present(self, shas):
        shas = list(dict.fromkeys(shas))
        if not shas:
            return {}
        out = self.src.text("cat-file", "--batch-check", cwd=self.home,
                            stdin=("\n".join(shas) + "\n").encode())
        found = {}
        for line in out.splitlines():
            f = line.split()
            if len(f) >= 2 and f[1] != "missing":
                found[f[0]] = f[1]
        return found

    def _refs(self, prefix=None):
        args = ["for-each-ref", "--format=%(refname)%00%(objectname)%00%(objecttype)%00%(*objectname)%00%(*objecttype)"]
        if prefix:
            args.append(prefix)
        rows = []
        for line in self.src.text(*args, cwd=self.home).splitlines():
            name, sha, typ, psha, ptyp = (line.split("\0") + [""] * 5)[:5]
            commit = sha if typ == "commit" else (psha if ptyp == "commit" else None)
            rows.append((name, sha, commit))
        return rows

    def _unpushed(self, tip):
        stdin = tip + "\n" + "".join("^%s\n" % s for s in self.not_set)
        return int(self.src.text("rev-list", "--count", "--stdin", cwd=self.home, stdin=stdin.encode()).strip())

    def inventory(self):
        g = self.src
        heads = [(n[len("refs/heads/"):], c) for n, _s, c in self._refs("refs/heads/") if c]
        tracking = [(n[len("refs/remotes/"):], c) for n, _s, c in self._refs("refs/remotes/") if c]
        configured = set(g.text("remote", cwd=self.home).splitlines())
        remote_names = self.allow_remote
        if any(not name or name.startswith("-") or name not in configured for name in remote_names):
            raise Refused("Name each permitted remote exactly as configured")
        skipped = configured.difference(remote_names)
        if skipped:
            self.notes.append("Skipped %d unauthorized remote(s); counts include local history." % len(skipped))
        remotes = []
        for r in remote_names:
            url = g.text("remote", "get-url", r, cwd=self.home, check=False).strip()
            rec = {"name": r, "url": url, "status": "ok", "error": None, "default": None, "heads": []}
            rc, out, err = g.run("ls-remote", "--heads", r, cwd=self.home, check=False, timeout=NET_TIMEOUT)
            if rc != 0:
                rec["status"], rec["error"] = "error", redact(decode(err).strip()[:300])
            else:
                for line in decode(out).splitlines():
                    sha, _, ref = line.partition("\t")
                    if ref.startswith("refs/heads/"):
                        rec["heads"].append({"ref": ref, "sha": sha, "local": False})
                rc2, out2, _ = g.run("ls-remote", "--symref", r, "HEAD", cwd=self.home, check=False,
                                     timeout=NET_TIMEOUT)
                for line in decode(out2).splitlines():
                    if line.startswith("ref: ") and line.endswith("\tHEAD"):
                        rec["default"] = line[5:].split("\t")[0]
            remotes.append(rec)
        present = self._present([h["sha"] for r in remotes for h in r["heads"]])
        for r in remotes:
            for h in r["heads"]:
                h["local"] = h["sha"] in present

        # What "the remote has" (spec 9.1): every remote head whose objects are here.
        # A remote whose ls-remote failed falls back to its tracking refs.
        not_set = []
        for r in remotes:
            if r["status"] == "ok":
                not_set += [h["sha"] for h in r["heads"] if h["local"]]
            else:
                pre = r["name"] + "/"
                not_set += [c for n, c in tracking if n.startswith(pre) and not n.endswith("/HEAD")]
        self.not_set = list(dict.fromkeys(not_set))
        self.remotes = remotes

        branches = []
        for name, sha in heads:
            n = self._unpushed(sha)
            if n:
                branches.append({"name": name, "sha": sha, "unpushed": n, "absorbed": False})

        # absorbed (information only): merge-tree with the remote default, in scratch.
        primary = next((r for r in remotes if r["name"] == "origin"), remotes[0] if remotes else None)
        default_sha = default_name = None
        if primary:
            dname = primary["default"]
            if not dname:
                rc, out, _ = g.run("symbolic-ref", "-q", "refs/remotes/%s/HEAD" % primary["name"],
                                   cwd=self.home, check=False)
                t = decode(out).strip()
                if rc == 0 and t.startswith("refs/remotes/%s/" % primary["name"]):
                    dname = "refs/heads/" + t[len("refs/remotes/%s/" % primary["name"]):]
            if dname:
                default_name = dname
                hit = next((h for h in primary["heads"] if h["ref"] == dname and h["local"]), None)
                if hit:
                    default_sha = hit["sha"]
                else:
                    tname = primary["name"] + "/" + dname[len("refs/heads/"):]
                    default_sha = next((c for n, c in tracking if n == tname), None)
        if default_sha:
            dtree = g.text("rev-parse", default_sha + "^{tree}", cwd=self.home).strip()
            for b in branches:
                rc, out, _ = self.scr("merge-tree", "--write-tree", "--no-messages", default_sha, b["sha"],
                                      check=False)
                if rc == 0 and decode(out).split("\n", 1)[0].strip() == dtree:
                    b["absorbed"] = True
        elif branches and remotes:
            self.notes.append("absorbed not computed: the remote default branch is not here")

        # worktrees: HEAD, dirty
        for wt in self.worktrees:
            if wt.readable:
                wt.dirty = bool(g.run("status", "--porcelain=v2", "-z", "--untracked-files=normal",
                                      cwd=wt.path, env=wt.env)[1])
        main = self.worktrees[0]
        detached = None
        if main.readable and main.detached and main.head:
            n = self._unpushed(main.head)
            if n:
                detached = {"sha": main.head, "unpushed": n}
        linked_detached = []
        for wt in self.worktrees[1:]:
            if wt.detached and wt.head:
                n = self._unpushed(wt.head)
                if n:
                    linked_detached.append((wt, n))

        stashes = [s for s in g.text("stash", "list", "--format=%H", cwd=self.home).split() if s]

        # reflog-only: commits in HEAD's reflog (each worktree) reachable from no ref.
        entries = []
        for wt in self.worktrees:
            if not wt.readable or not wt.reflog_path or not os.path.isfile(wt.reflog_path):
                continue
            with open(wt.reflog_path, "rb") as fh:
                for line in fh:
                    for f in line.split(b" ", 2)[:2]:
                        s = decode(f)
                        if HEX.match(s) and set(s) != {"0"}:
                            entries.append(s)
        entries = list(dict.fromkeys(entries))
        types = self._present(entries)
        live = [s for s in entries if types.get(s) == "commit"]
        reflog_count, reflog_missing, self.reflog_tips = 0, len(entries) - len(live), []
        if live:
            negs = [c for _n, _s, c in self._refs() if c] + [w.head for w in self.worktrees if w.head]
            stdin = "".join(s + "\n" for s in live) + "".join("^%s\n" % s for s in dict.fromkeys(negs))
            rows = [l.split() for l in self.src.text("rev-list", "--parents", "--stdin", cwd=self.home,
                                                      stdin=stdin.encode()).splitlines() if l.strip()]
            parents = {p for r in rows for p in r[1:]}
            reflog_count = len(rows)
            self.reflog_tips = [r[0] for r in rows if r[0] not in parents]

        missing = [{"remote": r["name"], "ref": h["ref"], "sha": h["sha"]}
                   for r in remotes for h in r["heads"] if not h["local"]]

        # Tips: one bundle per distinct SHA; the manifest maps each to its names.
        tips = []

        def add(sha, kind, name):
            for t in tips:
                if t["sha"] == sha:
                    t["names"].append(name)
                    return
            tips.append({"sha": sha, "kind": kind, "names": [name]})
        for b in branches:
            add(b["sha"], "branch", "refs/heads/" + b["name"])
        if detached:
            add(detached["sha"], "detached", "HEAD")
        for wt, _n in linked_detached:
            add(wt.head, "worktree", "worktree %s HEAD" % wt.path)
        for i, s in enumerate(stashes):
            add(s, "stash", "stash@{%d}" % i)
        self.tips = tips

        self.inv = {
            "remote": primary["name"] if primary else "none",
            "remote_default": default_name,
            "upper_bound": bool(skipped or missing) or any(r["status"] != "ok" for r in remotes),
            "not": self.not_set,
            "branches": branches,
            "detached": detached,
            "reflog_only": {"commits": reflog_count, "tips": self.reflog_tips,
                            "reflog_entries_missing_objects": reflog_missing},
            "worktrees": [self._wt_record(w) for w in self.worktrees],
            "stashes": [{"name": "stash@{%d}" % i, "sha": s} for i, s in enumerate(stashes)],
            "absorbed": [b["name"] for b in branches if b["absorbed"]],
            "remote_missing": missing,
        }
        self.counts = {
            "branches": len(branches),
            "detached": 1 if detached else 0,
            "reflog_only": reflog_count,
            "worktrees": len(self.worktrees) - 1,
            "stashes": len(stashes),
            "absorbed": len(self.inv["absorbed"]),
            "remote_missing": len(missing),
        }

    @staticmethod
    def _wt_record(w):
        return {"path": w.path, "main": w.main, "head": w.head, "branch": w.branch,
                "detached": w.detached, "dirty": w.dirty, "bare": w.bare, "missing": w.missing,
                "refused": w.refused, "locked": w.locked, "prunable": w.prunable}

    # ............................................................... export

    def _write_bundle(self, fname, refs, kind, names):
        stdin = "".join(r + "\n" for r, _s in refs) + "".join("^%s\n" % s for s in self.not_set)
        path = os.path.join(self.export_dir, fname)
        self.scr("bundle", "create", "-q", path, "--stdin", stdin=stdin.encode())
        self.bundles.append({"file": fname, "kind": kind, "names": names,
                             "refs": [{"ref": r, "sha": s} for r, s in refs]})

    def export(self):
        updates = []
        for n, t in enumerate(self.tips, 1):
            t["file"], t["ref"] = "tip-%d.bundle" % n, "refs/hub-port/tip-%d" % n
            updates.append("update %s %s\n" % (t["ref"], t["sha"]))
        reflog_refs = [("refs/hub-port/reflog-%d" % k, s) for k, s in enumerate(self.reflog_tips, 1)]
        updates += ["update %s %s\n" % (r, s) for r, s in reflog_refs]
        if updates:
            self.scr("update-ref", "--stdin", stdin="".join(updates).encode())
        for t in self.tips:
            self._write_bundle(t["file"], [(t["ref"], t["sha"])], t["kind"], t["names"])
        if reflog_refs:
            self._write_bundle("reflog.bundle", reflog_refs, "reflog", ["HEAD reflog, reachable from no ref"])

        n = 0
        for wt in self.worktrees:
            if not wt.readable:
                self.notes.append("worktree %s not exported (%s)" % (
                    wt.path, "bare" if wt.bare else "missing" if wt.missing else "refused"))
                continue
            self.wt_exports.append(self._export_worktree(wt, "wt-%d" % n))
            n += 1

    def _file_row(self, root_real, root, rel):
        if self.excluded(rel):
            return rel, "-", "refused:private"
        if rel.endswith("/"):
            return rel, "-", "skipped:nested-repo"
        full = os.path.join(root, rel)
        if is_link(full):
            return rel, "-", "refused:link"
        # Resolve the folder, not the file: a junction above it must not lead to an open.
        parent = os.path.realpath(os.path.dirname(full))
        if not is_under(parent, root_real):
            return rel, "-", "refused:outside"
        real = os.path.join(parent, os.path.basename(full))
        try:
            st = os.stat(real)
        except OSError:
            return rel, "-", "skipped:unreadable"
        if not stat.S_ISREG(st.st_mode):
            return rel, "-", "skipped:not-a-file"
        try:
            return rel, str(st.st_size), sha256_file(real)
        except OSError:
            return rel, "-", "skipped:unreadable"

    def _walk(self, root, rel_dir):
        """Rel paths under rel_dir, never following links; links and private paths are yielded as-is."""
        stack = [rel_dir.rstrip("/")]
        while stack:
            d = stack.pop()
            try:
                it = os.scandir(os.path.join(root, d))
            except OSError:
                yield d + "/"
                continue
            with it:
                for e in it:
                    rel = d + "/" + e.name
                    junction = getattr(e, "is_junction", lambda: False)()
                    if e.is_symlink() or junction:
                        yield rel
                    elif e.is_dir(follow_symlinks=False):
                        if e.name.lower() == ".git" or self.excluded(rel):
                            yield rel + "/"
                        else:
                            stack.append(rel)
                    else:
                        yield rel

    def _count_files(self, root, rel):
        if not rel.endswith("/"):
            return 1
        return sum(1 for r in self._walk(root, rel) if not r.endswith("/"))

    def _export_worktree(self, wt, dname):
        g, d = self.src, os.path.join(self.export_dir, dname)
        os.makedirs(d)
        with open(os.path.join(d, "head.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write((wt.head or "unborn") + "\n")
        base = wt.head or EMPTY_TREE[self.fmt]
        g.run("diff", "--cached", *_DIFF_FLAGS, base, cwd=wt.path, env=wt.env,
              out=os.path.join(d, "index.diff"))
        g.run("diff", *_DIFF_FLAGS, cwd=wt.path, env=wt.env, out=os.path.join(d, "worktree.diff"))

        root_real = os.path.realpath(wt.path)
        untracked = [self._file_row(root_real, wt.path, rel) for rel in zsplit(
            g.run("ls-files", "--others", "--exclude-standard", "-z", cwd=wt.path, env=wt.env)[1])]
        ignored, disposable = [], 0
        for rel in zsplit(g.run("ls-files", "--others", "--ignored", "--exclude-standard", "--directory",
                                "-z", cwd=wt.path, env=wt.env)[1]):
            if self.excluded(rel):
                ignored.append((rel, "-", "refused:private"))
            elif is_disposable(rel):
                disposable += self._count_files(wt.path, rel)
            elif rel.endswith("/"):
                if is_link(os.path.join(wt.path, rel.rstrip("/"))):
                    ignored.append((rel, "-", "refused:link"))
                    continue
                for sub in self._walk(wt.path, rel):
                    if is_disposable(sub):
                        disposable += 1
                    elif sub.endswith("/") and not self.excluded(sub):
                        ignored.append((sub, "-", "skipped:nested-repo"))
                    else:
                        ignored.append(self._file_row(root_real, wt.path, sub))
            else:
                ignored.append(self._file_row(root_real, wt.path, rel))
        header = "# path\tsize\tsha256 (bytes are not copied; refused and skipped rows are never opened)\n"
        with open(os.path.join(d, "untracked.txt"), "w", encoding="utf-8", errors="surrogateescape",
                  newline="\n") as fh:
            fh.write(header + "".join("%s\t%s\t%s\n" % r for r in untracked))
        with open(os.path.join(d, "ignored-other.txt"), "w", encoding="utf-8", errors="surrogateescape",
                  newline="\n") as fh:
            fh.write(header + "".join("%s\t%s\t%s\n" % r for r in ignored))
            fh.write("# disposable ignored files (count only): %d\n" % disposable)

        copied = []
        for owner, rel, real in self.copies:
            if owner is wt:
                dest = os.path.join(d, "copy", *rel.split("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copyfile(real, dest)
                copied.append(rel)
        return {"dir": dname, "wt": wt, "path": wt.path, "main": wt.main, "head": wt.head,
                "branch": wt.branch, "dirty": wt.dirty, "untracked": len(untracked),
                "ignored_other": len(ignored), "disposable_ignored": disposable, "copied": copied}

    # ................................................................ proof

    def _hashes(self, git, cwd, env, paths):
        """path -> hash-object --path result, or None when absent or not a plain file."""
        result, todo = {}, []
        for p in paths:
            full = os.path.join(cwd, p)
            if "\n" in p or not os.path.isfile(full) or is_link(full):
                result[p] = None if not os.path.lexists(full) else "not-a-file"
            else:
                todo.append(p)
        if todo:
            out = git.text("hash-object", "--stdin-paths", cwd=cwd, env=env,
                           stdin=("\n".join(todo) + "\n").encode("utf-8", "surrogateescape")).split()
            result.update(zip(todo, out))
        return result

    def prove(self):
        tg, fails = self.tg, []
        proof = os.path.join(self.tmp, "proof")
        tg.run("init", "-q", "--object-format=" + self.fmt, proof)
        res = {"remotes": [], "bundles": [], "worktrees": []}
        for r in self.remotes:
            if r["status"] != "ok":
                fails.append("remote %s could not be read (%s)" % (r["name"], r["error"]))
                res["remotes"].append({"name": r["name"], "ok": False})
                continue
            url = r["url"]
            local = os.path.join(self.home, url)
            if url and not os.path.isabs(url) and "://" not in url and os.path.isdir(local):
                url = os.path.abspath(local)
            rc, _o, err = tg.run("fetch", "-q", "--no-tags", url, "+refs/heads/*:refs/remotes/%s/*" % r["name"],
                                 cwd=proof, check=False, timeout=NET_TIMEOUT)
            res["remotes"].append({"name": r["name"], "ok": rc == 0})
            if rc != 0:
                fails.append("fetching remote %s into the temp clone failed: %s" % (
                    r["name"], redact(decode(err).strip()[:200])))
        for b in self.bundles:
            path = os.path.join(self.export_dir, b["file"])
            entry = {"file": b["file"], "ok": False}
            rc, _o, err = tg.run("bundle", "verify", path, cwd=proof, check=False)
            if rc != 0:
                why = " ".join(decode(err).split())[:300]
                fails.append("%s does not apply to the remote: %s" % (b["file"], why))
                res["bundles"].append(entry)
                continue
            rc, _o, err = tg.run("fetch", "-q", "--no-tags", path, "+refs/hub-port/*:refs/hub-port/*",
                                 cwd=proof, check=False)
            got = {}
            for r in b["refs"]:
                got[r["ref"]] = tg.text("rev-parse", "-q", "--verify", r["ref"] + "^{commit}", cwd=proof,
                                        check=False).strip()
            entry["ok"] = rc == 0 and all(got[r["ref"]] == r["sha"] for r in b["refs"])
            if not entry["ok"]:
                fails.append("%s did not fetch back to its tip" % b["file"])
            res["bundles"].append(entry)
        for n, w in enumerate(self.wt_exports):
            ok, why = self._replay(proof, w, n)
            res["worktrees"].append({"dir": w["dir"], "ok": ok, "why": why})
            if not ok:
                fails.append("%s did not replay: %s" % (w["dir"], why))
        self.proof = res
        return fails

    def _replay(self, proof, w, n):
        tg, g, wt = self.tg, self.src, w["wt"]
        d = os.path.join(self.export_dir, w["dir"])
        rp = os.path.join(self.tmp, "replay-%d" % n)
        if w["head"] is None:
            tg.run("init", "-q", "--object-format=" + self.fmt, rp)
        else:
            rc, _o, err = tg.run("worktree", "add", "-q", "--detach", rp, w["head"], cwd=proof, check=False)
            if rc != 0:
                return False, "checkout --detach %s failed: %s" % (w["head"], decode(err).strip()[:200])
        for name, flags in (("index.diff", ("--index",)), ("worktree.diff", ())):
            p = os.path.join(d, name)
            if os.path.getsize(p) == 0:
                continue
            rc, _o, err = tg.run("apply", *flags, "--whitespace=nowarn", p, cwd=rp, check=False)
            if rc != 0:
                return False, "apply %s failed: %s" % (name, decode(err).strip()[:200])
        src_stage = g.run("ls-files", "--stage", "-z", cwd=wt.path, env=wt.env)[1]
        rp_stage = tg.run("ls-files", "--stage", "-z", cwd=rp)[1]
        if src_stage != rp_stage:
            return False, "the replayed index differs from the source index"
        tracked = []
        for entry in zsplit(src_stage):
            meta, _, path = entry.partition("\t")
            mode, _sha, stage = meta.split(" ")
            if stage == "0" and mode not in ("120000", "160000"):
                tracked.append(path)
        a = self._hashes(g, wt.path, wt.env, tracked)
        b = self._hashes(tg, rp, None, tracked)
        diff = [p for p in tracked if a.get(p) != b.get(p)]
        if diff:
            return False, "%d tracked files differ, first: %s" % (len(diff), diff[0])
        gone = set(tracked)
        if w["head"]:
            gone |= set(zsplit(g.run("ls-tree", "-r", "-z", "--name-only", w["head"], cwd=wt.path)[1]))
        back = [p for p in sorted(gone) if not os.path.lexists(os.path.join(wt.path, p))
                and os.path.lexists(os.path.join(rp, p))]
        if back:
            return False, "%d files the source deleted came back, first: %s" % (len(back), back[0])
        return True, None

    # ............................................................ manifest

    def write_manifest(self, verified):
        for root, _dirs, names in os.walk(self.export_dir):
            for nm in names:
                full = os.path.join(root, nm)
                rel = os.path.relpath(full, self.export_dir).replace("\\", "/")
                if rel != "manifest.json":
                    self.files[rel] = sha256_file(full)
        remotes = [{"name": r["name"], "url": redact(r["url"]), "status": r["status"], "error": r["error"],
                    "default": r["default"], "heads": r["heads"]} for r in self.remotes]
        wts = []
        for w in self.wt_exports:
            rec = {k: v for k, v in w.items() if k != "wt"}
            wts.append(rec)
        manifest = {
            "stamp": STAMP,
            "run": self.run_id,
            "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "mode": "inventory" if self.inventory_only else "export",
            "checkout": self.checkout,
            "name": self.name,
            "object_format": self.fmt,
            "remotes": remotes,
            "counts": self.counts,
            "inventory": self.inv,
            "bundles": [dict(b, sha256=self.files.get(b["file"])) for b in self.bundles],
            "worktree_exports": wts,
            "proof": self.proof,
            "verified": verified,
            "holds": self.holds,
            "notes": self.notes,
            "files": self.files,
        }
        path = os.path.join(self.export_dir, "manifest.json")
        with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as fh:
            json.dump(manifest, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        return path

    # ................................................................. run

    def run(self):
        self.prepare()
        try:
            self.make_dirs()
            self.check_tracked()
            self.check_filters()
            before = self.snapshot("before")
            self.init_scratch()
            self.inventory()
            if not self.inventory_only:
                self.check_history()
            os.makedirs(self.export_dir, exist_ok=True)
            fails = []
            if not self.inventory_only:
                self.export()
                fails = self.prove()
            after = self.snapshot("after")
            changed = sorted(k for k in before if before[k] != after.get(k))
            if changed:
                fails.append("the source changed during the run (%s)" % ", ".join(changed))
            self.fails = fails
            self.holds += fails
            if self.inventory_only:
                verified = "-"
                self.holds.append("export not run: the proof (spec 9.3) is missing")
            else:
                verified = "yes" if not fails else "no"
            manifest = self.write_manifest(verified)
            self.wrote = manifest if self.inventory_only else self.export_dir
            return verified
        finally:
            for p in (self.scratch, self.tmp):
                if p:
                    rmtree(p)
            self._tidy_empty()

    def _tidy_empty(self):
        """Remove folders this run created but left empty (a held or failed run)."""
        for p in (self.export_dir, os.path.dirname(self.export_dir or "") or None):
            if p and os.path.isdir(p) and not os.listdir(p):
                os.rmdir(p)
        if self.created_run_dir and os.path.isdir(self.run_dir) and not os.listdir(self.run_dir):
            os.rmdir(self.run_dir)


# ---------------------------------------------------------------- report

def first_line(verdict, name, did, check, wrote, counts=None, exported="-", verified="-"):
    keys = ("branches", "detached", "reflog_only", "worktrees", "stashes", "absorbed", "remote_missing")
    c = counts or {}
    tail = " ".join("%s=%s" % (k, c.get(k, "-")) for k in keys)
    return ("hub-port: %s kind=repo name=%s row=X15 how=- src=- import=none did=%s check=%s wrote=%s "
            "pr=none %s exported=%s verified=%s" % (verdict, name, did, check, wrote or "none", tail,
                                                     exported, verified))


def report(ex, verified):
    c = ex.counts
    exported = 0 if ex.inventory_only else len(ex.bundles)
    if ex.inventory_only:
        verdict, did, check = "HOLD", "inventoried", "none"
    else:
        verdict = "MOVE" if verified == "yes" else "HOLD"
        did, check = "exported", "pass" if verified == "yes" else "fail"
    lines = [first_line(verdict, ex.name, did, check, ex.wrote, c, exported, verified)]
    remote = ex.inv["remote"]
    lines.append("What: the checkout %s, remote %s, %d linked worktree(s)." % (
        ex.checkout, "none (everything local is unpushed)" if remote == "none" else remote, c["worktrees"]))
    dirty = [w["path"] for w in ex.inv["worktrees"] if w.get("dirty")]
    ev = ("Evidence: %d branch(es) hold commits no remote head has (%d absorbed, exported anyway); "
          "detached=%d; %d reflog-only commit(s); %d stash(es); %d dirty worktree(s)."
          % (c["branches"], c["absorbed"], c["detached"], c["reflog_only"], c["stashes"], len(dirty)))
    if ex.inv["upper_bound"]:
        ev += " remote_missing=%d or a skipped or unreadable remote: the counts are an upper bound." % c["remote_missing"]
    lines.append(ev)
    if ex.inventory_only:
        lines.append("Done: manifest.json only; nothing in the checkout changed.")
        lines.append('Next: to export and prove it, say "Hub port repo %s and export it".' % ex.name)
    else:
        lines.append("Done: %d bundle(s) and %d worktree folder(s) with manifest.json; %s"
                     % (exported, len(ex.wt_exports),
                        "every bundle fetched back to its tip and every worktree replayed in a temp clone; "
                        "the source is unchanged." if verified == "yes" else "the proof failed; the bundles stay."))
        if verified == "yes":
            lines.append("Next: keep %s until the re-clone is done. Untracked and ignored files are listed by "
                         "path, size and hash only; name any you need with --copy on a new run." % ex.export_dir)
    for h in ex.holds:
        if not (ex.inventory_only and h.startswith("export not run")):
            lines.append("Held: " + h)
    for n in ex.notes:
        lines.append("Note: " + n)
    return "\n".join(lines)


def default_run_dir(run_id):
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        raise Refused("LOCALAPPDATA is not set; pass --out <run folder>")
    return os.path.join(base, "nc3-tstack", "runs", run_id)


def cmd_export(a):
    name = os.path.basename(os.path.normpath(os.path.abspath(a.checkout))) or "-"
    git = shutil.which("git")
    try:
        if not git:
            raise Refused("git is not on PATH")
        run_id = a.run or datetime.datetime.now().strftime("%Y%m%d-%H%M%S-") + re.sub(r"[^\w.-]", "_", name)
        if run_id in (".", "..") or not re.fullmatch(r"[\w.-]+", run_id):
            raise Refused("--run takes letters, digits, '.', '_' and '-' only")
        run_dir = a.out or default_run_dir(run_id)
        ex = Export(git, a.checkout, run_dir, run_id, a.inventory_only, a.copy or [], a.refuse or [], a.allow_remote)
        name = ex.name
        verified = ex.run()
    except Refused as e:
        print(first_line("HOLD", name, "held", "none", None))
        print("Refused: %s" % e)
        return 2
    except Held as e:
        print(first_line("HOLD", ex.name, "held", "held", None))
        print("Held: %s" % e)
        return 3
    except GitError as e:
        print(first_line("HOLD", ex.name, "held", "none", None))
        print("Error: %s" % e)
        return 1
    print(report(ex, verified))
    return 0 if not ex.fails else 1


def inspect_component(root, kind, check):
    if is_link(root):
        raise Refused("Linked root")
    root = authorized(root)
    if not os.path.isdir(root):
        raise Refused("Need a staged component directory")
    cursor = root
    while cursor != os.path.dirname(cursor):
        if os.path.lexists(os.path.join(cursor, ".git")):
            raise Refused("Stage components outside checkouts")
        cursor = os.path.dirname(cursor)
    files, collisions, holds, hits = {}, set(), [], {}
    description_bytes = scripts = tests = 0
    provenance = None
    def visit(folder):
        nonlocal scripts, tests, description_bytes, provenance
        for item in sorted(os.scandir(folder), key=lambda e: e.name):
            name = os.path.relpath(item.path, root).replace("\\", "/")
            if (item.name.lower() == ".git" or is_link(item.path) or is_private(name)
                    or item.name.lower().endswith(".skill") or name.casefold() in collisions
                    or any(ord(c) < 32 for c in name)):
                raise Refused("Private, linked, bundled or ambiguous member")
            collisions.add(name.casefold())
            authorized(item.path)
            if item.is_dir(follow_symlinks=False):
                visit(item.path)
                continue
            if not item.is_file(follow_symlinks=False) or item.stat().st_size > 1048576:
                raise Refused("Non-regular or oversized input")
            with open(item.path, "rb") as fp:
                raw = fp.read(1048577)
            if len(raw) > 1048576:
                raise Refused("Input grew during inspection")
            data = raw if b"\0" in raw else raw.replace(b"\r\n", b"\n")
            files[name] = {"bytes": len(raw), "sha256": hashlib.sha256(data).hexdigest()}
            if name == "hub_port.json":
                provenance = json.loads(data)
                continue
            if name == "SKILL.md":
                desc = re.search(rb"(?m)^description: *'(.+)' *$", data)
                description_bytes = len(desc[1].replace(b"''", b"'")) if desc else 0
            scripts += name.endswith((".ps1", ".py", ".sh"))
            tests += item.name.startswith("test_") or "/tests/" in "/" + name
            for token in ("mailroom", "spokes", "governance", "hub-instructions"):
                if token.encode() in data.lower():
                    hits[token] = hits.get(token, 0) + 1
            if re.search(rb"(?<!\w)[A-Za-z]:[\\/]|/Users/|/home/", data):
                hits["absolute_path"] = hits.get("absolute_path", 0) + 1
    visit(root)
    if not files:
        raise Refused("Empty input")
    if kind == "skill" and not 0 < description_bytes <= 200:
        holds.append("skill description")
    if kind == "project" and "project.md" not in files:
        holds.append("missing project brief")
    if kind == "script" and not scripts:
        holds.append("missing script")
    if check and (hits or scripts and not tests):
        holds.append("unresolved dependencies or untested scripts")
    if check:
        expected = {key: entry["sha256"] for key, entry in files.items() if key != "hub_port.json"}
        if (not isinstance(provenance, dict) or not isinstance(provenance.get("import_id"), str)
                or not provenance["import_id"].strip() or not provenance.get("row")
                or not expected or provenance.get("sources") != expected):
            holds.append("missing or mismatched hub_port.json provenance")
    rows = "\n".join(k + "\t" + files[k]["sha256"] for k in sorted(files) if k != "hub_port.json")
    return dict(kind=kind, files=files, src=hashlib.sha256(rows.encode()).hexdigest()[:12],
                hits=hits, description_bytes=description_bytes, scripts=scripts, tests=tests,
                max_path=max(map(len, files)), holds=holds, admission=False,
                static="FAIL" if holds else "PASS", run="held" if check else "not requested")


def port_status(folder):
    root = authorized(folder)
    with open(authorized(os.path.join(root, "manifest.json")), encoding="utf-8") as fp:
        manifest = json.load(fp)
    if not manifest["files"] or manifest["verified"] != "yes" or manifest["holds"]:
        raise Refused("Incomplete proof or unresolved holds")
    entries = set()
    def visit(folder):
        for item in os.scandir(folder):
            if is_link(item.path):
                raise Refused("Linked export member")
            if item.is_dir(follow_symlinks=False):
                visit(item.path)
            elif item.is_file(follow_symlinks=False):
                entries.add(os.path.relpath(item.path, root).replace(os.sep, "/"))
            else:
                raise Refused("Invalid export entry")
    visit(root)
    if entries != set(manifest["files"]) | {"manifest.json"} or "manifest.json" in manifest["files"]:
        raise Refused("Unexpected export inventory")
    for name, digest in manifest["files"].items():
        path = authorized(os.path.join(root, name))
        if not is_under(path, root) or sha256_file(path) != digest:
            raise Refused("Export drift")
    return dict(verified="yes", run=manifest["run"], holds=[], files=len(manifest["files"]))


def main(argv=None):
    if sys.version_info < (3, 12):
        print("This exporter requires Python 3.12 or later.", file=sys.stderr)
        return 2
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:  # pragma: no cover
        pass
    p = argparse.ArgumentParser(prog="hub_port.py", description="hub-port's script (" + STAMP + ").")
    p.add_argument("--version", action="version", version=STAMP)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="inventory, export and prove a checkout's local-only work (spec 9)",
                       epilog="Exit: 0 done, 1 not verified or git error, 2 refused input, 3 held.")
    e.add_argument("checkout", help="the checkout's root folder; it is only read")
    e.add_argument("--run", help="run id (default: a timestamp and the folder name)")
    e.add_argument("--out", help=r"run folder (default: %%LOCALAPPDATA%%\nc3-tstack\runs\<run id>)")
    e.add_argument("--inventory-only", action="store_true", help="write manifest.json only (spec 9.1)")
    e.add_argument("--allow-remote", action="append", default=[], metavar="NAME",
                   help="permit reads from this configured remote only (repeatable, default offline)")
    e.add_argument("--copy", action="append", metavar="PATH",
                   help="copy this untracked or ignored file's bytes too (repeatable)")
    e.add_argument("--refuse", action="append", metavar="PATH",
                   help="also refuse this folder and everything under it (repeatable)")
    for action in ("scan", "check"):
        step = sub.add_parser(action)
        step.add_argument("root")
        step.add_argument("--kind", choices=["skill", "project", "script"], required=True)
    sub.add_parser("status").add_argument("root")
    a = p.parse_args(argv)
    if a.cmd != "export":
        try:
            result = port_status(a.root) if a.cmd == "status" else inspect_component(a.root, a.kind, a.cmd == "check")
            print(json.dumps(result, sort_keys=True))
            if a.cmd == "check":
                return 1 if result["holds"] else 3
            return 3 if result["holds"] else 0
        except (KeyError, OSError, ValueError, Refused) as exc:
            print(json.dumps({"status": "HOLD", "reason": str(exc)}))
            return 2
    if a.cmd == "export":
        return cmd_export(a)
    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
