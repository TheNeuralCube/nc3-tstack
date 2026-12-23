"""Exercise the real Python pipeline with synthetic, offline reviews. No model calls."""
import json
import subprocess
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = Path(os.environ.get("NC3_TEST_SKILLS", ROOT / "skills"))
ARCH = SKILLS / "nc3-delivery-architecture-council-skill"
REVIEW = SKILLS / "nc3-delivery-review-council-skill"
sys.path[:0] = [str(p / "scripts") for p in (ARCH, REVIEW)]

import new_arena
import panel
import snapshot
sys.path.extend(str(ROOT / "skills" / p.name / "scripts") for p in (ARCH, REVIEW))
import test_council_gate as fixtures
fixtures.GATE = ARCH / "scripts" / "council_gate.py"
from test_review import capabilities, vote


class Flow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.arena = new_arena.create(self.tmp / "test arena")
        self.config = self.arena / "council-arena.json"
        self.author = ["--maker", "Anthropic", "--model", "claude-fable-5-2", "--provider", "route-a",
                       "--harness", "fixture"]
        self.arbiter = ["--maker", "Anthropic", "--model", "claude-sonnet-5-5", "--provider", "route-b",
                        "--harness", "fixture"]
        self.final = self.arena / "final-blueprint"
        self.run_dir = self.final / "panel"

    def check(self, *args, error=None):
        result = fixtures.gate(*args)
        output = fixtures.out(result)
        if error:
            self.assertNotEqual(result.returncode, 0, output)
            self.assertIn(error, output)
        else:
            self.assertEqual(result.returncode, 0, output)
        self.assertNotIn("Traceback", output)
        return output

    def configure(self, axes):
        self.cfg = snapshot.read(self.config)
        self.cfg["question"]["axes"] = [{"id": a, "name": f"Criterion {a}"} for a in axes]
        self.config.write_text(json.dumps(self.cfg), encoding="utf-8-sig")

    def start(self, axes):
        self.configure(axes)
        return self.blind(self.author)

    def blind(self, author):
        message = self.check("init", "--arena", self.arena, *author)
        self.assertIn("AUDIT_TARGET: none", message)
        rd = Path(message.split("ROUND_INITIALIZED: ")[1].splitlines()[0])
        fixtures.write(rd / fixtures.BLIND[0], fixtures.md01())
        design = fixtures.doc("Proposal", [(heading, [fixtures.para(author[3], 105)])
                                           for heading in self.cfg["question"]["blind_headings"]])
        fixtures.write(rd / fixtures.BLIND[1], design)
        self.check("lock-blind", "--round-dir", rd)
        return rd

    def close_design(self, axes):
        fixtures.write(self.rd / fixtures.POST[0], fixtures.md03("01", axes=axes, claims=0))
        fixtures.write(self.rd / fixtures.POST[1], fixtures.md04(axes=axes))
        for action in ("render", "verify", "close"):
            self.check(action, "--round-dir", self.rd)

    def design(self, axes):
        self.rd = self.start(axes)
        self.close_design(axes)
        self.check("init-final", "--arena", self.arena, *self.author, error="CONFLICT_OF_INTEREST")
        result = self.check("init-final", "--arena", self.arena, *self.arbiter)
        self.assertIn("same maker", result)
        self.assertNotIn("same provider", result)
        self.plan = panel.initialize(self.run_dir, capabilities(), tier="full",
                                     arbiter="claude-sonnet-5-5", authors=["claude-fable-5-2"],
                                     architecture=True, require_all=True)

    def prepare_round(self, n, *, changes=False, dissent=(), **kwargs):
        target = self.tmp / f"snapshot-{n}"
        selected = list(snapshot.read(self.final / "final-meta.json")["panel_inputs"])
        if n >= 3 and self.plan.get("seven_roster_sha256"):
            selected.extend("final-blueprint/" + name for name in fixtures.FINAL)
        elif n == 3:
            selected.append("final-blueprint/" + fixtures.FINAL[1])
        manifest = snapshot.take(self.arena, target, files=selected)
        q = fixtures.write(self.tmp / f"questions-{n}.md", f"Fixture round {n}")
        folder = panel.prepare(self.run_dir, target, q)
        vote(folder, self.plan, manifest["manifest_sha256"], **kwargs)
        if n >= 3 and self.plan.get("seven_roster_sha256"):
            for label in self.plan["seats"]:
                path = folder / f"seat-{label}.json"
                attempts = snapshot.read(path)
                reply = attempts[-1]
                if reply["status"] == "ok":
                    reply["vote"] = "CHANGES" if changes or label in dissent else "APPROVE"
                    path.write_text(json.dumps(attempts))
                    (folder / f"seat-{label}.md").write_text(
                        f"Pump replay by {label}\nVOTE {reply['vote']} {reply['round_id']} {reply['manifest_sha256']}\n")
        return folder

    def review_round(self, n, **kwargs):
        self.prepare_round(n, **kwargs)
        return panel.seal_round(self.run_dir)

    def seven(self):
        self.roster = self.tmp / "seven.toml"
        self.models = ["gpt-7-astra", "gpt-7-sol", "gemini-5-neon", "gemini-5-carbon",
                       "claude-fable-6", "claude-opus-5-6", "claude-haiku-6"]
        self.roster.write_text("".join(
            f'[[seat]]\nfamily="{m}"\nprovider="fixture"\noption="effort"\neffort="high"\n'
            for m in ["astra", "sol", "neon", "carbon", "fable", "opus", "haiku"]))
        self.caps = dict(providers=[dict(providerInstanceId="fixture", models=[
            dict(id=m, options=[dict(id="effort", values=["high"])]) for m in self.models])])
        self.kw = dict(tier="full", architecture=True, authors=[self.author[3], "gemini-design-1"],
                       arbiter=self.arbiter[3], seven_roster_path=self.roster)

    def test_seven_preflight_and_shortage_cli(self):
        self.seven()
        catalog = self.tmp / "catalog.json"
        command = [sys.executable, "-B", str(REVIEW / "scripts/panel.py"), "plan", "--tier", "full",
                   "--architecture", "--author", self.author[3], "--arbiter", self.arbiter[3],
                   "--seven-roster", str(self.roster), "--capabilities", str(catalog)]
        catalog.write_text(json.dumps(self.caps))
        output = subprocess.check_output(command)
        self.assertEqual(json.loads(output)["required"], 7)
        self.caps["providers"][0]["models"].append(dict(self.caps["providers"][0]["models"][0], id="claude-opus-5-10"))
        plan = panel.seat_check.plan(self.caps, **self.kw)
        self.assertIn("claude-opus-5-10", {s["model"] for s in plan["seats"].values()})
        self.caps["providers"][0]["models"].pop()
        self.caps["providers"][0]["models"].pop()
        catalog.write_text(json.dumps(self.caps))
        error = subprocess.run(command, capture_output=True)
        self.assertNotEqual(error.returncode, 0)
        self.assertIn(b"NO_QUORUM: 6 voters", error.stderr)

    def test_seven_rejects_conflicts_and_exclusions(self):
        self.seven()
        for key, value, reason in [("authors", [self.models[0]], "author conflict"),
                                   ("arbiter", self.models[1], "arbiter conflict"),
                                   ("excluded", [self.models[2]], "excluded by operator"),
                                   ("arbiter", "grok-4.7", "eligible"),
                                   ("architecture", False, "arbiter required")]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, reason):
                panel.seat_check.plan(self.caps, **{**self.kw, key: value})
        original = self.roster.read_text()
        for replacement in ["grok", "sol", "unknown"]:
            self.roster.write_text(original.replace("astra", replacement))
            with self.assertRaisesRegex(ValueError, "Excluded|Duplicate"):
                panel.seat_check.plan(self.caps, **self.kw)

    def test_seven_excludes_discovered_baseline(self):
        self.seven()
        self.configure([1, 2])
        self.cfg["question"]["seven_roster_sha256"] = panel.content(self.roster)
        self.cfg.pop("baseline_dir", None)
        self.config.write_text(json.dumps(self.cfg))
        (self.arena / "sealed-baselines" / "previous").mkdir(parents=True)
        for command, identity in [("init-final", self.arbiter), ("init", self.author)]:
            with self.subTest(command=command):
                self.check(command, "--arena", self.arena, *identity, error="fresh arena")

    def start_seven(self, allow_return=False):
        self.seven()
        axes = [1, 2]
        self.configure(axes)
        self.cfg["question"]["seven_roster_sha256"] = panel.content(self.roster)
        self.config.write_text(json.dumps(self.cfg))
        self.check("init", "--arena", self.arena, "--maker", "xAI", "--model", "grok-4.7",
                   "--provider", "fixture", "--harness", "fixture", error="eligible participants")
        self.rd = self.blind(self.author)
        self.close_design(axes)
        self.check("init-final", "--arena", self.arena, *self.arbiter, error="two distinct")
        prior = self.rd
        self.rd = self.blind(["--maker", "Google", "--model", "gemini-design-1",
                              "--provider", "second", "--harness", "fixture"])
        self.assertNotEqual(prior, self.rd)
        self.close_design(axes)
        self.check("init-final", "--arena", self.arena, *self.arbiter)
        with self.assertRaisesRegex(ValueError, "arena policy"):
            panel.initialize(self.run_dir, capabilities(), tier="full", architecture=True,
                             authors=self.kw["authors"], arbiter=self.arbiter[3])
        self.plan = panel.initialize(self.run_dir, self.caps, allow_return=allow_return, **self.kw)
        return axes

    def challenge(self, changes=False, allow_return=False):
        axes = self.start_seven(allow_return)
        self.review_round(1)
        self.review_round(2)
        self.draft(axes)
        self.review_round(3, finding="A" if changes else None, changes=changes)
        return dict(arbiter=self.arbiter[3], verdict="APPROVE", evidence="Replayed the pump failure",
                    adjudicated={"A-1": "Added a spare pump"} if changes else {},
                    senior_responses={"astra": "Replay passed", "fable": "Retry verified"})

    def test_seven_dispositions_cannot_overrule_seven_changes(self):
        ruling = self.challenge(True)
        self.assertIn("CHANGES", panel.finish(self.run_dir, ruling))
        self.check("render", "--final", "--arena", self.arena)
        self.check("close", "--final", "--arena", self.arena, error="PANEL_INCOMPLETE")
        self.assertFalse((self.final / "final-seal.json").exists())

    def test_seven_cannot_seal_an_unvoted_revision(self):
        ruling = self.challenge()
        self.assertIn("APPROVE", panel.finish(self.run_dir, ruling))
        spec = self.final / fixtures.FINAL[1]
        spec.write_bytes(spec.read_bytes() + b"\nUse a different pump.\n")
        self.check("render", "--final", "--arena", self.arena)
        self.check("close", "--final", "--arena", self.arena, error="PANEL_INCOMPLETE")
        self.assertFalse((self.final / "final-seal.json").exists())

    def revise(self):
        path = self.final / fixtures.FINAL[1]
        path.write_bytes(path.read_bytes() + b"\nAdd a spare pump.\n")
        return path

    def test_seven_one_return_with_dissent_and_replay(self):
        ruling = self.challenge(True, allow_return=True)
        spec = self.revise()
        folder = self.prepare_round(4, resolve="A", dissent=["B"])
        raw = folder / "seat-C.json"
        original = snapshot.read(raw)[0]
        for key, value, message in [
            ("round_id", snapshot.read(self.run_dir / "round-3/start.json")["round_id"], "Stale"),
            ("manifest_sha256", "stale", "different material"),
            ("task_id", "round-3-C", "duplicate"),
            ("vote", "CHANGES", "returned ballot"),
            ("vote", "", "Missing vote"),
            ("verdict", "CHANGES", "inconsistent"),
            ("model", "other", "Retry"),
            ("resolved", ["A-1"], "reporting seat"),
            ("findings", [dict(id="2", severity="blocker", claim="broken")], "contradicts"),
        ]:
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, message):
                raw.write_text(json.dumps([{**original, key: value}]))
                panel.seal_round(self.run_dir)
        raw.write_text(json.dumps([original]))
        answer = folder / "seat-C.md"
        body = answer.read_bytes()
        answer.unlink()
        with self.assertRaises(FileNotFoundError):
            panel.seal_round(self.run_dir)
        answer.write_bytes(body)
        result = panel.seal_round(self.run_dir)
        self.assertEqual(result["counted_voters"], 7)
        self.assertEqual(result["ledger"]["A-1"]["status"], "resolved")
        with self.assertRaisesRegex(ValueError, "budget"):
            panel.prepare(self.run_dir, self.tmp, self.config)
        good = spec.read_bytes()
        spec.write_bytes(good + b"Another revision")
        with self.assertRaisesRegex(ValueError, "Unapproved"):
            panel.finish(self.run_dir, ruling)
        spec.write_bytes(good)
        self.assertIn("APPROVE", panel.finish(self.run_dir, ruling))
        report = (self.run_dir / "report.md").read_text(encoding="utf-8")
        for text in ("Round 3 A CHANGES", "Round 4 B CHANGES", "Approved manifest", "Added a spare pump",
                     "Resolved by reviewers", "Changed files — " + spec.name):
            self.assertIn(text, report)
        self.check("render", "--final", "--arena", self.arena)
        for name in (*fixtures.FINAL, fixtures.FINAL_HTML):
            path = self.final / name
            body = path.read_bytes()
            path.write_bytes(body + b" ")
            self.check("close", "--final", "--arena", self.arena, error="PANEL_INCOMPLETE")
            path.write_bytes(body)
        summary = self.final / "04-summary.html"
        summary.write_bytes(b"Added later")
        self.check("verify", "--final", "--arena", self.arena, error="PANEL_INCOMPLETE")
        summary.unlink()
        receipt = self.run_dir / "receipt.json"
        data = receipt.read_bytes()
        receipt.write_text(json.dumps(dict(snapshot.read(receipt), approved_manifest="wrong")))
        self.check("verify", "--final", "--arena", self.arena, error="PANEL_INCOMPLETE")
        receipt.write_bytes(data)
        self.assertIn("FINAL_SEAL_WRITTEN", self.check("close", "--final", "--arena", self.arena))
        self.check("verify", "--final", "--arena", self.arena)

    def short_challenge(self, allow_return=True, blocker=False):
        # Exercise the driver without repeating the independent gate setup.
        self.seven()
        self.final.mkdir()
        meta = dict(seven_roster_sha256=panel.content(self.roster), model=self.arbiter[3],
                    author_models=self.kw["authors"], panel_inputs={"brief.md": panel.content(self.arena / "brief.md")})
        snapshot.save(self.final / "final-meta.json", meta)
        self.plan = panel.initialize(self.run_dir, self.caps, allow_return=allow_return, **self.kw)
        self.review_round(1)
        self.review_round(2)
        self.draft([1])
        self.review_round(3, changes=True, finding="A" if blocker else None)
        return dict(arbiter=self.arbiter[3], verdict="APPROVE", evidence="Pump replay",
                    senior_responses={"astra": "Checked", "fable": "Checked"})

    def test_no_implied_extension(self):
        ruling = self.short_challenge(allow_return=False)
        self.revise()
        with self.assertRaisesRegex(ValueError, "budget"):
            self.review_round(4)
        with self.assertRaisesRegex(ValueError, "Unapproved"):
            panel.finish(self.run_dir, ruling)
        self.assertFalse((self.run_dir / "receipt.json").exists())

    def test_no_reroll_or_missing_seat(self):
        ruling = self.short_challenge()
        with self.assertRaisesRegex(ValueError, "reroll"):
            self.review_round(4)
        self.revise()
        self.tmp.joinpath("snapshot-4").rename(self.tmp / "first-snapshot")
        self.assertIn("NO_QUORUM", self.review_round(4, miss=["G"])["stuck"])
        self.assertIn("STUCK", panel.finish(self.run_dir, ruling))

    def test_open_blocker_survives_disposition_and_votes(self):
        ruling = self.short_challenge(blocker=True)
        self.revise()
        self.review_round(4)
        ruling["adjudicated"] = {"A-1": "Arbiter liked the spare pump"}
        path = fixtures.write(self.tmp / "ruling.json", json.dumps(ruling))
        result = subprocess.run([sys.executable, "-B", REVIEW / "scripts/panel.py", "finish",
                                 "--run", self.run_dir, "--ruling", path], capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"UNAPPROVED", result.stdout)
        self.assertIn(b"blockers=1", result.stdout)
        self.assertIsNone(snapshot.read(self.run_dir / "receipt.json")["approved_manifest"])

    def test_clear_changes_majority_even_without_blockers(self):
        ruling = self.short_challenge()
        self.revise()
        self.review_round(4, changes=True)
        self.assertIn("CHANGES", panel.finish(self.run_dir, ruling))
        with self.assertRaisesRegex(ValueError, "closed"):
            panel.finish(self.run_dir, ruling)

    def test_return_close_decision_binds_the_return(self):
        ruling = self.short_challenge()
        self.revise()
        seats = self.plan["seats"]
        dissent = [k for k, s in seats.items() if s["senior"]] + [k for k, s in seats.items() if not s["senior"]][:1]
        result = self.review_round(4, dissent=dissent)
        self.assertEqual(result["tally"]["CHANGES"]["weight"], 4)
        self.assertIn("DECISION_REQUIRED", panel.finish(self.run_dir, ruling))
        request = snapshot.read(self.run_dir / "decision-request.json")
        self.assertEqual(request["round_sha256"], result["result_sha256"])
        self.assertTrue(all(result["manifest_after"] in answer for answer in request["recommendations"].values()))
        decision = dict(request_id=request["request_id"], choice="APPROVE", reason="Observed recovery")
        self.assertIn("APPROVE", panel.finish(self.run_dir, ruling, decision))
        panel.verify_ratification(self.run_dir, self.plan, snapshot.read(self.run_dir / "receipt.json"),
                                  snapshot.read(self.run_dir / "adjudication.json"))

    def test_two_blind_designs_and_three_seven_voter_rounds(self):
        axes = self.start_seven()
        for n in range(1, 4):
            if n == 3:
                self.draft(axes)
                log = self.final / fixtures.FINAL[2]
                fixtures.write(log, log.read_text(encoding="utf-8").replace(
                    "The Jester supplied separate commentary and an uncounted vote.", "Seven votes."))
            result = self.review_round(n)
            self.assertEqual(result["counted_voters"], 7)
            self.assertEqual(result["advisory_weight"], 8)
            if n == 3:
                self.assertEqual(result["tally"]["APPROVE"], {"seats": 7, "weight": 8})
            else:
                self.assertEqual(result["tally"]["option-a"], {"seats": 2, "weight": 3})
            self.assertFalse(result["stuck"])
        ruling = dict(arbiter=self.arbiter[3], verdict="APPROVE", evidence="Replay OK")
        with self.assertRaisesRegex(ValueError, "senior recommendation"):
            panel.finish(self.run_dir, ruling)
        panel.finish(self.run_dir, dict(ruling, senior_responses={"astra":"Replay passed", "fable":"Retry verified"}))
        for cmd in ("render", "verify", "close", "verify"):
            self.check(cmd, "--final", "--arena", self.arena)

    def test_seven_lost_seat_cannot_approve_or_advance(self):
        self.seven()
        self.kw.update(architecture=False, authors=["muse-author-1"])
        run = self.tmp / "review"
        plan = panel.initialize(run, self.caps, **self.kw)
        target = self.tmp / "snapshot"
        h = snapshot.take(self.arena, target, files=["brief.md"])["manifest_sha256"]
        q = fixtures.write(self.tmp / "q", "Fictional orchard")
        vote(panel.prepare(run, target, q), plan, h, miss=["A"])
        self.assertIn("NO_QUORUM: 6", panel.seal_round(run)["stuck"])
        with self.assertRaisesRegex(ValueError, "stopped"):
            panel.prepare(run, target, q)
        self.assertIn("STUCK", panel.finish(run, dict(arbiter=self.arbiter[3],
                      verdict="APPROVE", evidence="Missing reviewer")))

    def test_seven_recovery_dissent_and_duplicate_tasks(self):
        self.seven()
        self.kw.update(architecture=False, authors=["muse-author-1"])
        run = self.tmp / "review"
        plan = panel.initialize(run, self.caps, **self.kw)
        folder = self.tmp / "fiction"
        folder.mkdir()
        (folder / "plan.md").write_text("Robots water an orchard")
        for n in range(1, 4):
            if n == 3:
                snapshot.take(folder, self.tmp / "no-draft")
                with self.assertRaisesRegex(ValueError, "review-draft"):
                    panel.prepare(run, self.tmp / "no-draft", self.tmp / "q2")
                (folder / "review-draft.md").write_text("One pump per orchard")
            target = self.tmp / f"snapshot-{n}"
            h = snapshot.take(folder, target)["manifest_sha256"]
            rd = panel.prepare(run, target, fixtures.write(self.tmp / f"q{n}", f"Phase {n}"))
            with self.assertRaises(FileNotFoundError):
                panel.seal_round(run)
            vote(rd, plan, h, finding="A" if n == 1 else None)
            if n == 2:
                path = rd / "seat-B.json"
                original = snapshot.read(path)[0]
                for key, value, error in [("task_id", "round-2-A", "duplicate"),
                                          ("task_id", "round-1-B", "duplicate"),
                                          ("vote", "ABSTAIN", "Missing vote"),
                                          ("provider", None, "Retry"),
                                          ("effort", None, "Unverified")]:
                    path.write_text(json.dumps([{**original, key: value}]))
                    with self.assertRaisesRegex(ValueError, error):
                        panel.seal_round(run)
                path.write_text(json.dumps([original]))
            panel.seal_round(run)
        self.assertIn("CHANGES", panel.finish(run, dict(arbiter=self.arbiter[3],
                      verdict="APPROVE", senior_responses={"astra":"checked", "fable":"checked"}, evidence="Replayed the pump outage")))
        self.assertIn("A-1 [blocker]", (run / "report.md").read_text(encoding="utf-8"))

    def draft(self, axes):
        evidence, _, log = fixtures.final_docs(claim_ids=(), axes=axes, applied="No operator decisions on file.")
        log += "\n## Panel\n\nThe synthetic reviewers examined the draft. The Jester supplied separate commentary and an uncounted vote."\
               "\n## Panel Input That Changed a Ruling\n\nThe replay check added a recovery condition."\
               "\n## Panel Input Rejected\n\nA second queue would duplicate the recorded history.\n"
        spec = fixtures.md04(axes=axes, source="PRIOR R01").replace("## Merged Design", "## Design")
        spec += "\n## Build Plan\n\nPrototype locally, verify and reverse the change.\n"
        for name, body in zip(fixtures.FINAL, [evidence, spec, log]):
            fixtures.write(self.final / name, body)

    def exercise(self, axes):
        self.design(axes)
        self.review_round(1)
        self.review_round(2)
        self.draft(axes)
        self.check("render", "--final", "--arena", self.arena)
        self.check("verify", "--final", "--arena", self.arena, error="PANEL_INCOMPLETE")
        self.review_round(3)
        ruling = dict(arbiter="claude-sonnet-5-5", verdict="APPROVE", evidence="Test fixture reran checks")
        with self.assertRaisesRegex(ValueError, "senior recommendation"):
            panel.finish(self.run_dir, ruling)
        ruling["senior_responses"] = {"astra": "Adopted after replay test", "fable": "Rejected after retry test"}
        for _ in range(2):
            self.assertIn("DECISION_REQUIRED", panel.finish(self.run_dir, ruling))
            self.assertFalse((self.run_dir / "receipt.json").exists())
        request = snapshot.read(self.run_dir / "decision-request.json")
        self.assertEqual(len(request["recommendations"]), 5)
        answer = dict(choice="option-b", reason="Fictional operator chose the redundant pump")
        with self.assertRaisesRegex(ValueError, "Stale"):
            panel.finish(self.run_dir, ruling, dict(answer, request_id="old"))
        report = panel.finish(self.run_dir, ruling, dict(answer, request_id=request["request_id"]))
        self.assertIn("APPROVE", report)
        self.check("render", "--final", "--arena", self.arena)
        self.assertIn("Same maker (Anthropic)", (self.final / fixtures.FINAL_HTML).read_text(encoding="utf-8"))
        for cmd in ("verify", "close", "verify"):
            self.check(cmd, "--final", "--arena", self.arena)
        self.assertIn("COUNCIL_STATUS: OK", self.check("status", "--arena", self.arena))
        seal = snapshot.read(self.final / "final-seal.json")
        self.assertIn("panel/receipt.json", seal["files"])
        self.assertEqual(sum(k.endswith(".md") and "/seat-" in k for k in seal["files"]),
                         3 * self.plan["members"])
        report = (self.run_dir / "report.md").read_text(encoding="utf-8")
        self.assertEqual(report.count("Vote (uncounted) CHANGES"), 3)
        self.assertIn("blockers=0", report)
        self.assertIn("Adopted after replay test", report)
        self.assertIn("Rejected after retry test", report)
        self.assertEqual(report.count("Advisory weight: 6.0."), 3)
        self.assertEqual(report.count("Advisory tie."), 3)
        for n in range(1, 4):
            result = snapshot.read(self.run_dir / f"round-{n}" / "result.json")
            self.assertEqual(result["counted_voters"], self.plan["voters"])
            self.assertEqual(result["counted_makers"], self.plan["makers"])
            self.assertEqual(result["tally"], {"option-a": {"seats": 2, "weight": 3},
                                               "option-b": {"seats": 3, "weight": 3}})
        fixtures.write(self.run_dir / "round-1" / "seat-A.md", "changed")
        self.check("verify", "--final", "--arena", self.arena, error="TAMPER")

    def test_joint_senior_bonus(self):
        seats = {name: dict(family=name, senior=name in ("astra", "fable"))
                 for name in ("astra", "fable", "sol")}
        for second, identity, bonus in (("A", "MATCH", True), ("B", "MATCH", False),
                                        ("ABSTAIN", "MATCH", False), (None, "MATCH", False),
                                        ("A", "DROPPED", False), ("A", "UNVERIFIED", False)):
            ballots = {name: dict(counted=True, identity="MATCH", attempts=[dict(vote=choice)])
                       for name, choice in zip(seats, ("A", second, "C"))}
            ballots["fable"].update(identity=identity, counted=identity != "DROPPED")
            totals, joint = panel.tally_choices(seats, ballots)
            self.assertEqual(joint, "A" if bonus else None)
            self.assertEqual(totals["A"]["weight"], 3 if bonus else 2 if identity == "UNVERIFIED" else 1)
            self.assertEqual(totals["C"]["weight"], 1)
            self.assertNotIn("ABSTAIN", totals)
            if second == "B":
                self.assertEqual(totals["B"]["weight"], 1)

    def test_half_vote_and_clear_margin(self):
        for totals, expected in [([3, 3], True), ([3, 3.5, 1.5], True), ([4, 3], False), ([6], False)]:
            self.assertEqual(panel.close_margin({k: {"weight": w} for k, w in enumerate(totals)}), expected)

    def test_one_axis_to_closed_blueprint(self):
        self.exercise(["storage"])

    def test_three_axes_to_closed_blueprint(self):
        self.exercise([2, 4, 9])

    def test_missing_duplicate_and_unexpected_axis(self):
        rd = self.start([1, 2, 3])
        fixtures.write(rd / fixtures.POST[0], fixtures.md03("01", axes=[1, 2, 3]))
        for axes, error in [([1, 3], "no row for axis 2"), ([1, 2, 2, 3], "duplicate axis 2"),
                            ([1, 2, 3, 4], "undeclared axis")]:
            fixtures.write(rd / fixtures.POST[1], fixtures.md04(axes=axes))
            self.check("render", "--round-dir", rd)
            self.check("verify", "--round-dir", rd, error=error)

    def test_duplicate_configuration(self):
        self.configure([1, "1"])
        self.check("init", "--arena", self.arena, *self.author, error="Duplicate axis")
        self.assertFalse((self.arena / "rounds").exists())

    def test_changed_rubric_prevents_sealing(self):
        self.configure([1])
        output = self.check("init", "--arena", self.arena, *self.author)
        rd = Path(output.split("ROUND_INITIALIZED: ")[1].splitlines()[0])
        fixtures.write(self.arena / "rubric.md", "Changed after the round opened")
        self.check("lock-blind", "--round-dir", rd, error="QUESTION_CHANGED")

    def test_strict_roster_stops_on_lost_vote(self):
        self.design([1])
        one = next(k for k, v in self.plan["seats"].items() if not v["jester"])
        response = self.review_round(1, miss=[one])
        self.assertIn("NO_QUORUM", response["stuck"])
        with self.assertRaisesRegex(ValueError, "stopped"):
            self.review_round(2)

    def test_review_requires_every_sealed_design(self):
        self.design([1])
        target = self.tmp / "partial"
        snapshot.take(self.arena, target, files=["rubric.md", "brief.md"])
        q = fixtures.write(self.tmp / "question", "Test")
        with self.assertRaisesRegex(ValueError, "exactly the required"):
            panel.prepare(self.run_dir, target, q)
        self.assertFalse((self.run_dir / "round-1").exists())

    def test_no_overwriting_an_arena(self):
        with self.assertRaises(ValueError):
            new_arena.create(self.arena)
        with self.assertRaises(ValueError):
            new_arena.create(self.arena / "child")


if __name__ == "__main__":
    unittest.main()
