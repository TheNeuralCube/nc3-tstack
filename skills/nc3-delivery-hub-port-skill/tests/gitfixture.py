"""Synthetic git fixtures for hub_port.py's tests.

Every fixture lives in a fresh folder under %TEMP% and is deleted afterwards. Remotes
are local bare repos, so nothing touches the network. The machine's core.autocrlf
is left in place; fixtures that need a value set it in their own repo config.
"""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "hub_port.py")
GIT = shutil.which("git")

_STRIP = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
          "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_PREFIX"}


def _onexc(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)


def rmtree(path):
    if os.path.lexists(path):
        shutil.rmtree(path, onexc=_onexc)


def is_link(path):
    return os.path.islink(path) or os.path.isjunction(path)


def tree_digest(*roots):
    """Every file under the roots (a checkout's .git included) by path, size and SHA-256.

    Links and junctions are recorded, never followed.
    """
    rows = []
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            keep = []
            for d in dirnames:
                full = os.path.join(dirpath, d)
                if is_link(full):
                    rows.append((os.path.relpath(full, root), "link", os.readlink(full)))
                else:
                    keep.append(d)
            dirnames[:] = keep
            for f in filenames:
                full = os.path.join(dirpath, f)
                with open(full, "rb") as fh:
                    data = fh.read()
                rows.append((root + "|" + os.path.relpath(full, root), len(data),
                             hashlib.sha256(data).hexdigest()))
    return sorted(rows, key=str)


class Sandbox:
    """A temp folder with a git runner that uses a fixed identity and no hooks."""

    def __init__(self, tag="hp-test-"):
        self.root = tempfile.mkdtemp(prefix=tag)
        self.nohooks = os.path.join(self.root, "nohooks")
        os.makedirs(self.nohooks)
        self.env = {k: v for k, v in os.environ.items() if k.upper() not in _STRIP}

    def cleanup(self):
        rmtree(self.root)

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def git(self, *args, cwd=None, check=True, env=None, stdin=None):
        cmd = [GIT, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
               "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false",
               "-c", "core.hooksPath=" + self.nohooks.replace("\\", "/"),
               "-c", "init.defaultBranch=main", "-c", "advice.detachedHead=false", *args]
        e = {**self.env, **(env or {})}
        p = subprocess.run(cmd, cwd=cwd, env=e, input=stdin, capture_output=True,
                           stdin=None if stdin is not None else subprocess.DEVNULL)
        if check and p.returncode != 0:
            raise AssertionError("git %s failed (%s): %s" % (" ".join(args), p.returncode,
                                                            p.stderr.decode("utf-8", "replace")))
        return p

    def out(self, *args, **kw):
        return self.git(*args, **kw).stdout.decode("utf-8", "replace").strip()

    def write(self, repo, rel, text, crlf=False):
        full = os.path.join(repo, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        data = text.replace("\n", "\r\n") if crlf else text
        with open(full, "wb") as fh:
            fh.write(data.encode("utf-8"))
        return full

    def commit(self, repo, msg, files=None, crlf=False):
        for rel, text in (files or {}).items():
            self.write(repo, rel, text, crlf=crlf)
            self.git("add", "--", rel, cwd=repo)
        self.git("commit", "-q", "--allow-empty", "-m", msg, cwd=repo)
        return self.out("rev-parse", "HEAD", cwd=repo)

    def junction(self, link, target):
        os.makedirs(target, exist_ok=True)
        subprocess.run(["cmd", "/c", "mklink", "/J", link, target], check=True, capture_output=True)

    def bare(self, name="remote.git"):
        path = self.path(name)
        self.git("init", "-q", "--bare", path)
        return path

    def clone(self, remote, name):
        path = self.path(name)
        self.git("clone", "-q", remote, path)
        return path


def run_script(*args, wrapper=None):
    cmd = [sys.executable, "-I"]
    if wrapper:
        cmd += ["-c", wrapper]
    cmd += [SCRIPT, *args]
    p = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL,
                       env=dict(os.environ, NC3_PORT_ROOT=tempfile.gettempdir()))
    return (p.returncode, p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
            p.stderr.decode("utf-8", "replace"))


def parse_first_line(line):
    """'hub-port: VERDICT k=v k=v ...' -> dict with 'verdict' and every field."""
    head, _, rest = line.partition(" ")
    assert head == "hub-port:", line
    verdict, _, rest = rest.partition(" ")
    fields = {"verdict": verdict}
    for tok in rest.split(" "):
        k, _, v = tok.partition("=")
        fields[k] = v
    return fields


def load_manifest(export_dir):
    with open(os.path.join(export_dir, "manifest.json"), encoding="utf-8") as fh:
        return json.load(fh)


def bump_mtime(*paths):
    later = time.time() + 120
    for p in paths:
        os.utime(p, (later, later))
