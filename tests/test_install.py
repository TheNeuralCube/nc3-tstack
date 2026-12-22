"""Exercise the two-skill install and retirement only inside disposable profiles."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import install as inst


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        silent = contextlib.redirect_stdout(io.StringIO())
        silent.__enter__()
        self.addCleanup(silent.__exit__, None, None, None)
        self.pin = inst.manifest(*inst.payload())["pin"]
        self.targets = [folder for _, folder in inst.targets(self.home)]
        self.index = self.home / inst.INDEX

    def test_profile_and_idempotent_install(self):
        legacy = self.home / ".codex/skills/council/SKILL.md"
        legacy.parent.mkdir(parents=True)
        legacy.write_bytes(b"do not replace")
        inst.install(self.home, self.pin)
        self.assertEqual(inst.check(self.home)["pin"], self.pin)
        t = self.index.stat().st_mtime_ns
        inst.install(self.home, self.pin)
        self.assertEqual(t, self.index.stat().st_mtime_ns)
        self.assertEqual(legacy.read_bytes(), b"do not replace")
        for path in self.targets:
            self.assertTrue((path / "SKILL.md").is_file())
            self.assertFalse(list(path.rglob("test_*.py")))

    def test_repeat_retirement_preserves_both_copies(self):
        inst.install(self.home, self.pin)
        inst.retire(self.home)
        old = inst.retirement_folder(self.home, self.pin) / "installed.json"
        before = old.read_bytes()
        inst.install(self.home, self.pin)
        with self.assertRaisesRegex(ValueError, "Retirement already exists"):
            inst.retire(self.home)
        self.assertEqual(old.read_bytes(), before)
        self.assertEqual(inst.check(self.home)["pin"], self.pin)

    def test_unknown_path_is_never_replaced(self):
        other = self.targets[-1]
        other.mkdir(parents=True)
        (other / "SKILL.md").write_bytes(b"external")
        with self.assertRaisesRegex(ValueError, "Already exists"):
            inst.install(self.home, self.pin)
        self.assertEqual((other / "SKILL.md").read_bytes(), b"external")
        self.assertFalse(any(p.exists() for p in self.targets[:-1]))
        self.assertFalse(self.index.exists())

    def test_drift_blocks_install_and_retirement(self):
        inst.install(self.home, self.pin)
        extra = self.targets[0] / "keep.md"
        extra.write_bytes(b"operator data")
        for action in (inst.check, inst.retire, lambda h: inst.install(h, self.pin)):
            with self.assertRaisesRegex(ValueError, "Drift"):
                action(self.home)
        self.assertEqual(extra.read_bytes(), b"operator data")
        self.assertTrue(all(p.is_dir() for p in self.targets))

    def test_reject_incorrect_digest(self):
        with self.assertRaisesRegex(ValueError, "changed"):
            inst.install(self.home, "1" * 64)
        self.assertFalse(self.index.exists())
        self.assertFalse(any(p.exists() for p in self.targets))

    def test_new_copy_failure_rolls_back(self):
        rename = Path.rename
        def fail_third(src, dest):
            if dest == self.targets[2]:
                raise OSError("test rename failure")
            return rename(src, dest)
        with patch.object(Path, "rename", fail_third), self.assertRaisesRegex(OSError, "test rename"):
            inst.install(self.home, self.pin)
        self.assertFalse(any(p.exists() for p in self.targets))
        self.assertFalse(self.index.exists())

    def test_retire_preserves_all_bytes(self):
        inst.install(self.home, self.pin)
        copy = inst.retire(self.home)
        if sys.platform != "win32" or len(str(self.home).encode("utf-16-le")) // 2 <= 70:
            self.assertEqual(copy, self.index.parent / "retired" / self.pin)
        self.assertFalse(self.index.exists())
        self.assertFalse(any(p.exists() for p in self.targets))
        self.assertEqual(json.loads((copy / "installed.json").read_bytes())["pin"], self.pin)
        for name, folder in inst.targets(copy):
            self.assertEqual(inst.members(folder), inst.payload()[1][name])

    @unittest.skipUnless(sys.platform == "win32", "Windows path limits")
    def test_long_home_cli_retirement(self):
        home = self.home / ("p" * max(1, 89 - len(str(self.home))))
        cli = [sys.executable, "-B", str(inst.ROOT / "scripts/install.py"), "--home", str(home)]
        subprocess.run([*cli, "--pin", self.pin], check=True, capture_output=True)
        result = subprocess.run([*cli, "--uninstall"], check=True, capture_output=True, text=True)
        retired = Path(result.stdout.splitlines()[-1].removeprefix("RETIRED "))
        self.assertEqual(retired, (home / inst.INDEX).parent / "retired" / self.pin[:24])
        self.assertEqual(json.loads((retired / "installed.json").read_bytes())["pin"], self.pin)
        for name, folder in inst.targets(retired):
            self.assertEqual(inst.members(folder), inst.payload()[1][name])
        self.assertFalse((home / inst.INDEX).exists())
        wrong = self.pin[:-1] + ("0" if self.pin[-1] != "0" else "1")
        rejected = subprocess.run([*cli, "--restore", wrong], capture_output=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertTrue(retired.is_dir())
        subprocess.run([*cli, "--restore", self.pin], check=True, capture_output=True)
        self.assertEqual(inst.check(home)["pin"], self.pin)
        self.assertFalse(retired.exists())

    @unittest.skipUnless(sys.platform == "win32", "Windows path limits")
    def test_unsupported_retirement_stops_before_move(self):
        home = self.home / ("p" * max(1, 139 - len(str(self.home))))
        inst.install(home, self.pin)
        with patch.object(Path, "rename") as move:
            with self.assertRaisesRegex(ValueError, "paths too long"):
                inst.retire(home)
            move.assert_not_called()
        self.assertEqual(inst.check(home)["pin"], self.pin)

    def test_failed_retirement_verification_rolls_back(self):
        inst.install(self.home, self.pin)
        original = inst.members

        def unreadable(folder):
            if folder.is_relative_to(self.index.parent / "retired"):
                raise OSError("unreadable copy")
            return original(folder)

        with patch.object(inst, "members", unreadable), self.assertRaisesRegex(OSError, "unreadable"):
            inst.retire(self.home)
        self.assertEqual(inst.check(self.home)["pin"], self.pin)
        inst.retire(self.home)

    def test_archive_rejects_unlisted_material(self):
        real = inst.members
        def extra(path, source=False):
            return {**real(path, source), "notes.md": b"fictional notes"}
        with patch.object(inst, "members", extra), self.assertRaisesRegex(ValueError, "inventory"):
            inst.archive(self.home / "unexpected.zip")
        self.assertFalse((self.home / "unexpected.zip").exists())

    def test_archive_is_reproducible(self):
        a, b = self.home / "a.zip", self.home / "b.zip"
        inst.archive(a)
        inst.archive(b)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        with ZipFile(a) as z:
            self.assertEqual(json.loads(z.read("manifest.json"))["pin"], self.pin)
            self.assertEqual(set(n.split("/")[1] for n in z.namelist() if n.startswith("skills/")), set(inst.PAIR))
            self.assertFalse(any("test_" in k or ".." in k for k in z.namelist()))


if __name__ == "__main__":
    unittest.main()
