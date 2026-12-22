"""All profiles, legacy folders and operator records here are synthetic."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import check_repo
import load_probe
import run_triggers
sys.path.insert(0, str(check_repo.ROOT / "scripts"))
import install
import legacy


class Profiles(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name).resolve()
        self.addCleanup(install.select, "councils")
        install.select("suite")
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.operator = self.home / ".nc3-tstack/operator.json"

    def seed(self, harness, name, body=b"fixture"):
        folder = self.home / harness / "skills" / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_bytes(body)
        return folder

    def cli(self, *args, success=True):
        proc = subprocess.run([sys.executable, "-B", str(install.ROOT / "scripts/install.py"),
                               "--profile", "suite", "--home", str(self.home), *args],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode == 0, success, proc.stderr)
        return proc.stdout

    def test_replacement_coverage(self):
        catalog = dict(legacy.CATALOG)
        self.assertEqual(check_repo.coverage(catalog), [])
        del catalog[install.COUNCILS[0]]
        self.assertTrue(check_repo.coverage(catalog))
        self.assertTrue(check_repo.coverage({}))

    def test_host_probe_controls(self):
        self.assertEqual({r["status"] for r in load_probe.assess([])}, {"NOT_RUN"})
        rows = []
        for name, cfg in legacy.CATALOG.items():
            for case, source in (("listed", "leaf"), ("absent", None), ("shadow", "home")):
                rows.append(dict(name=name, host="Codex", path="CLI", case=case, source=source,
                                 status="completed", binary="fixture", version="1", isolated=True,
                                 directories=["temp"], outward_calls=[],
                                 stamps=[f"nc3-tstack {cfg['job']} {load_probe.META['version']}"] if source else []))
        self.assertEqual(sum(r["status"] == "PASS" for r in load_probe.assess(rows)), 1)
        rows[0]["stamps"] *= 2
        self.assertIn("FAIL", {r["status"] for r in load_probe.assess(rows)})
        with self.assertRaises(ValueError):
            load_probe.assess([dict(rows[0], isolated=False)])

    def test_event_controls(self):
        log = self.home / "events.jsonl"
        log.touch()
        with self.assertRaises(ValueError):
            run_triggers.inspect(log)
        log.write_text(json.dumps(dict(permission_denials=[dict(tool_name="Write")],
            message=dict(content=[dict(type="tool_use",name="Skill",input={"skill":"fixture"})]))))
        self.assertEqual(run_triggers.inspect(log), ({"fixture"}, ["Write"]))
        log.write_text(json.dumps(dict(item=dict(type="function_call",name="Read",
            arguments=json.dumps({"file_path":"/fixture/example/SKILL.md"})))))
        self.assertEqual(run_triggers.inspect(log), ({"example"}, []))

    def test_selection(self):
        install.select("suite", "nc3-delivery-full-send-skill")
        self.assertEqual(len(install.PAIR), 6)
        self.assertIn("nc3-delivery-leaving-pr-comments-skill", install.PAIR)
        with self.assertRaises(ValueError):
            install.select("suite", "nc3-delivery-council-pack-skill")
        with self.assertRaises(ValueError):
            install.dependencies({"a": dict(status="rebuilt", requires=["a"])}, ["a"])

    def test_login_and_terms(self):
        pin = install.manifest(*install.payload())["pin"]
        with self.assertRaises(ValueError):
            install.install(self.home, pin)
        self.assertFalse(self.operator.exists())
        self.operator.parent.mkdir()
        terms = self.operator.parent / "private-terms.txt"
        terms.write_bytes(b"# preserved\r\nfictional\r\n")
        identity = self.home / "verified.json"
        identity.write_text('{"login":"example"}')
        self.cli("--operator", "other", "--identity", str(identity), success=False)
        self.cli("--operator", "example", "--identity", str(identity))
        saved = self.operator.read_bytes()
        install.configure_operator(self.home, "next", dict(login="next"))
        self.assertEqual(self.operator.with_name("operator.json.bak").read_bytes(), saved)
        self.assertEqual(terms.read_bytes(), b"# preserved\r\nfictional\r\n")
        self.cli("--pin", pin)
        self.cli("--check")
        self.operator.unlink()
        self.cli("--check", success=False)
        self.cli("--uninstall")
        self.assertEqual(terms.read_bytes(), b"# preserved\r\nfictional\r\n")

    def test_cutover_and_undo(self):
        expected = {}
        for harness in legacy.HOMES:
            for name in list(legacy.OLD)[:9]:
                folder = self.seed(harness, name, (harness + name).encode())
                (folder / "empty").mkdir()
                expected[folder] = legacy.inventory(folder)
        extra = self.seed(".agents", "unrelated")
        before = json.loads(self.cli("--inventory"))
        self.assertEqual(len(before["copies"]), 27)
        digest = before["digest"]
        install.configure_operator(self.home, "example", dict(login="example"))
        pin = install.manifest(*install.payload())["pin"]
        self.cli("--pin", pin, success=False)
        self.cli("--retire-legacy", digest)
        self.assertFalse(any(f.exists() for f in expected))
        self.cli("--pin", pin)
        self.cli("--restore-legacy", digest, success=False)
        stray = self.seed(".codex", "council")
        self.cli("--check", success=False)
        (stray / "SKILL.md").unlink()
        stray.rmdir()
        self.cli("--uninstall")
        self.cli("--restore-legacy", digest)
        self.assertEqual(expected, {f: legacy.inventory(f) for f in expected})
        self.assertTrue((extra / "SKILL.md").is_file())

    def test_missing_callee_blocks_partial_change(self):
        self.seed(".codex", "file-pr", b"calls leaving-pr-comments")
        self.seed(".codex", "leaving-pr-comments")
        install.select("suite", "nc3-delivery-leaving-pr-comments-skill")
        record = legacy.plan(self.home, install.PAIR)
        self.assertTrue(record["blockers"])
        with self.assertRaises(ValueError):
            legacy.retire(self.home, install.PAIR, record["digest"])

    def test_changed_source_or_backup_blocks_moves(self):
        src = self.seed(".codex", "council")
        digest = legacy.plan(self.home, install.PAIR)["digest"]
        (src / "extra").write_bytes(b"change")
        with self.assertRaises(ValueError):
            legacy.retire(self.home, install.PAIR, digest)
        digest = legacy.plan(self.home, install.PAIR)["digest"]
        legacy.retire(self.home, install.PAIR, digest)
        (legacy.destination(self.home, digest) / "0/extra").write_bytes(b"drift")
        with self.assertRaises(ValueError):
            legacy.restore(self.home, install.PAIR, digest)
        self.assertFalse(src.exists())

    def test_restore_requires_inactive_profile_and_recreates_parent(self):
        src = self.seed(".codex", "council")
        digest = legacy.plan(self.home, install.PAIR)["digest"]
        legacy.retire(self.home, install.PAIR, digest)
        src.parent.rmdir()
        index = self.home / install.INDEX
        index.write_text("{}")
        with self.assertRaisesRegex(ValueError, "replacement still active"):
            legacy.restore(self.home, install.PAIR, digest)
        index.unlink()
        legacy.restore(self.home, install.PAIR, digest)
        self.assertEqual((src / "SKILL.md").read_bytes(), b"fixture")

    def test_move_failure_is_retryable(self):
        src = [self.seed(h, "council") for h in legacy.HOMES]
        digest = legacy.plan(self.home, install.PAIR)["digest"]
        rename = Path.rename

        def fail_second(path, dest):
            if dest.name == "1":
                raise OSError("fixture failure")
            return rename(path, dest)

        with patch.object(Path, "rename", fail_second), self.assertRaises(OSError):
            legacy.retire(self.home, install.PAIR, digest)
        self.assertTrue(all((s / "SKILL.md").exists() for s in src))
        legacy.retire(self.home, install.PAIR, digest)
        legacy.restore(self.home, install.PAIR, digest)


if __name__ == "__main__":
    unittest.main()
