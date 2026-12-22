"""Behavioral tests. All repositories, votes and receipts are synthetic."""
import json
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import panel
import seat_check as seats
import snapshot as snap


def capabilities(omit=()):
    rows = tomllib.loads((seats.REF / "roster.toml").read_text())["seat"]
    fixture = dict(astra="gpt-6.3-astra", fable="claude-fable-5-2", neon="gemini-4-neon",
                   opus="claude-opus-5-5", sol="gpt-6.2-sol", grok="grok-4.7")
    providers = {}
    for s in rows:
        s["model"] = fixture[s["family"]]
        if s["model"] not in omit:
            providers.setdefault(s["provider"], []).append(dict(
                id=s["model"], options=[dict(id=s["option"], values=[s["effort"]])]))
    return {"providers": [dict(providerInstanceId=k, models=v) for k, v in providers.items()]}


def vote(folder, plan, h, *, miss=(), finding=None, resolve=None):
    for label, s in plan["seats"].items():
        if label in miss:
            attempts = [{"status": "error", "reason": "fixture failure"}] * 2
        else:
            (folder / f"seat-{label}.md").write_text(f"Fixture answer from {label}\n")
            result = dict(status="ok", model=s["model"], provider=s["provider"],
                          effort=s["effort"], manifest_sha256=h,
                          round_id=snap.read(folder / "start.json")["round_id"],
                          task_id=f"{folder.name}-{label}")
            if s["jester"]:
                result.update(vote="CHANGES", findings=[dict(id="j", severity="blocker", claim="display only")],
                              resolved=["A-1"])
            if not s["jester"] and plan["tier"] == "full":
                result["vote"] = "option-a" if s["senior"] else "option-b"
            if not s["jester"] and plan["tier"] != "full":
                result["verdict"] = "APPROVE"
            if finding and label == finding:
                result.update(verdict="CHANGES", findings=[dict(id="1", severity="blocker", claim="fixture")])
            if resolve and label == resolve:
                result["resolved"] = ["A-1"]
            attempts = [result]
        snap.save(folder / f"seat-{label}.json", attempts)


class Seating(unittest.TestCase):
    def full(self, **kw):
        return seats.plan(kw.pop("caps", capabilities()), tier="full", authors=["gpt-6.2-sol"],
                          arbiter="claude-sonnet-5-5", architecture=True, **kw)

    def test_approved_roster_and_one_jester(self):
        plan = self.full(require_all=True)
        self.assertEqual(sum(s["jester"] for s in plan["seats"].values()), 1)
        self.assertEqual(plan["members"], 6)
        self.assertEqual(plan["voters"], 5)
        self.assertEqual(plan["makers"], 3)
        self.assertEqual(plan["required"], plan["voters"])
        self.assertEqual([s["model"] for s in plan["seats"].values() if s["jester"]], ["grok-4.7"])
        self.assertEqual({s["family"]: s["weight"] for s in plan["seats"].values()},
                         dict(astra=1.5, fable=1.5, neon=1, sol=1, opus=1, grok=0))
        self.assertEqual(plan["maximum_advisory_weight"], 6)
        self.assertIn("gpt-6.3-astra", {s["model"] for s in plan["seats"].values()})
        self.assertTrue(any(s["wrote_round"] for s in plan["seats"].values()))

    def test_latest_numbered_models_preserve_role_and_maker(self):
        caps = capabilities()
        new_ids = {"astra": "gpt-6.10-astra", "fable": "claude-fable-5-10", "neon": "gemini-5-neon",
                   "opus": "claude-opus-6-1", "sol": "gpt-6.3-sol", "grok": "grok-4.8"}
        for row in seats.roster_view(caps):
            provider = next(p for p in caps["providers"] if p["providerInstanceId"] == row["provider"])
            template = next(m for m in provider["models"] if m["id"] == row["model"])
            new = new_ids[row["family"]]
            for model in (new, new + "-preview", new + "-20270101", "gpt-6.9-astra", "gpt-9-sol-mini"):
                if not any(x["id"] == model for x in provider["models"]):
                    provider["models"].append(dict(template, id=model))
        full = self.full(caps=caps, require_all=True)
        self.assertEqual({s["family"]: s["model"] for s in full["seats"].values()}, new_ids)
        self.assertEqual(full["maximum_advisory_weight"], 6)
        loop = seats.plan(caps, tier="loop", sol=True, authors=["claude-opus-5-5"], arbiter="claude-opus-5-5")
        self.assertEqual(loop["seats"]["A"]["model"], "gpt-6.3-sol")

    def test_refresh_opus_only_between_runs(self):
        caps = capabilities()
        models = next(p["models"] for p in caps["providers"] if p["providerInstanceId"] == "claudeAgent")
        old = self.full(caps=caps)
        for name in ["claude-opus-5-6", "claude-opus-5-9-preview", "claude-opus-5-7-20261221"]:
            models.append(dict(models[0], id=name))
        def opus(plan):
            return next(s["model"] for s in plan["seats"].values() if s["family"] == "opus")
        self.assertEqual(opus(old), "claude-opus-5-5")
        self.assertEqual(opus(self.full(caps=caps)), "claude-opus-5-6")
        models.append(dict(models[0], id="claude-opus-5.6"))
        with self.assertRaisesRegex(ValueError, "Ambiguous release"):
            self.full(caps=caps)

    def test_no_cross_provider_substitution_or_downgrade(self):
        caps = capabilities(["gpt-6.3-astra"])
        cursor = next(p for p in caps["providers"] if p["providerInstanceId"] == "cursor")
        cursor["models"].append(dict(id="gpt-7-astra", options=[dict(id="reasoningEffort", values=["xhigh"])]))
        codex = next(p for p in caps["providers"] if p["providerInstanceId"] == "codex")
        codex["models"].append(dict(id="gpt-6.2-astra", options=[dict(id="reasoningEffort", values=["xhigh"])]))
        plan = self.full(caps=caps)
        self.assertEqual(plan["dropped"][0]["model"], "astra")
        self.assertEqual(plan["voters"], 4)

    def test_new_release_lacking_effort_is_a_disclosed_gap(self):
        caps = capabilities()
        codex = next(p for p in caps["providers"] if p["providerInstanceId"] == "codex")
        codex["models"].append(dict(id="gpt-6.4-astra", options=[dict(id="reasoningEffort", values=["low"])]))
        plan = self.full(caps=caps)
        self.assertEqual(plan["dropped"][0]["model"], "gpt-6.4-astra")
        self.assertNotIn("astra", {s["family"] for s in plan["seats"].values()})

    def test_split_seniors_leave_binary_margin_unchanged(self):
        by_family = {s["family"]: s["weight"] for s in self.full()["seats"].values()}
        left = by_family["astra"] + by_family["neon"]
        right = by_family["fable"] + by_family["sol"] + by_family["opus"]
        self.assertEqual(right - left, 1)
        self.assertEqual(by_family["astra"] + by_family["fable"], 3)

    def test_senior_weight_cannot_supply_a_missing_maker(self):
        with self.assertRaisesRegex(ValueError, "NO_QUORUM: 4 voters from 2 makers"):
            self.full(caps=capabilities(["gemini-4-neon"]))

    def test_strict_shortfall(self):
        with self.assertRaisesRegex(ValueError, "NO_QUORUM"):
            self.full(caps=capabilities(["gpt-6.2-sol"]), require_all=True)
        self.assertEqual(len(self.full(caps=capabilities(["gpt-6.2-sol"]))["dropped"]), 1)

    def test_quorum_requires_makers(self):
        with self.assertRaisesRegex(ValueError, "NO_QUORUM"):
            seats.quorum("full", [dict(model=str(n), maker=str(n % 2)) for n in range(5)])

    def test_jester_cannot_rescue_quorum(self):
        with self.assertRaisesRegex(ValueError, "NO_QUORUM"):
            seats.quorum("full", [dict(model=str(n), maker=str(n), jester=n == 3) for n in range(4)])

    def test_jester_may_not_arbitrate_or_fill_a_voting_slot(self):
        with self.assertRaisesRegex(ValueError, "Jester"):
            seats.plan(capabilities(), tier="full", architecture=True,
                       authors=["claude-opus-5-5"], arbiter="grok-4.7")
        with self.assertRaisesRegex(ValueError, "NO_QUORUM"):
            self.full(required=6)
        plan = self.full(caps=capabilities(["grok-4.7"]), require_all=True)
        self.assertEqual(plan["voters"], plan["members"])
        self.assertEqual(plan["dropped"][0]["model"], "grok")

    def test_author_maker_and_named_model(self):
        data = dict(authors=["GPT Sol"], arbiter="gpt-6.2-sol")
        plan = seats.plan(capabilities(), tier="panel", **data)
        self.assertNotIn("OpenAI", {s["maker"] for s in plan["seats"].values()})
        with self.assertRaisesRegex(ValueError, "Sol"):
            seats.plan(capabilities(), tier="loop", sol=True, **data)

    def test_explicit_exclusions(self):
        self.assertNotIn("xAI", {s["maker"] for s in self.full(excluded=["grok-4.7"])["seats"].values()})

    def test_worker_posix(self):
        with patch.dict(os.environ, {"USER": "w-build"}, clear=True), self.assertRaisesRegex(ValueError, "Worker"):
            self.full()

    def test_jester_variants(self):
        for arbiter in ("grok-4.7-preview", "grok-4.7-xhigh", "Grok"):
            with self.subTest(arbiter=arbiter), self.assertRaises(ValueError):
                seats.plan(capabilities(), tier="full", architecture=True,
                           authors=["claude-opus-5-5"], arbiter=arbiter)

    def test_quoted_title(self):
        from route import route
        self.assertEqual(route('Full council on the "no-downtime" plan'), "full")
        self.assertEqual(route('Do not run "full council"'), "none")

    def test_worker_stops(self):
        with patch.dict(os.environ, USERNAME="w-build"), self.assertRaisesRegex(ValueError, "Worker"):
            self.full()

    def test_identity(self):
        self.assertEqual(seats.check("gemini-4-neon", "xhigh", "gemini-4-neon-xhigh", "xhigh"), "MATCH")
        self.assertEqual(seats.check("gemini-4-neon", "xhigh", "gemini-4-neon"), "MATCH effort unverified")
        for actual, effort in [("gemini-4-carbon-high", "high"), ("gemini-4-neon", "high")]:
            self.assertEqual(seats.check("gemini-4-neon", "xhigh", actual, effort), "MISMATCH")
        self.assertEqual(seats.check("unlisted-1", "high", "unlisted-1"), "MISMATCH")

    def test_wrong_identity_retry(self):
        s = dict(model="gpt-6.2-sol", provider="codex", effort="high")
        wrong = dict(model="gpt-6.1-terra", status="ok")
        with self.assertRaisesRegex(ValueError, "Retry"):
            panel.identity(s, [wrong], "a")
        self.assertEqual(panel.identity(s, [wrong, wrong], "a"), "DROPPED")
        self.assertEqual(panel.identity(s, [wrong, dict(s, status="ok", manifest_sha256="a")], "a"), "MATCH")


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.src = self.base / "source"
        self.src.mkdir()
        self.dest = self.base / "snapshot"
        self.file = self.src / "space d'été.txt"
        self.file.write_bytes(b"first\r\n")

    def git(self, *args):
        cmd = [shutil.which("git"), "-C", str(self.src), "-c", "user.name=Test", "-c",
               "user.email=test@example.invalid", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=NUL",
               *args]
        return subprocess.run(cmd, check=True, capture_output=True).stdout.decode().strip()

    def test_many_plain_paths_use_bounded_git_calls(self):
        self.check_many_paths()

    def test_many_paths_with_text_attributes_use_bounded_git_calls(self):
        (self.src / ".gitattributes").write_bytes(b"* text=auto eol=lf\n")
        self.check_many_paths()

    def check_many_paths(self):
        self.git("init", "-q")
        names = [f"item {i}.txt" for i in range(32)]
        for name in names:
            (self.src / name).write_bytes(b"unchanged\n")
        self.git("add", "--", *names)
        self.git("commit", "-qm", "plain")
        (self.src / names[5]).write_bytes(b"modified\n")
        with patch.object(snap, "git", wraps=snap.git) as calls:
            data = snap.capture(self.src, names, None)
        self.assertEqual(set(data["changed"]), {names[5]})
        self.assertEqual(data["files"][names[5]]["blob"], self.git("hash-object", names[5]))
        self.assertLessEqual(calls.call_count, 10)

    def test_git_blob_matches_path_rules(self):
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "true")
        (self.src / ".gitattributes").write_bytes(b"*.id ident\n*.dat -text\n*.enc working-tree-encoding=UTF-16\n")
        (self.src / "f.id").write_bytes(b"$Id: example $\n")
        (self.src / "f.dat").write_bytes(b"abc\r\n")
        (self.src / "f.enc").write_bytes("hello\n".encode("utf-16"))
        (self.src / "empty").write_bytes(b"")
        self.git("add", ".")
        self.git("commit", "-qm", "filters")
        names = [self.file.name, "f.id", "f.dat", "f.enc", "empty"]
        data = snap.capture(self.src, names, None)
        for name in names:
            self.assertEqual(data["files"][name]["blob"], self.git("hash-object", name), name)
        self.assertFalse(data["changed"])

    def test_plain_and_isolated_test_artifacts(self):
        d = snap.take(self.src, self.dest)
        for _ in range(2):
            self.assertEqual(snap.verify(self.dest), d)
        copy = self.base / "own"
        shutil.copytree(self.dest / "tree", copy)
        (copy / ".pytest_cache").mkdir()
        self.assertEqual(snap.verify(self.dest), d)
        (self.dest / "tree" / self.file.name).write_bytes(b"drift")
        with self.assertRaisesRegex(ValueError, "Snapshot changed"):
            snap.verify(self.dest)

    def test_source_changed(self):
        snap.take(self.src, self.dest)
        self.file.write_bytes(b"second")
        with self.assertRaisesRegex(ValueError, "Source changed"):
            snap.verify(self.dest)

    def test_no_paths_outside_scope(self):
        with self.assertRaises(ValueError):
            snap.take(self.src, self.dest, files=["../outside"])
        self.assertFalse(self.dest.exists())

    def test_unborn_and_ignored(self):
        self.git("init", "-q")
        (self.src / ".gitignore").write_text("*.ignore\n")
        (self.src / "private.ignore").write_text("ignored")
        self.git("add", ".gitignore")
        d = snap.take(self.src, self.dest)
        self.assertIsNone(d["head"])
        self.assertEqual(set(d["files"]), {self.file.name, ".gitignore"})
        self.assertIn("first", (self.dest / "change.diff").read_text())
        self.assertEqual(snap.verify(self.dest), d)

    def test_pr_modes_filters_and_deletion(self):
        self.git("init", "-q")
        (self.src / ".gitattributes").write_bytes(b"* text=auto eol=lf\n")
        (self.src / "remove-me").write_text("gone")
        self.git("add", ".")
        self.git("commit", "-qm", "fixture base")
        base = self.git("rev-parse", "HEAD")
        (self.src / "remove-me").unlink()
        self.file.write_bytes(b"second\r\n")
        d = snap.take(self.src, self.dest)
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture change")
        check = lambda: snap.pr_check(self.dest / "manifest.json", self.src, base, self.git("rev-parse", "HEAD"))
        self.assertEqual(check(), d["manifest_sha256"])
        self.git("update-index", "--chmod=+x", "--", self.file.name)
        self.git("commit", "-qm", "mode changed")
        with self.assertRaisesRegex(ValueError, "modes"):
            check()

    def start(self):
        self.run_dir = self.base / "panel"
        self.plan = panel.initialize(self.run_dir, capabilities(), tier="panel", authors=["gpt-6.2-sol"],
                                     arbiter="gpt-6.2-sol")
        self.q = self.base / "questions"
        self.q.write_text("Review the example")

    def review(self, n, **kw):
        target = self.base / f"r{n}"
        data = snap.take(self.src, target)
        f = panel.prepare(self.run_dir, target, self.q)
        vote(f, self.plan, data["manifest_sha256"], **kw)
        return panel.seal_round(self.run_dir)

    def finish(self):
        return panel.finish(self.run_dir, dict(verdict="APPROVE", arbiter="gpt-6.2-sol", evidence="fixture rerun"))

    def test_replayed_seats_with_identical_material(self):
        self.start()
        self.review(1)
        self.q.write_text("Now challenge the first answer")
        folder = panel.prepare(self.run_dir, self.base / "r1", self.q)
        for path in (self.run_dir / "round-1").glob("seat-*"):
            shutil.copy(path, folder)
        with self.assertRaisesRegex(ValueError, "Stale"):
            panel.seal_round(self.run_dir)

    def test_explicit_stuck(self):
        self.start()
        self.review(1, finding="A")
        result = panel.finish(self.run_dir, dict(verdict="STUCK", arbiter="gpt-6.2-sol", evidence="unresolved"))
        self.assertIn("review-council: STUCK", result)

    def test_panel_approved(self):
        self.start()
        outcome = self.review(1)
        self.assertEqual(outcome["manifest_before"], outcome["manifest_after"])
        self.assertIn("APPROVE", self.finish())
        self.assertTrue((self.run_dir / "review" / "verdict.json").is_file())

    def test_open_blocker_not_approved(self):
        self.start()
        self.review(1, finding="A")
        self.assertIn("CHANGES", self.finish())

    def test_only_originating_seat_can_resolve(self):
        self.start()
        self.review(1, finding="A")
        with self.assertRaisesRegex(ValueError, "reporting seat"):
            self.review(2, resolve="B")

    def test_originating_seat_can_resolve(self):
        self.start()
        self.review(1, finding="A")
        self.file.write_text("correction")
        self.review(2, resolve="A")
        self.assertIn("APPROVE", self.finish())

    def jester_panel(self):
        self.run_dir = self.base / "jester"
        self.q = self.base / "question"
        self.q.write_text("Review these changes")
        self.plan = panel.initialize(self.run_dir, capabilities(), tier="panel", authors=["gpt-6.2-sol"],
                                     arbiter="gpt-6.2-sol", jester=True)
        return next(k for k,v in self.plan["seats"].items() if v["jester"])

    def test_jester_vote_and_blocker_do_not_count(self):
        letter = self.jester_panel()
        r = self.review(1)
        self.assertFalse(r["ballots"][letter]["counted"])
        self.assertEqual(r["ballots"][letter]["display_vote"], "CHANGES")
        self.assertFalse(r["ledger"])
        self.assertEqual(set(r["tally"]), {"APPROVE"})
        self.assertEqual(r["counted_voters"], 2)
        self.assertIn("APPROVE", self.finish())
        report = (self.run_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("Vote (uncounted) CHANGES", report)
        self.assertIn("Fixture answer from " + letter, report)

    def test_jester_cannot_close_a_real_blocker(self):
        self.jester_panel()
        result = self.review(1, finding="A")
        self.assertEqual(result["ledger"]["A-1"]["status"], "open")
        self.assertIn("CHANGES", self.finish())

    def test_missing_jester_cannot_block_an_approval(self):
        letter = self.jester_panel()
        r = self.review(1, miss=[letter])
        self.assertEqual(r["gaps"], [letter])
        self.assertEqual(r["counted_voters"], 2)
        self.assertIn("APPROVE", self.finish())

    def test_frozen_ballots_and_ledgers(self):
        self.start()
        self.review(1, finding="A")
        result = self.run_dir / "round-1/result.json"
        data = snap.read(result)
        data["ledger"] = {}
        result.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "result changed"):
            self.finish()

    def test_default_budget_cannot_extend(self):
        self.start()
        for n in (1, 2, 3):
            self.review(n, finding="A")
        with self.assertRaisesRegex(ValueError, "budget"):
            self.review(4)
        self.assertIn("STUCK", self.finish())

    def test_high_risk_loop_uses_five_rounds_only_for_open_items(self):
        self.run_dir = self.base / "extended"
        self.q = self.base / "q"
        self.q.write_text("Review the race")
        self.plan = panel.initialize(self.run_dir, capabilities(), tier="loop", authors=["gpt-6.2-sol"],
                                     arbiter="gpt-6.2-sol", risk="concurrency")
        for n in (1, 2, 3, 4):
            self.review(n, finding="A")
        self.review(5, resolve="A")
        self.assertIn("APPROVE", self.finish())

    def test_unneeded_extension_refused(self):
        self.run_dir = self.base / "short"
        self.q = self.base / "q"
        self.q.write_text("Review")
        self.plan = panel.initialize(self.run_dir, capabilities(), tier="loop", authors=["gpt-6.2-sol"],
                                     arbiter="gpt-6.2-sol", risk="auth")
        for n in (1, 2, 3):
            self.review(n)
        with self.assertRaisesRegex(ValueError, "No open material"):
            self.review(4)

    def test_lost_reviewer_stuck(self):
        self.start()
        self.review(1, miss=["B"])
        self.assertIn("STUCK", self.finish())


if __name__ == "__main__":
    unittest.main()
