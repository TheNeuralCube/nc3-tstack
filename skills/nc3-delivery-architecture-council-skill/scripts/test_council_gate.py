"""Black-box tests for council_gate.py (skill 0.4.0).

Run from anywhere:  python scripts/test_council_gate.py
Every test builds a throwaway arena in the system temp folder. Nothing here
touches a real arena or a real audit target.
"""
import hashlib
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE = HERE / "council_gate.py"
SKILL = HERE.parent

AUTHOR = ("--maker", "Beta", "--provider", "Beta Labs", "--model", "Model 2", "--harness", "Test Harness")
OTHER = ("--maker", "Delta", "--provider", "Delta Works", "--model", "Model 9", "--harness", "Other Harness")
ROUND = "round-02-beta-labs-model-2"
BLIND = ("01-blind-audit.md", "02-blind-design-spec.md")
POST = ("03-comparison-and-critique.md", "04-merged-consensus-spec.md")
HTML = "05-human-council-briefing.html"
VAULT = "council-vault.zip"


# ---------------------------------------------------------------- helpers

def gate(*args, cwd=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, str(GATE), *[str(a) for a in args]],
        cwd=str(cwd) if cwd else None, env=env, capture_output=True,
        text=True, encoding="utf-8", errors="replace",
    )


def out(proc):
    return proc.stdout + proc.stderr


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def tree_state(root):
    """Every file under root -> (sha256, mtime_ns)."""
    root = Path(root)
    return {
        p.relative_to(root).as_posix(): (sha(p), p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def para(tag, n):
    """n filler words, unique to tag, so a dropped document is detectable."""
    return " ".join(f"{tag}{i}" for i in range(n))


def doc(title, sections):
    lines = [f"# {title}", ""]
    for head, body in sections:
        lines += [f"## {head}", "", *body, ""]
    return "\n".join(lines)


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(r) + " |" for r in rows]


def md01(words=450, drop=()):
    sections = [
        ("Empirical Evidence", [para("ev", words)]),
        ("Root-Cause Failure Modes", [para("rc", 60)]),
        ("What Worked Worth Keeping", [para("ww", 60)]),
        ("Extraction & Salvage Map", [para("sm", 60)]),
    ]
    return doc("Blind Audit", [s for s in sections if s[0] not in drop])


def md02(urls=3, token=False, words=450, drop=(), extra=()):
    cites = [f"- Source {i}: https://example.org/source-{i}" for i in range(urls)]
    if token:
        cites.append("WEB_ACCESS_UNAVAILABLE")
    if not cites:
        cites = ["No sources."]
    sections = [
        ("Folder Hierarchy", ["```text", "root/", "  area-a/", "```", "", para("fh", words)]),
        ("Adapter Integration", [para("mh", 40)]),
        ("Session Isolation", [para("si", 40)]),
        ("Shared Memory", [para("me", 40)]),
        ("System Healing", [para("sh", 40)]),
        ("Software Factory", [para("sf", 40)]),
        ("Migration Plan", [para("mp", 40)]),
        ("External Industry Research & Citations", cites),
    ]
    return doc("Blind Design Spec", [s for s in sections if s[0] not in drop] + list(extra))


def md03(nn="02", axes=range(1, 9), claims=1, checks=3, drop=(), claim_id=None, words=300):
    h2h = table(["Axis", "Round 01", "Mine", "Verdict"],
                [[f"{a}. axis{a}", f"base{a}", f"mine{a}", f"verdict{a}"] for a in axes])
    psv = table(["Claim", "Source", "How checked", "Result"],
                [[f"claim{i}", "R01", f"counted{i}", f"confirmed{i}"] for i in range(checks)])
    if claims:
        dc = table(["ID", "Claim in dispute", "Positions", "Test that settles it", "Result so far"],
                   [[claim_id or f"D-{nn}-{i + 1}", f"disputed{i}", "R01 says a; I measured b",
                     f"count{i}", "TESTED: got b"] for i in range(claims)])
    else:
        dc = ["No disputed claims."]
    sections = [
        ("Multi-Agent Convergences", [para("cv", words)]),
        ("Audit Blind Spots Across All Rounds", [para("bs", 60)]),
        ("Post-Seal Verification", psv),
        ("Head-to-Head Comparison", h2h),
        ("Disputed Claims", dc),
        ("Anti-Kitchen-Sink Pruning", [para("pr", 60)]),
    ]
    return doc("Comparison and Critique", [s for s in sections if s[0] not in drop])


def md04(axes=range(1, 9), forks=2, source="MINE", evidence="TESTED: counted", lead=(),
         words=300, drop=(), forks_body=None):
    dt = table(["Axis", "Mechanism", "Source", "Replaces", "Evidence", "Reversal test"],
               [[f"{a}. axis{a}", f"mech{a}", source, f"old{a}", evidence, f"flip{a}"] for a in axes])
    if forks_body is None:
        forks_body = [f"{i + 1}. fork{i} question" for i in range(forks)] or ["No open forks."]
    sections = list(lead) + [
        ("Decision Table", dt),
        ("Merged Design", [para("md", words)]),
        ("Pick-and-Choose Provenance Ledger", [para("pl", 60)]),
        ("Operator Taste Forks", forks_body),
    ]
    return doc("Merged Consensus Spec", [s for s in sections if s[0] not in drop])


GOOD_STYLE = "body{font-size:19px;background:#f4f6f8;color:#17202b}"


def page(rd, title=None, stamp=True, head="", body="", docs=BLIND + POST, style=GOOD_STYLE, doctype=True):
    """A minimal hand-written briefing that carries every word of the Markdown."""
    meta = load(rd / "round-meta.json")
    if title is None:
        title = f"Round {meta['round']:02d} | {meta['provider']} | {meta['model']} | Workspace Council Briefing"
    parts = ["<!doctype html>" if doctype else "", '<html lang="en"><head><meta charset="utf-8">',
             f"<title>{html.escape(title)}</title>", f"<style>{style}</style>" if style else "", head,
             "</head><body>"]
    if stamp:
        parts.append(f'<p id="council-author-stamp">Authored by: {meta["provider"]}, {meta["model"]}</p>')
    for name in docs:
        text = (rd / name).read_text(encoding="utf-8")
        parts.append(f"<section><h2>{name}</h2><pre>{html.escape(text)}</pre></section>")
    parts += [body, "</body></html>", ""]
    return "\n".join(parts)


class GateCase(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="council-test-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        # A space and an apostrophe, like the real arena path.
        self.arena = self.tmp / "arena root's"
        self.legacy = self.tmp / "legacy tree"
        self.make_arena()

    # -- fixtures

    def make_arena(self):
        a = self.arena
        write(self.legacy / "notes" / "plan.md", "legacy plan text\n")
        write(self.legacy / "private" / "rules.md", "public rules\n")
        write(self.legacy / "private" / "secret.md", "FILESECRET private text\n")
        write(self.legacy / "excluded-notes" / "2026" / "day.md", "FOLDERSECRET private text\n")
        write(a / "references" / "brief.md", "Synthetic storage design")
        write(a / "references" / "comparison-rubric.md", "Use evidence per axis.")
        self.config = {
            "question": {
                "axes": [{"id": n, "name": f"axis{n}"} for n in range(1, 9)],
                "brief": "references/brief.md",
                "rubric": "references/comparison-rubric.md",
                "blind_headings": ["Folder Hierarchy", "Adapter Integration", "Session Isolation",
                                   "Shared Memory", "System Healing", "Software Factory", "Migration Plan",
                                   "External Industry Research & Citations"],
                "final_headings": ["Decision Table", "Design"],
            },
            "audit_target": {
                "live": str(self.legacy),
                "snapshot": str(self.tmp / "snap"),
                "private_paths": ["private/secret.md", "excluded-notes"],
            },
            "baseline_dir": "sealed-baselines/round-01-alpha",
        }
        write(a / CONFIG, json.dumps(self.config, indent=2))
        base = a / "sealed-baselines" / "round-01-alpha"
        filler = " ".join(f"alphaword{i}" for i in range(150))
        write(base / "01-audit.md", f"# Alpha audit\n\nALPHAMECHANISM audit. {filler}\n")
        write(base / "02-design.md", f"# Alpha design\n\nALPHAMECHANISM design. {filler}\n")
        write(base / "03-briefing.html", f"<!doctype html><title>alpha</title><p>ALPHAMECHANISM {filler}</p>\n")
        write(a / "human-reports" / "01-alpha-model-one.html", f"<!doctype html><p>ALPHAMECHANISM report {filler}</p>\n")
        write(a / "operator-decisions.md",
              "# Operator Decisions\n\n| ID | Decision |\n|---|---|\n| F-1 | root is named hub |\n")
        (a / "rounds").mkdir(parents=True, exist_ok=True)

    def add_legacy_round(self, name="round-02-gamma-model-two"):
        """A finished round as the v0-1 gate left it."""
        rd = self.arena / "rounds" / name
        filler = " ".join(f"gammaword{i}" for i in range(150))
        for n in BLIND + POST:
            write(rd / n, f"# gamma {n}\n\nGAMMAMECHANISM text. {filler}\n")
        write(rd / HTML, f"<!doctype html><p>gamma GAMMAMECHANISM {filler}</p>\n")
        seal = {
            "round_dir": name,
            "sealed_at": "2026-01-01T00:00:00-06:00",
            "blind_artifacts": {
                n: {"bytes": (rd / n).stat().st_size, "sha256": sha(rd / n),
                    "mtime_iso": "2026-01-01T00:00:00-06:00"} for n in BLIND
            },
        }
        write(rd / "blind-seal.json", json.dumps(seal, indent=2))
        write(rd / "round-meta.json", json.dumps({
            "round": int(name[6:8]), "agent": name[9:],
            "initialized_at": "2026-01-01T00:00:00-06:00", "status": "BLIND_IN_PROGRESS"}, indent=2))
        write(self.arena / "human-reports" / f"{name[6:8]}-{name[9:]}.html", (rd / HTML).read_text(encoding="utf-8"))
        return rd

    # -- running the gate

    def ok(self, *args, cwd=None):
        proc = gate(*args, cwd=cwd)
        self.assertEqual(proc.returncode, 0, out(proc))
        return proc

    def bad(self, *args, cwd=None):
        proc = gate(*args, cwd=cwd)
        self.assertNotEqual(proc.returncode, 0, out(proc))
        return proc

    def init(self, author=AUTHOR):
        proc = self.ok("init", "--arena", self.arena, *author)
        line = next((l for l in proc.stdout.splitlines() if l.startswith("ROUND_INITIALIZED: ")), "")
        self.assertTrue(line, out(proc))
        return Path(line.split(": ", 1)[1])

    def write_blind(self, rd, audit=None, design=None):
        write(rd / BLIND[0], md01() if audit is None else audit)
        write(rd / BLIND[1], md02() if design is None else design)

    def sealed(self, author=AUTHOR):
        rd = self.init(author)
        self.write_blind(rd)
        self.ok("lock-blind", "--round-dir", rd)
        return rd

    def ready(self, author=AUTHOR, critique=None, merged=None, **page_args):
        rd = self.sealed(author)
        nn = rd.name[6:8]
        write(rd / POST[0], md03(nn) if critique is None else critique)
        write(rd / POST[1], md04() if merged is None else merged)
        write(rd / HTML, page(rd, **page_args))
        return rd

    def closed(self, author=AUTHOR):
        rd = self.ready(author)
        self.ok("close", "--round-dir", rd)
        return rd


CONFIG = "council-arena.json"


# ---------------------------------------------------------------- init

class InitTests(GateCase):

    def test_init_fails_without_the_arena_config(self):
        (self.arena / CONFIG).unlink()
        proc = self.bad("init", "--arena", self.arena, *AUTHOR)
        self.assertIn(CONFIG, out(proc))
        self.assertEqual(list((self.arena / "rounds").iterdir()), [])

    def test_init_records_author_and_skill_version(self):
        rd = self.init()
        self.assertEqual(rd.name, ROUND)
        meta = load(rd / "round-meta.json")
        want = {"round": 2, "provider": "Beta Labs", "model": "Model 2", "harness": "Test Harness",
                "slug": "beta-labs-model-2", "skill_version": "0.4.0", "status": "BLIND_IN_PROGRESS"}
        self.assertEqual({k: meta.get(k) for k in want}, want)
        self.assertEqual(meta.get("gate_sha256"), sha(GATE))

    def test_init_requires_provider_model_and_harness(self):
        proc = self.bad("init", "--arena", self.arena, "--maker", "Other", "--provider", "Beta Labs")
        self.assertIn("--model", out(proc))
        self.assertIn("--harness", out(proc))
        self.assertEqual(list((self.arena / "rounds").iterdir()), [])

    def test_init_moves_earlier_rounds_into_the_vault(self):
        legacy = self.add_legacy_round()
        loose = [
            self.arena / "sealed-baselines" / "round-01-alpha" / "01-audit.md",
            self.arena / "sealed-baselines" / "round-01-alpha" / "03-briefing.html",
            self.arena / "human-reports" / "01-alpha-model-one.html",
            self.arena / "operator-decisions.md",
            legacy / "04-merged-consensus-spec.md",
            legacy / HTML,
        ]
        rels = [p.relative_to(self.arena).as_posix() for p in loose]
        self.init()
        self.assertTrue((self.arena / VAULT).is_file())
        for p in loose:
            self.assertFalse(p.exists(), p)
        with zipfile.ZipFile(self.arena / VAULT) as z:
            names = set(z.namelist())
        for rel in rels:
            self.assertIn(rel, names)

    def test_vault_holds_the_original_bytes(self):
        self.add_legacy_round()
        before = {rel: state[0] for rel, state in tree_state(self.arena).items() if rel != CONFIG and not rel.startswith("references/")}
        self.init()
        with zipfile.ZipFile(self.arena / VAULT) as z:
            for rel, digest in before.items():
                self.assertEqual(hashlib.sha256(z.read(rel)).hexdigest(), digest, rel)

    def test_no_earlier_text_stays_readable_after_init(self):
        self.add_legacy_round()
        self.init()
        for p in self.arena.rglob("*"):
            if p.is_file():
                self.assertNotIn(b"MECHANISM", p.read_bytes(), p)

    def test_init_output_names_no_earlier_round(self):
        self.add_legacy_round()
        proc = self.ok("init", "--arena", self.arena, *AUTHOR)
        for word in ("alpha", "gamma", "MECHANISM"):
            self.assertNotIn(word, out(proc))

    def test_init_refuses_while_a_round_is_open(self):
        self.init()
        proc = self.bad("init", "--arena", self.arena, *OTHER)
        self.assertIn("OPEN_ROUND", out(proc))
        self.assertEqual([d.name for d in (self.arena / "rounds").iterdir()], [ROUND])

    def test_round_number_follows_earlier_rounds(self):
        self.add_legacy_round()
        self.assertEqual(self.init().name, "round-03-beta-labs-model-2")

    def test_round_number_survives_an_abandoned_round(self):
        self.add_legacy_round()
        shutil.rmtree(self.init())          # the operator removes an abandoned round
        self.assertEqual(self.init().name, "round-03-beta-labs-model-2")
        with zipfile.ZipFile(self.arena / VAULT) as z:
            self.assertIn("rounds/round-02-gamma-model-two/01-blind-audit.md", z.namelist())
        self.assertFalse((self.arena / "sealed-baselines").exists())

    def test_init_finds_the_arena_from_the_working_directory(self):
        self.ok("init", *AUTHOR, cwd=self.arena / "rounds")
        self.assertTrue((self.arena / "rounds" / ROUND / "round-meta.json").is_file())

    def test_init_prints_the_live_target_and_private_paths(self):
        proc = self.ok("init", "--arena", self.arena, *AUTHOR)
        self.assertIn(f"AUDIT_TARGET: {self.legacy} (live)", proc.stdout)
        self.assertIn("PRIVATE_PATHS: private/secret.md, excluded-notes", proc.stdout)

    def test_init_prints_the_next_command(self):
        proc = self.ok("init", "--arena", self.arena, *AUTHOR)
        self.assertRegex(proc.stdout, r"NEXT: .*lock-blind --round-dir")


# ---------------------------------------------------------------- lock-blind

class LockBlindTests(GateCase):

    def assertNotSealed(self, rd):
        self.assertFalse((rd / "blind-seal.json").exists())
        self.assertTrue((self.arena / VAULT).is_file(), "the vault must stay shut")

    def test_lock_blind_next_step_is_the_writing_then_render_then_verify(self):
        rd = self.init()
        self.write_blind(rd)
        proc = self.ok("lock-blind", "--round-dir", rd)
        step = [line for line in proc.stdout.splitlines() if line.startswith("NEXT: ")][-1]
        self.assertIn(POST[0], step)
        self.assertIn(POST[1], step)
        self.assertLess(step.index(" render "), step.index(" verify "))
        self.assertNotIn("NO_LIVE_SOURCES", proc.stdout)

    def test_lock_blind_says_which_restored_files_to_read(self):
        rd = self.init()
        self.write_blind(rd)
        proc = self.ok("lock-blind", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"(?m)^VAULT_RESTORED: 5 files\. .*READ_ALLOWED")

    def test_lock_blind_warns_when_the_round_had_no_web(self):
        rd = self.init()
        self.write_blind(rd, design=md02(urls=0, token=True))
        proc = self.ok("lock-blind", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"(?m)^WARN NO_LIVE_SOURCES: ")

    def test_a_round_without_live_sources_carries_the_warning_to_its_seal(self):
        rd = self.init()
        self.write_blind(rd, design=md02(urls=0, token=True))
        self.ok("lock-blind", "--round-dir", rd)
        write(rd / POST[0], md03(rd.name[6:8]))
        write(rd / POST[1], md04())
        write(rd / HTML, page(rd))
        for command in ("where", "verify", "close"):
            proc = self.ok(command, "--round-dir", rd)
            self.assertRegex(proc.stdout, r"(?m)^WARN NO_LIVE_SOURCES: ", command)
        self.assertTrue(any("NO_LIVE_SOURCES" in w for w in load(rd / "round-seal.json")["warnings"]))
        self.assertRegex(self.ok("status", "--arena", self.arena).stdout, r"(?m)^WARN .*NO_LIVE_SOURCES")

    def test_lock_blind_reports_missing_files(self):
        rd = self.init()
        proc = self.bad("lock-blind", "--round-dir", rd)
        self.assertIn("BLIND_CHECK_FAILED", proc.stdout)
        for name in BLIND:
            self.assertRegex(proc.stdout, rf"FAIL {name}: MISSING")
        self.assertNotSealed(rd)

    def test_lock_blind_lists_every_missing_section_at_once(self):
        rd = self.init()
        self.write_blind(rd, md01(drop=("Root-Cause Failure Modes", "What Worked Worth Keeping")),
                         md02(drop=("Shared Memory",)))
        proc = self.bad("lock-blind", "--round-dir", rd)
        self.assertIn("BLIND_CHECK_FAILED", proc.stdout)
        for missing in ("Root-Cause Failure Modes", "What Worked", "Shared Memory"):
            self.assertRegex(proc.stdout, rf"FAIL .*{missing}")
        self.assertNotSealed(rd)

    def test_a_heading_inside_a_code_fence_does_not_count(self):
        rd = self.init()
        fenced = [("Notes", ["```markdown", "## Shared Memory", "```"])]
        self.write_blind(rd, design=md02(drop=("Shared Memory",), extra=fenced))
        proc = self.bad("lock-blind", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"FAIL .*Shared Memory")

    def test_lock_blind_requires_citations(self):
        rd = self.init()
        self.write_blind(rd, design=md02(urls=0))
        proc = self.bad("lock-blind", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"FAIL 02-blind-design-spec\.md: .*WEB_ACCESS_UNAVAILABLE")
        self.assertNotSealed(rd)

    def test_lock_blind_accepts_an_honest_no_web_access_statement(self):
        rd = self.init()
        self.write_blind(rd, design=md02(urls=0, token=True))
        self.ok("lock-blind", "--round-dir", rd)
        self.assertTrue((rd / "blind-seal.json").is_file())

    def test_lock_blind_rejects_a_file_over_its_word_cap(self):
        rd = self.init()
        self.write_blind(rd, audit=md01(words=2600))
        proc = self.bad("lock-blind", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"FAIL 01-blind-audit\.md: .*words.*2500")
        self.assertNotSealed(rd)

    def test_lock_blind_rejects_a_stub(self):
        rd = self.init()
        self.write_blind(rd, audit=md01(words=20))
        proc = self.bad("lock-blind", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"FAIL 01-blind-audit\.md: .*bytes")
        self.assertNotSealed(rd)

    def test_lock_blind_seals_and_returns_earlier_rounds_unchanged(self):
        self.add_legacy_round()
        before = tree_state(self.arena)
        rd = self.init()
        self.write_blind(rd)
        proc = self.ok("lock-blind", "--round-dir", rd)
        self.assertIn("BLIND_SEAL_LOCKED", proc.stdout)
        self.assertFalse((self.arena / VAULT).exists())
        after = tree_state(self.arena)
        for rel, state in before.items():
            self.assertEqual(after.get(rel), state, rel)
        seal = load(rd / "blind-seal.json")
        for name in BLIND:
            self.assertEqual(seal["files"][name]["sha256"], sha(rd / name))
        self.assertEqual(load(rd / "round-meta.json")["status"], "SEALED_COMPARING")

    def test_lock_blind_lists_what_may_now_be_read(self):
        self.add_legacy_round()
        rd = self.init()
        self.write_blind(rd)
        proc = self.ok("lock-blind", "--round-dir", rd)
        allowed = [l.split(": ", 1)[1] for l in proc.stdout.splitlines() if l.startswith("READ_ALLOWED: ")]
        tails = {"/".join(Path(a).parts[-2:]) for a in allowed}
        want = {"round-01-alpha/01-audit.md", "round-01-alpha/02-design.md", "references/comparison-rubric.md"}
        want |= {f"round-02-gamma-model-two/{n}" for n in BLIND + POST}
        self.assertTrue(want <= tails, sorted(tails))
        self.assertTrue(any(a.endswith("operator-decisions.md") for a in allowed), allowed)
        self.assertFalse(any(a.endswith(".html") for a in allowed), allowed)
        self.assertRegex(proc.stdout, r"SKIP: .*human-reports")
        for a in allowed:
            if "references" not in Path(a).parts:
                self.assertTrue(Path(a).is_file(), a)

    def test_lock_blind_twice_keeps_the_first_seal(self):
        rd = self.sealed()
        first = (rd / "blind-seal.json").read_bytes()
        proc = self.ok("lock-blind", "--round-dir", rd)
        self.assertEqual((rd / "blind-seal.json").read_bytes(), first)
        self.assertIn("READ_ALLOWED: ", proc.stdout)

    def test_lock_blind_detects_an_edit_after_the_seal(self):
        rd = self.sealed()
        write(rd / BLIND[0], md01() + "\nOne more thought.\n")
        proc = self.bad("lock-blind", "--round-dir", rd)
        self.assertRegex(out(proc), r"TAMPER.*01-blind-audit\.md")

    def test_restore_keeps_both_copies_when_a_file_changed_meanwhile(self):
        rd = self.init()
        self.write_blind(rd)
        write(self.arena / "operator-decisions.md", "# newer decisions\n")
        proc = self.ok("lock-blind", "--round-dir", rd)
        self.assertIn("VAULT_CONFLICT", out(proc))
        self.assertEqual((self.arena / "operator-decisions.md").read_text(encoding="utf-8"), "# newer decisions\n")
        kept = self.arena / "operator-decisions.from-vault.md"
        self.assertIn("root is named hub", kept.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- where

class WhereTests(GateCase):

    def test_where_before_the_seal(self):
        self.add_legacy_round()
        rd = self.init()
        proc = self.ok("where", "--round-dir", rd)
        self.assertIn("PHASE: BLIND", proc.stdout)
        self.assertRegex(proc.stdout, r"NEXT: .*lock-blind")
        self.assertNotIn("READ_ALLOWED", proc.stdout)
        for word in ("alpha", "gamma"):
            self.assertNotIn(word, out(proc))

    def test_where_reports_present_and_missing_files(self):
        rd = self.init()
        write(rd / BLIND[0], md01())
        proc = self.ok("where", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"FILE: 01-blind-audit\.md .*words")
        self.assertRegex(proc.stdout, r"FILE: 02-blind-design-spec\.md MISSING")

    def test_where_after_the_seal(self):
        rd = self.sealed()
        proc = self.ok("where", "--round-dir", rd)
        self.assertIn("PHASE: COMPARING", proc.stdout)
        self.assertIn("READ_ALLOWED: ", proc.stdout)
        self.assertRegex(proc.stdout, r"NEXT: write .* render .* verify ")


# ---------------------------------------------------------------- verify: Markdown

class VerifyTests(GateCase):

    def failing(self, pattern, **ready_args):
        rd = self.ready(**ready_args)
        proc = self.bad("verify", "--round-dir", rd)
        self.assertRegex(proc.stdout, pattern)
        self.assertIn(f"COUNCIL_ROUND_VERIFIED: {ROUND} FAILED", proc.stdout)
        return proc

    def test_verify_passes_a_complete_round(self):
        rd = self.ready()
        proc = self.ok("verify", "--round-dir", rd)
        self.assertIn(f"COUNCIL_ROUND_VERIFIED: {ROUND} PASSED", proc.stdout)

    def test_verify_writes_nothing(self):
        rd = self.ready()
        before = tree_state(self.arena)
        self.ok("verify", "--round-dir", rd)
        self.assertEqual(tree_state(self.arena), before)

    def test_verify_fails_before_the_seal(self):
        rd = self.init()
        self.write_blind(rd)
        proc = self.bad("verify", "--round-dir", rd)
        self.assertIn("NOT_SEALED", out(proc))

    def test_verify_detects_a_blind_file_edit(self):
        rd = self.ready()
        write(rd / BLIND[1], md02() + "\nLate addition.\n")
        proc = self.bad("verify", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"TAMPER 02-blind-design-spec\.md")
        self.assertIn(f"COUNCIL_ROUND_VERIFIED: {ROUND} FAILED", proc.stdout)

    def test_verify_reports_missing_post_seal_files(self):
        rd = self.sealed()
        proc = self.bad("verify", "--round-dir", rd)
        for name in POST + (HTML,):
            self.assertRegex(proc.stdout, rf"FAIL {name}: MISSING")

    def test_verify_lists_every_failure_at_once(self):
        proc = self.failing(r"FAIL 03.*Disputed Claims", critique=md03(drop=("Disputed Claims",)),
                            merged=md04(forks=6))
        self.assertRegex(proc.stdout, r"FAIL 04.*Operator Taste Forks")

    def test_decision_table_needs_all_eight_axes(self):
        self.failing(r"FAIL 04-merged-consensus-spec\.md: .*Decision Table.*axis 8", merged=md04(axes=range(1, 8)))

    def test_decision_table_must_come_first(self):
        self.failing(r"FAIL 04.*Decision Table.*first",
                     merged=md04(lead=[("Preamble", ["Words before the decisions."])]))

    def test_decision_table_source_uses_fixed_words(self):
        self.failing(r"FAIL 04.*Source.*MINE, PRIOR, HYBRID or NEW", merged=md04(source="my own idea"))

    def test_decision_table_evidence_says_tested_or_asserted(self):
        self.failing(r"FAIL 04.*Evidence.*TESTED or ASSERTED", merged=md04(evidence="it is clearly better"))

    def test_decision_table_cells_must_not_be_empty(self):
        self.failing(r"FAIL 04.*axis 3.*Reversal test", merged=md04().replace("flip3", "-"))

    def test_verify_reports_how_many_axes_kept_the_authors_own_design(self):
        rd = self.ready(merged=md04().replace("| MINE | old8", "| PRIOR R01 | old8"))
        proc = self.ok("verify", "--round-dir", rd)
        self.assertIn("OWN_PICKS: MINE=7 PRIOR=1 HYBRID=0 NEW=0", proc.stdout)

    def test_head_to_head_needs_all_eight_axes(self):
        self.failing(r"FAIL 03.*Head-to-Head.*axis 1", critique=md03(axes=range(2, 9)))

    def test_disputed_claims_section_is_required(self):
        self.failing(r"FAIL 03.*Disputed Claims", critique=md03(drop=("Disputed Claims",)))

    def test_no_disputed_claims_sentence_is_accepted(self):
        rd = self.ready(critique=md03(claims=0))
        self.ok("verify", "--round-dir", rd)

    def test_disputed_claim_ids_carry_the_round_number(self):
        self.failing(r"FAIL 03.*D-02-", critique=md03(claim_id="X1"))

    def test_disputed_claim_result_says_tested_or_not_run(self):
        self.failing(r"FAIL 03.*D-02-1.*TESTED or NOT RUN", critique=md03().replace("TESTED: got b", "probably b"))

    def test_post_seal_verification_needs_three_checks(self):
        self.failing(r"FAIL 03.*Post-Seal Verification.*at least 3", critique=md03(checks=2))

    def test_more_than_five_forks_fail(self):
        self.failing(r"FAIL 04.*Operator Taste Forks.*6", merged=md04(forks=6))

    def test_no_open_forks_sentence_is_accepted(self):
        rd = self.ready(merged=md04(forks=0))
        self.ok("verify", "--round-dir", rd)

    def test_forks_section_without_forks_fails(self):
        self.failing(r"FAIL 04.*Operator Taste Forks", merged=md04(forks_body=["Some thoughts."]))

    def test_merged_spec_over_its_word_cap_fails(self):
        self.failing(r"FAIL 04.*words.*4000", merged=md04(words=4100))


# ---------------------------------------------------------------- verify: the HTML page

class HtmlTests(GateCase):

    def fails(self, pattern, **page_args):
        rd = self.ready(**page_args)
        proc = self.bad("verify", "--round-dir", rd)
        self.assertRegex(proc.stdout, rf"FAIL 05-human-council-briefing\.html: {pattern}")
        return proc

    def passes(self, **page_args):
        rd = self.ready(**page_args)
        return self.ok("verify", "--round-dir", rd)

    def test_external_image_fails(self):
        self.fails(r"OFFLINE.*img", body='<img src="https://cdn.example.com/a.png" alt="">')

    def test_external_stylesheet_fails(self):
        self.fails(r"OFFLINE.*link", head='<link rel="stylesheet" href="https://cdn.example.com/a.css">')

    def test_css_import_fails(self):
        self.fails(r"OFFLINE.*@import", head='<style>@import url("https://fonts.example.com/x.css");</style>')

    def test_css_url_fails(self):
        self.fails(r"OFFLINE.*url\(", head="<style>.hero{background:url(https://example.com/bg.png)}</style>")

    def test_inline_style_url_fails(self):
        self.fails(r"OFFLINE.*url\(", body='<div style="background:url(//example.com/x.png)">x</div>')

    def test_script_file_fails_even_when_local(self):
        self.fails(r"OFFLINE.*script", body='<script src="app.js"></script>')

    def test_script_network_call_fails(self):
        self.fails(r"OFFLINE.*fetch", body='<script>fetch("https://example.com/data.json")</script>')

    def test_meta_refresh_fails(self):
        self.fails(r"OFFLINE.*refresh", head='<meta http-equiv="refresh" content="0; url=https://example.com/">')

    def test_hyperlinks_svg_and_data_uris_are_allowed(self):
        self.passes(
            head='<style>.dot{background:url("data:image/svg+xml,%3Csvg/%3E")}</style>',
            body='<a href="https://example.org/source-1">source</a>'
                 '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
                 '<defs><circle id="c" r="2"/></defs><use href="#c"/>'
                 '<image href="data:image/png;base64,AAAA" width="1" height="1"/></svg>')

    def test_code_shown_as_text_is_not_a_network_call(self):
        self.passes(body='<pre><code>fetch("https://example.com") &lt;script src="x.js"&gt;</code></pre>')

    def test_json_data_block_is_not_script(self):
        self.passes(body='<script type="application/json">{"note": "fetch(x)"}</script>')

    def test_title_must_name_the_author(self):
        self.fails(r".*title.*Beta Labs", title="Round 02 | Workspace Council Briefing")

    def test_title_must_name_the_round(self):
        self.fails(r".*title.*Round 02", title="Beta Labs | Model 2 | Workspace Council Briefing")

    def test_author_stamp_is_required(self):
        self.fails(r".*council-author-stamp", stamp=False)

    def test_dropping_a_document_fails_parity(self):
        self.fails(r"PARITY", docs=BLIND + POST[1:])

    def test_missing_doctype_fails(self):
        self.fails(r".*doctype", doctype=False)

    def test_page_without_its_own_css_fails(self):
        self.fails(r".*<style>", style=None)

    def test_tiny_page_fails(self):
        rd = self.ready()
        write(rd / HTML, "<!doctype html><title>x</title><style></style>")
        proc = self.bad("verify", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"FAIL 05-human-council-briefing\.html: .*bytes")

    def test_small_text_warns_but_passes(self):
        proc = self.passes(head="<style>.note{font-size:12px}</style>")
        self.assertRegex(proc.stdout, r"WARN .*12px")

    def test_pure_black_warns_but_passes(self):
        proc = self.passes(head="<style>.x{background:#000}</style>")
        self.assertRegex(proc.stdout, r"WARN .*#000")

    def test_a_clean_page_has_no_warnings(self):
        proc = self.passes()
        self.assertNotIn("WARN", proc.stdout)
        self.assertRegex(proc.stdout, r"PARITY: 1\.000")


# ---------------------------------------------------------------- close

class CloseTests(GateCase):

    def test_close_seals_and_publishes_the_exact_bytes(self):
        rd = self.ready()
        page_sha = sha(rd / HTML)
        proc = self.ok("close", "--round-dir", rd)
        self.assertIn(f"COUNCIL_ROUND_CLOSED: {ROUND}", proc.stdout)
        seal = load(rd / "round-seal.json")
        for name in BLIND + POST + (HTML, "round-meta.json", "blind-seal.json"):
            self.assertEqual(seal["files"][name]["sha256"], sha(rd / name), name)
        self.assertEqual(sha(self.arena / "human-reports" / "02-beta-labs-model-2.html"), page_sha)
        self.assertEqual(sha(rd / HTML), page_sha)
        self.assertEqual(load(rd / "round-meta.json")["status"], "CLOSED")

    def test_close_refuses_a_round_that_fails_verify(self):
        rd = self.ready(merged=md04(forks=6))
        proc = self.bad("close", "--round-dir", rd)
        self.assertIn(f"COUNCIL_ROUND_VERIFIED: {ROUND} FAILED", proc.stdout)
        self.assertFalse((rd / "round-seal.json").exists())
        self.assertFalse((self.arena / "human-reports" / "02-beta-labs-model-2.html").exists())
        self.assertEqual(load(rd / "round-meta.json")["status"], "SEALED_COMPARING")

    def test_close_twice_changes_nothing(self):
        rd = self.closed()
        before = tree_state(self.arena)
        proc = self.ok("close", "--round-dir", rd)
        self.assertEqual(tree_state(self.arena), before)
        self.assertIn("ROUND_ALREADY_CLOSED", proc.stdout)

    def test_close_never_overwrites_a_different_published_report(self):
        rd = self.ready()
        other = write(self.arena / "human-reports" / "02-beta-labs-model-2.html", "<p>another file</p>")
        proc = self.bad("close", "--round-dir", rd)
        self.assertIn("REPORT_EXISTS", out(proc))
        self.assertEqual(other.read_text(encoding="utf-8"), "<p>another file</p>")
        self.assertFalse((rd / "round-seal.json").exists())

    def test_close_seals_the_summary_fragment_when_present(self):
        rd = self.ready()
        write(rd / "05-summary.html", "<p>summary</p>")
        self.ok("close", "--round-dir", rd)
        self.assertIn("05-summary.html", load(rd / "round-seal.json")["files"])

    def test_close_records_warnings_and_own_picks(self):
        rd = self.ready(head="<style>.note{font-size:12px}</style>")
        self.ok("close", "--round-dir", rd)
        seal = load(rd / "round-seal.json")
        self.assertEqual(seal["own_picks"], {"MINE": 8, "PRIOR": 0, "HYBRID": 0, "NEW": 0})
        self.assertTrue(any("12px" in w for w in seal["warnings"]), seal["warnings"])

    def test_verify_after_close_detects_a_changed_file(self):
        rd = self.closed()
        write(rd / POST[1], md04() + "\nQuiet edit.\n")
        proc = self.bad("verify", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"TAMPER 04-merged-consensus-spec\.md")

    def test_where_after_close(self):
        rd = self.closed()
        proc = self.ok("where", "--round-dir", rd)
        self.assertIn("PHASE: CLOSED", proc.stdout)


# ---------------------------------------------------------------- status and the baseline seal

class StatusTests(GateCase):

    def test_status_reports_each_round(self):
        self.add_legacy_round()
        rd = self.closed()
        proc = self.ok("status", "--arena", self.arena)
        self.assertRegex(proc.stdout, r"ROUND: round-02-gamma-model-two LEGACY")
        self.assertRegex(proc.stdout, rf"ROUND: {rd.name} CLOSED SEAL_OK")
        self.assertIn("COUNCIL_STATUS: OK", proc.stdout)

    def test_status_flags_an_unsealed_baseline(self):
        self.sealed()
        proc = self.ok("status", "--arena", self.arena)
        self.assertRegex(proc.stdout, r"BASELINE: .*round-01-alpha UNSEALED_BASELINE")

    def test_status_reports_tamper_after_close(self):
        rd = self.closed()
        write(rd / POST[1], md04() + "\nQuiet edit.\n")
        proc = self.bad("status", "--arena", self.arena)
        self.assertRegex(proc.stdout, rf"ROUND: {ROUND} .*TAMPER")
        self.assertRegex(proc.stdout, r"TAMPER .*04-merged-consensus-spec\.md")
        self.assertIn("COUNCIL_STATUS: PROBLEMS", proc.stdout)

    def test_status_writes_nothing(self):
        self.add_legacy_round()
        self.closed()
        before = tree_state(self.arena)
        self.ok("status", "--arena", self.arena)
        self.assertEqual(tree_state(self.arena), before)

    def test_status_during_a_blind_round_names_no_earlier_round(self):
        self.add_legacy_round()
        self.init()
        proc = self.ok("status", "--arena", self.arena)
        self.assertRegex(proc.stdout, r"VAULT: .*held")
        for word in ("alpha", "gamma"):
            self.assertNotIn(word, out(proc))

    def test_seal_baseline_then_status_detects_a_change(self):
        base = self.arena / "sealed-baselines" / "round-01-alpha"
        self.ok("seal-baseline", "--arena", self.arena)
        self.assertTrue((base / "baseline-seal.json").is_file())
        proc = self.ok("status", "--arena", self.arena)
        self.assertRegex(proc.stdout, r"BASELINE: .*round-01-alpha SEAL_OK")
        write(base / "02-design.md", "# rewritten\n")
        proc = self.bad("status", "--arena", self.arena)
        self.assertRegex(proc.stdout, r"TAMPER .*02-design\.md")

    def test_seal_baseline_never_reseals(self):
        seal = self.arena / "sealed-baselines" / "round-01-alpha" / "baseline-seal.json"
        self.ok("seal-baseline", "--arena", self.arena)
        first = seal.read_bytes()
        proc = self.bad("seal-baseline", "--arena", self.arena)
        self.assertIn("BASELINE_ALREADY_SEALED", out(proc))
        self.assertEqual(seal.read_bytes(), first)


# ---------------------------------------------------------------- rounds made by the v0-1 gate

class LegacyTests(GateCase):

    def test_verify_checks_a_legacy_round_by_its_seal(self):
        rd = self.add_legacy_round()
        proc = self.ok("verify", "--round-dir", rd)
        self.assertIn("LEGACY_ROUND", proc.stdout)
        self.assertIn("PASSED", proc.stdout)

    def test_verify_detects_tamper_in_a_legacy_round(self):
        rd = self.add_legacy_round()
        write(rd / BLIND[0], "changed\n")
        proc = self.bad("verify", "--round-dir", rd)
        self.assertRegex(proc.stdout, r"TAMPER 01-blind-audit\.md")

    def test_close_freezes_a_legacy_round_as_it_is(self):
        rd = self.add_legacy_round()
        report = self.arena / "human-reports" / "02-gamma-model-two.html"
        before = {name: sha(rd / name) for name in BLIND + POST + (HTML,)}
        report_sha = sha(report)
        self.ok("close", "--round-dir", rd)
        seal = load(rd / "round-seal.json")
        for name, digest in before.items():
            self.assertEqual(seal["files"][name]["sha256"], digest, name)
            self.assertEqual(sha(rd / name), digest, name)
        self.assertEqual(sha(report), report_sha)
        self.assertEqual(load(rd / "round-meta.json")["status"], "CLOSED")


# ---------------------------------------------------------------- one round after another

class SecondRoundTests(GateCase):

    def test_a_closed_round_is_vaulted_for_the_next_challenger(self):
        first = self.closed()
        second = self.init(OTHER)
        self.assertEqual(second.name, "round-03-delta-works-model-9")
        self.assertFalse(first.exists())
        self.assertFalse((self.arena / "human-reports").exists())
        with zipfile.ZipFile(self.arena / VAULT) as z:
            self.assertIn(f"rounds/{ROUND}/04-merged-consensus-spec.md", z.namelist())

    def test_the_next_challenger_reads_the_closed_round_after_sealing(self):
        first = self.closed()
        second = self.init(OTHER)
        self.write_blind(second)
        proc = self.ok("lock-blind", "--round-dir", second)
        for name in BLIND + POST:
            self.assertIn(f"READ_ALLOWED: {first / name}", proc.stdout)
        self.ok("verify", "--round-dir", first)


# ---------------------------------------------------------------- render

class RenderTests(GateCase):

    def drafted(self, critique=None, merged=None):
        """A sealed round with its two post-seal files and no page yet."""
        rd = self.sealed()
        write(rd / POST[0], md03(rd.name[6:8]) if critique is None else critique)
        write(rd / POST[1], md04() if merged is None else merged)
        return rd

    def render(self, rd):
        self.ok("render", "--round-dir", rd)
        return (rd / HTML).read_text(encoding="utf-8")

    def test_rendered_page_passes_verify_without_warnings(self):
        rd = self.drafted()
        proc = self.ok("render", "--round-dir", rd)
        self.assertIn("RENDERED: ", proc.stdout)
        proc = self.ok("verify", "--round-dir", rd)
        self.assertNotIn("WARN", proc.stdout)
        self.assertRegex(proc.stdout, r"PARITY: 1\.000")

    def test_render_names_the_author_in_title_and_stamp(self):
        text = self.render(self.drafted())
        self.assertIn("<title>Round 02 | Beta Labs | Model 2 | Workspace Council Briefing</title>", text)
        self.assertRegex(text, r'(?s)id="council-author-stamp".*?Authored by:.*?Beta Labs, Model 2')

    def test_render_writes_lf_line_endings(self):
        rd = self.drafted()
        self.render(rd)
        self.assertNotIn(b"\r", (rd / HTML).read_bytes())

    def test_render_is_repeatable(self):
        rd = self.drafted()
        self.render(rd)
        first = sha(rd / HTML)
        self.render(rd)
        self.assertEqual(sha(rd / HTML), first)

    def test_render_keeps_the_side_margin_on_every_wrapped_block(self):
        # A block that shares its element with the page wrapper must not reset
        # the wrapper's side padding, or its text touches the screen edge.
        text = self.render(self.drafted())
        partners = set(re.findall(r'class="([\w-]+) cb-wrap"', text))
        self.assertIn("cb-head", partners)
        for name in sorted(partners):
            for rule in re.findall(r"(?m)^\.%s\{([^}]*)\}" % re.escape(name), text):
                self.assertNotRegex(rule, r"(^|;)padding:", "." + name + " resets the wrapper padding")

    def test_render_tells_the_browser_which_theme_is_on(self):
        # Without this the scroll bars and buttons stay light on the dark theme.
        text = self.render(self.drafted())
        self.assertRegex(text, r":root\{[^}]*color-scheme:light")
        self.assertRegex(text, r"\[data-theme=dark\]\{[^}]*color-scheme:dark")

    def test_render_opens_on_the_decisions(self):
        text = self.render(self.drafted())
        self.assertLess(text.index("mech1"), text.index("ev0 ev1"))
        self.assertLess(text.index("fork0 question"), text.index("ev0 ev1"))

    def test_render_keeps_the_decisions_and_forks_under_a_summary(self):
        # A summary adds to the first tab. It must not hide the decisions and the forks.
        rd = self.drafted()
        write(rd / "05-summary.html", "<h2>At a glance</h2><p>SUMMARYMARKER in brief</p>")
        text = self.render(rd)
        first_file = text.index("ev0 ev1")
        self.assertLess(text.index("SUMMARYMARKER"), text.index("mech1"))
        self.assertLess(text.index("mech1"), first_file)
        self.assertLess(text.index("fork0 question"), first_file)

    def test_render_notes_a_round_that_had_no_live_sources(self):
        rd = self.init()
        self.write_blind(rd, design=md02(urls=0, token=True))
        self.ok("lock-blind", "--round-dir", rd)
        write(rd / POST[0], md03(rd.name[6:8]))
        write(rd / POST[1], md04())
        text = self.render(rd)
        self.assertRegex(text, r'(?s)class="cb-note".*?Research note:.*?no live web source')

    def test_render_puts_the_summary_fragment_first(self):
        rd = self.drafted()
        write(rd / "05-summary.html", "<h2>At a glance</h2><p>SUMMARYMARKER in brief</p>")
        text = self.render(rd)
        self.assertLess(text.index("SUMMARYMARKER"), text.index("ev0 ev1"))
        self.ok("verify", "--round-dir", rd)

    def test_render_rejects_a_whole_document_as_summary(self):
        rd = self.drafted()
        write(rd / "05-summary.html", "<html><body><p>x</p></body></html>")
        proc = self.bad("render", "--round-dir", rd)
        self.assertIn("05-summary.html", out(proc))
        self.assertFalse((rd / HTML).exists())

    def test_render_converts_markdown_structures(self):
        extras = "\n".join([
            "", "## Extras", "",
            "A [named link](https://example.org/x) with **bold**, *slanted* and `code`.", "",
            "> quoted line", "",
            "- item one", "- item two", "  1. nested step", "",
            "```python", "print('<b>')", "```", "",
            "Trailing line.", ""])
        text = self.render(self.drafted(merged=md04() + extras))
        for piece in ('<a href="https://example.org/x"', "<strong>bold</strong>", "<em>slanted</em>",
                      "<code>code</code>", "<blockquote>", "<li>item one", "<ol>", "<table>",
                      "print('&lt;b&gt;')", "Trailing line."):
            self.assertIn(piece, text)

    def test_render_shows_html_in_markdown_as_text(self):
        literal = "\n\nLiteral <script>fetch('https://example.com')</script> stays text.\n"
        rd = self.drafted(merged=md04() + literal)
        text = self.render(rd)
        self.assertIn("&lt;script&gt;fetch(", text)
        self.ok("verify", "--round-dir", rd)

    def test_render_never_replaces_a_hand_written_page_unasked(self):
        rd = self.ready()
        mine = sha(rd / HTML)
        proc = self.bad("render", "--round-dir", rd)
        self.assertIn("--force", out(proc))
        self.assertEqual(sha(rd / HTML), mine)
        self.ok("render", "--round-dir", rd, "--force")
        self.assertNotEqual(sha(rd / HTML), mine)

    def test_render_needs_the_seal(self):
        rd = self.init()
        self.write_blind(rd)
        proc = self.bad("render", "--round-dir", rd)
        self.assertIn("NOT_SEALED", out(proc))

    def test_render_needs_all_four_markdown_files(self):
        rd = self.sealed()
        proc = self.bad("render", "--round-dir", rd)
        self.assertIn(POST[0], out(proc))
        self.assertFalse((rd / HTML).exists())

    def test_render_refuses_a_closed_round(self):
        rd = self.closed()
        page_sha = sha(rd / HTML)
        proc = self.bad("render", "--round-dir", rd, "--force")
        self.assertIn("ROUND_CLOSED", out(proc))
        self.assertEqual(sha(rd / HTML), page_sha)


# ---------------------------------------------------------------- snapshot of the audit target

class SnapshotTests(GateCase):

    def setUp(self):
        super().setUp()
        self.snap = self.tmp / "snap"
        self.tree = self.snap / "tree"

    def test_snapshot_copies_the_tree_without_private_files(self):
        self.ok("snapshot", "--arena", self.arena)
        self.assertEqual((self.tree / "notes" / "plan.md").read_text(encoding="utf-8"), "legacy plan text\n")
        self.assertEqual((self.tree / "private" / "rules.md").read_text(encoding="utf-8"), "public rules\n")
        self.assertFalse((self.tree / "private" / "secret.md").exists())
        self.assertFalse((self.tree / "excluded-notes").exists())
        for p in self.snap.rglob("*"):
            if p.is_file():
                self.assertNotIn(b"SECRET", p.read_bytes(), p)

    def test_snapshot_records_what_it_left_out(self):
        self.ok("snapshot", "--arena", self.arena)
        manifest = load(self.snap / "snapshot-manifest.json")
        left = {entry["path"]: entry["kind"] for entry in manifest["left_out"]}
        self.assertEqual(left, {"private/secret.md": "file", "excluded-notes": "folder"})
        self.assertEqual(manifest["file_count"], 2)
        self.assertEqual(set(manifest["files"]), {"notes/plan.md", "private/rules.md"})
        self.assertRegex(manifest["snapshot_id"], r"^[0-9a-f]{64}$")

    def test_snapshot_names_nothing_inside_a_private_folder(self):
        proc = self.ok("snapshot", "--arena", self.arena)
        self.assertNotIn("day.md", out(proc))
        self.assertNotIn("day.md", (self.snap / "snapshot-manifest.json").read_text(encoding="utf-8"))

    def test_snapshot_check_passes_then_detects_changes(self):
        self.ok("snapshot", "--arena", self.arena)
        proc = self.ok("snapshot", "--arena", self.arena, "--check")
        self.assertIn("SNAPSHOT_OK", proc.stdout)
        write(self.tree / "notes" / "plan.md", "edited\n")
        write(self.tree / "notes" / "new.md", "added\n")
        (self.tree / "private" / "rules.md").unlink()
        proc = self.bad("snapshot", "--arena", self.arena, "--check")
        for name in ("notes/plan.md", "notes/new.md", "private/rules.md"):
            self.assertRegex(proc.stdout, rf"TAMPER {name}")

    def test_snapshot_copies_a_path_longer_than_260_characters(self):
        def unc(path):
            return Path("\\\\?\\" + str(path)) if os.name == "nt" else Path(path)
        rel = Path(*[f"deep-folder-name-{i:02d}-xxxxxxxxxx" for i in range(12)]) / "leaf.md"
        self.addCleanup(lambda: [shutil.rmtree(unc(root / rel.parts[0]), ignore_errors=True)
                                 for root in (self.legacy, self.tree)])
        try:
            write(unc(self.legacy / rel), "deep leaf\n")
        except OSError:
            self.skipTest("cannot create a long path here")
        self.ok("snapshot", "--arena", self.arena)
        self.assertEqual(unc(self.tree / rel).read_bytes(), b"deep leaf\n")

    def test_status_names_the_snapshot(self):
        self.assertIn("SNAPSHOT: none", self.ok("status", "--arena", self.arena).stdout)
        self.ok("snapshot", "--arena", self.arena)
        self.assertRegex(self.ok("status", "--arena", self.arena).stdout, r"SNAPSHOT: .*snap id=[0-9a-f]{12}")

    def test_snapshot_leaves_the_source_untouched(self):
        before = tree_state(self.legacy)
        self.ok("snapshot", "--arena", self.arena)
        self.assertEqual(tree_state(self.legacy), before)

    def test_snapshot_keeps_file_times(self):
        os.utime(self.legacy / "notes" / "plan.md", ns=(10 ** 18, 10 ** 18))
        self.ok("snapshot", "--arena", self.arena)
        self.assertEqual((self.tree / "notes" / "plan.md").stat().st_mtime_ns, 10 ** 18)

    def test_snapshot_refuses_a_destination_that_has_files(self):
        old = write(self.snap / "old.txt", "keep me")
        proc = self.bad("snapshot", "--arena", self.arena)
        self.assertIn("SNAPSHOT_EXISTS", out(proc))
        self.assertEqual(old.read_text(encoding="utf-8"), "keep me")
        self.assertFalse(self.tree.exists())

    def test_snapshot_stops_when_a_private_path_is_not_found(self):
        self.config["audit_target"]["private_paths"].append("jurnal")
        write(self.arena / CONFIG, json.dumps(self.config))
        proc = self.bad("snapshot", "--arena", self.arena)
        self.assertRegex(out(proc), r"PRIVATE_PATH_NOT_FOUND.*jurnal")
        self.assertFalse(self.tree.exists())

    def test_snapshot_does_not_follow_links(self):
        outside = self.tmp / "outside"
        write(outside / "far.md", "FARAWAY text\n")
        link = self.legacy / "linked"
        try:
            if os.name == "nt":
                made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
                if made.returncode != 0:
                    self.skipTest("cannot create a junction here")
            else:
                os.symlink(outside, link, target_is_directory=True)
        except OSError:
            self.skipTest("cannot create a link here")
        self.addCleanup(lambda: os.path.lexists(link) and (os.rmdir(link) if os.name == "nt" else os.unlink(link)))
        self.ok("snapshot", "--arena", self.arena)
        self.assertFalse((self.tree / "linked").exists())
        self.assertEqual([entry["path"] for entry in load(self.snap / "snapshot-manifest.json")["links"]], ["linked"])

    def test_init_points_at_the_snapshot_when_one_exists(self):
        self.ok("snapshot", "--arena", self.arena)
        proc = self.ok("init", "--arena", self.arena, *AUTHOR)
        self.assertIn(f"AUDIT_TARGET: {self.tree} (snapshot)", proc.stdout)
        target = load(self.arena / "rounds" / ROUND / "round-meta.json")["audit_target"]
        self.assertEqual(target["kind"], "snapshot")
        self.assertEqual(target["snapshot_id"], load(self.snap / "snapshot-manifest.json")["snapshot_id"])


# ---------------------------------------------------------------- restore and blindfold breaches

class RestoreTests(GateCase):

    def finish(self, rd):
        self.write_blind(rd)
        self.ok("lock-blind", "--round-dir", rd)
        write(rd / POST[0], md03(rd.name[6:8]))
        write(rd / POST[1], md04())
        write(rd / HTML, page(rd))
        return self.ok("verify", "--round-dir", rd)

    def test_restore_refuses_while_a_blind_round_is_open(self):
        self.init()
        proc = self.bad("restore", "--arena", self.arena)
        self.assertIn("BLIND_ROUND_OPEN", out(proc))
        self.assertTrue((self.arena / VAULT).is_file())

    def test_restore_after_an_abandoned_round(self):
        shutil.rmtree(self.init())
        proc = self.ok("restore", "--arena", self.arena)
        self.assertIn("VAULT_RESTORED", proc.stdout)
        self.assertFalse((self.arena / VAULT).exists())
        self.assertTrue((self.arena / "sealed-baselines" / "round-01-alpha" / "01-audit.md").is_file())

    def test_restore_without_a_vault_says_so(self):
        proc = self.ok("restore", "--arena", self.arena)
        self.assertIn("NO_VAULT", proc.stdout)

    def test_a_forced_restore_marks_the_open_round(self):
        rd = self.init()
        self.ok("restore", "--arena", self.arena, "--break-blindfold")
        self.assertFalse((self.arena / VAULT).exists())
        self.assertTrue(load(rd / "round-meta.json").get("blindfold_broken"))
        proc = self.finish(rd)
        self.assertIn("WARN BLINDFOLD_BROKEN", proc.stdout)

    def test_files_unpacked_by_hand_are_reported(self):
        rd = self.init()
        with zipfile.ZipFile(self.arena / VAULT) as z:
            z.extract("sealed-baselines/round-01-alpha/01-audit.md", self.arena)
        proc = self.finish(rd)
        self.assertRegex(proc.stdout, r"WARN BLINDFOLD_BROKEN.*01-audit\.md")

    def test_a_vault_deleted_by_hand_is_reported(self):
        rd = self.init()
        (self.arena / VAULT).unlink()
        proc = self.finish(rd)
        self.assertRegex(proc.stdout, r"WARN BLINDFOLD_BROKEN.*council-vault\.zip")

    def test_an_untouched_round_has_no_blindfold_warning(self):
        proc = self.finish(self.init())
        self.assertNotIn("BLINDFOLD_BROKEN", proc.stdout)

    def test_status_reports_a_broken_blindfold(self):
        self.init()
        self.ok("restore", "--arena", self.arena, "--break-blindfold")
        proc = self.ok("status", "--arena", self.arena)
        self.assertRegex(proc.stdout, rf"WARN {ROUND}: BLINDFOLD_BROKEN")

    def test_the_rendered_page_states_a_broken_blindfold(self):
        rd = self.init()
        self.ok("restore", "--arena", self.arena, "--break-blindfold")
        self.write_blind(rd)
        self.ok("lock-blind", "--round-dir", rd)
        write(rd / POST[0], md03(rd.name[6:8]))
        write(rd / POST[1], md04())
        self.ok("render", "--round-dir", rd)
        self.assertIn("Blindfold note", (rd / HTML).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the final pass

JUDGE = ("--maker", "Omega", "--provider", "Omega Labs", "--model", "Judge 1", "--harness", "Judge Harness")
FINAL = ("01-master-forensic-synthesis.md", "02-master-architecture-spec-v1-0.md",
         "03-council-adjudication-log.md")
FINAL_HTML = "04-master-human-blueprint.html"


def final_docs(claim_ids=("D-02-1",), axes=range(1, 9), result="TESTED: got b", spec_drop=(),
               source="PRIOR R02", applied="F-1 applied: the root is named hub."):
    synthesis = doc("Master Forensic Synthesis", [("Evidence", [para("fs", 400)])])
    decisions = table(["Axis", "Mechanism", "Source", "Replaces", "Evidence", "Reversal test"],
                      [[f"{a}. axis{a}", f"final{a}", source, f"old{a}", "TESTED: reran", f"flip{a}"]
                       for a in range(1, 9)])
    spec_sections = [("Decision Table", decisions), ("Design", [para("ms", 400)])]
    spec = doc("Master Architecture Spec", [s for s in spec_sections if s[0] not in spec_drop])
    resolved = table(["ID", "Test run", "Result", "Ruling"],
                     [[cid, "counted again", result, "R02 is right"] for cid in claim_ids]) \
        if claim_ids else ["No disputed claims were raised."]
    log = doc("Council Adjudication Log", [
        ("Scoring by Axis", table(["Axis", "Winner", "Why", "Evidence"],
                                  [[f"{a}. axis{a}", "R02", f"why{a}", "TESTED: reran"] for a in axes])),
        ("Disputed Claims Resolved", resolved),
        ("Operator Decisions Applied", [applied + " " + para("od", 300)]),
        ("Open Questions for the Operator", ["No questions remain."]),
        ("Panel", ["All fictional replies recorded."]),
        ("Panel Input That Changed a Ruling", ["No changes."]),
        ("Panel Input Rejected", ["None."]),
    ])
    return synthesis, spec, log


def synthetic_panel(folder):
    """Minimal test data for the consumer side. Integration tests use the actual review scripts."""
    meta = load(folder / "final-meta.json")
    panel = folder / "panel"
    plan = dict(architecture=True, tier="full", arbiter=meta["model"], required=4,
                authors=[{"model": a} for a in meta["author_models"]],
                seats={k: dict(model="test-" + k, maker=k, jester=False) for k in "ABCD"})
    write(panel / "plan.json", json.dumps(plan))
    write(panel / "adjudication.json", json.dumps({"verdict": "APPROVE"}))
    write(panel / "seats.md", "Test voters A B C D")
    write(panel / "report.md", "Synthetic full tier report")
    for i in (1, 2, 3):
        r = panel / f"round-{i}"
        write(r / "questions.md", "Synthetic questions")
        inputs = dict(meta["panel_inputs"])
        if i == 3:
            write(r / "reviewed-draft.md", (folder / FINAL[1]).read_text(encoding="utf-8"))
            inputs["final-blueprint/02-master-architecture-spec-v1-0.md"] = sha(r / "reviewed-draft.md")
        write(r / "start.json", json.dumps(dict(inputs=inputs, manifest_sha256="fixture")))
        ballots = {}
        for k in plan["seats"]:
            write(r / f"seat-{k}.md", "Synthetic reply")
            write(r / f"seat-{k}.json", "[]")
            ballots[k] = {"identity": "MATCH", "counted": True}
        write(r / "result.json", json.dumps(dict(round=i, manifest_before="fixture", manifest_after="fixture",
                                                    stuck="", ballots=ballots, counted_voters=4, counted_makers=4)))
    files = {k: v[0] for k, v in tree_state(panel).items()}
    receipt = dict(schema="review-council/1", architecture=True, tier="full", rounds=3, verdict="APPROVE",
                   arbiter=meta["model"], files=files)
    write(panel / "receipt.json", json.dumps(receipt))


class FinalTests(GateCase):

    def begin(self, author=JUDGE, extra=(), **doc_args):
        """One closed round (it raised claim D-02-1), then a final pass with its three files written."""
        self.closed()
        self.ok("init-final", "--arena", self.arena, *author, *extra)
        folder = self.arena / "final-blueprint"
        for name, text in zip(FINAL, final_docs(**doc_args)):
            write(folder / name, text)
        synthetic_panel(folder)
        return folder

    def final(self, command, *extra):
        return gate(command, "--final", "--arena", self.arena, *extra)

    def final_fails(self, pattern, **doc_args):
        self.begin(**doc_args)
        self.assertEqual(self.final("render").returncode, 0)
        proc = self.final("verify")
        self.assertNotEqual(proc.returncode, 0, out(proc))
        self.assertRegex(proc.stdout, pattern)
        self.assertIn("COUNCIL_FINAL_VERIFIED: FAILED", proc.stdout)

    def test_init_final_refuses_a_model_that_wrote_a_round(self):
        self.closed()
        proc = self.bad("init-final", "--arena", self.arena, *AUTHOR)
        self.assertRegex(out(proc), rf"CONFLICT_OF_INTEREST.*{ROUND}")
        self.assertFalse((self.arena / "final-blueprint").exists())

    def test_init_final_refuses_the_baseline_author(self):
        self.closed()
        proc = self.bad("init-final", "--arena", self.arena, "--maker", "Other", "--provider", "Alpha Works",
                        "--model", "Model One", "--harness", "Any")
        self.assertRegex(out(proc), r"CONFLICT_OF_INTEREST.*round-01-alpha")

    def test_a_similar_model_name_is_not_a_conflict(self):
        self.closed()
        self.ok("init-final", "--arena", self.arena, "--maker", "Other", "--provider", "Omega Labs", "--model", "Model 20",
                "--harness", "Any")

    def test_acknowledgement_cannot_turn_a_known_author_into_an_arbiter(self):
        self.closed()
        result = self.bad("init-final", "--arena", self.arena, *AUTHOR, "--conflict-acknowledged")
        self.assertIn("CONFLICT_OF_INTEREST", out(result))

    def test_init_final_accepts_an_outside_model(self):
        self.closed()
        proc = self.ok("init-final", "--arena", self.arena, *JUDGE)
        self.assertIn("FINAL_INITIALIZED: ", proc.stdout)
        meta = load(self.arena / "final-blueprint" / "final-meta.json")
        self.assertEqual((meta["provider"], meta["model"], meta["conflicts"]), ("Omega Labs", "Judge 1", []))
        self.assertIn(f"READ: {self.arena / 'rounds' / ROUND / POST[1]}", proc.stdout)
        self.assertRegex(proc.stdout, r"CLAIM: D-02-1 \| ")

    def test_init_final_warns_about_a_shared_provider(self):
        self.closed()
        proc = self.ok("init-final", "--arena", self.arena, "--maker", "Other", "--provider", "Beta Labs", "--model", "Model 7",
                       "--harness", "Any")
        self.assertRegex(proc.stdout, r"WARN .*same provider")

    def test_init_final_refuses_while_a_round_is_open(self):
        self.closed()
        self.init(OTHER)
        proc = self.bad("init-final", "--arena", self.arena, *JUDGE)
        self.assertIn("OPEN_ROUND", out(proc))

    def test_init_final_never_starts_twice(self):
        self.closed()
        self.ok("init-final", "--arena", self.arena, *JUDGE)
        proc = self.bad("init-final", "--arena", self.arena, *JUDGE)
        self.assertIn("FINAL_EXISTS", out(proc))

    def test_claims_lists_every_rounds_disputed_claims(self):
        self.closed()
        proc = self.ok("claims", "--arena", self.arena)
        self.assertRegex(proc.stdout, rf"CLAIM: D-02-1 \| {ROUND} \| disputed0")
        self.assertIn("CLAIMS: 1", proc.stdout)

    def test_final_render_verify_close(self):
        folder = self.begin()
        self.assertEqual(self.final("render").returncode, 0)
        proc = self.final("verify")
        self.assertEqual(proc.returncode, 0, out(proc))
        self.assertIn("COUNCIL_FINAL_VERIFIED: PASSED", proc.stdout)
        self.assertNotIn("WARN", proc.stdout)
        proc = self.final("close")
        self.assertEqual(proc.returncode, 0, out(proc))
        self.assertIn("COUNCIL_FINAL_CLOSED", proc.stdout)
        published = self.arena / "human-reports" / "99-final-master-blueprint--omega-labs-judge-1.html"
        self.assertEqual(sha(published), sha(folder / FINAL_HTML))
        self.assertIn(FINAL_HTML, load(folder / "final-seal.json")["files"])

    def test_final_page_names_the_arbiter(self):
        folder = self.begin()
        self.final("render")
        text = (folder / FINAL_HTML).read_text(encoding="utf-8")
        self.assertIn("<title>Final Blueprint | Omega Labs | Judge 1 | Workspace Council</title>", text)
        self.assertRegex(text, r'(?s)id="council-author-stamp".*?Authored by:.*?Omega Labs, Judge 1')
        self.assertNotIn("Conflict of interest", text)

    def test_final_render_keeps_the_decisions_under_a_summary(self):
        folder = self.begin()
        write(folder / "04-summary.html", "<h2>At a glance</h2><p>SUMMARYMARKER in brief</p>")
        self.assertEqual(self.final("render").returncode, 0)
        text = (folder / FINAL_HTML).read_text(encoding="utf-8")
        self.assertLess(text.index("SUMMARYMARKER"), text.index("final1"))
        self.assertLess(text.index("final1"), text.index("fs0 fs1"))

    def test_final_verify_needs_every_disputed_claim_resolved(self):
        self.final_fails(r"FAIL 03-council-adjudication-log\.md: .*D-02-1", claim_ids=())

    def test_final_verify_needs_a_test_result_per_claim(self):
        self.final_fails(r"FAIL 03-council-adjudication-log\.md: .*D-02-1.*TESTED or UNTESTABLE",
                         result="seems right")

    def test_final_verify_needs_scoring_for_all_eight_axes(self):
        self.final_fails(r"FAIL 03-council-adjudication-log\.md: .*Scoring by Axis.*axis 8", axes=range(1, 8))

    def test_final_spec_opens_with_the_decision_table(self):
        self.final_fails(r"FAIL 02-master-architecture-spec-v1-0\.md: .*Decision Table",
                         spec_drop=("Decision Table",))

    def test_final_page_discloses_an_acknowledged_conflict(self):
        folder = self.begin()
        # A historical acknowledged conflict still needs a visible notice when rendered.
        meta = load(folder / "final-meta.json")
        meta.update(conflicts=[ROUND], conflict_acknowledged=True)
        write(folder / "final-meta.json", json.dumps(meta))
        self.assertEqual(self.final("render").returncode, 0)
        page_path = folder / FINAL_HTML
        text = page_path.read_text(encoding="utf-8")
        self.assertIn("Conflict of interest", text)
        self.assertEqual(self.final("verify").returncode, 0)
        write(page_path, text.replace("Conflict of interest", "A note"))
        proc = self.final("verify")
        self.assertNotEqual(proc.returncode, 0)
        self.assertRegex(proc.stdout, r"FAIL 04-master-human-blueprint\.html: .*Conflict of interest")

    def test_a_command_needs_a_round_or_the_final_flag(self):
        proc = self.bad("verify")
        self.assertIn("--round-dir", out(proc))
        self.assertIn("--final", out(proc))

    def test_final_spec_sources_never_say_mine(self):
        self.final_fails(r"FAIL 02-master-architecture-spec-v1-0\.md: .*MINE", source="MINE")

    def test_final_log_requires_panel_section_even_with_panel_input(self):
        folder = self.begin()
        log = folder / FINAL[2]
        write(log, log.read_text(encoding="utf-8").replace("## Panel\n", "## Other\n"))
        self.final("render")
        self.assertIn('missing or empty section "Panel"', out(self.final("verify")))

    def test_final_log_applies_every_operator_decision(self):
        self.final_fails(r"FAIL 03-council-adjudication-log\.md: .*Operator Decisions Applied.*F-1",
                         applied="Nothing to apply.")

    def test_init_final_restores_a_leftover_vault(self):
        self.closed()
        shutil.rmtree(self.init(OTHER))
        self.ok("init-final", "--arena", self.arena, *JUDGE)
        self.assertFalse((self.arena / VAULT).exists())
        self.assertTrue((self.arena / "rounds" / ROUND / POST[1]).is_file())

    def test_init_refuses_while_the_final_pass_is_open(self):
        self.closed()
        self.ok("init-final", "--arena", self.arena, *JUDGE)
        proc = self.bad("init", "--arena", self.arena, *OTHER)
        self.assertIn("OPEN_FINAL", out(proc))
        self.assertFalse((self.arena / VAULT).exists())

    def test_a_closed_final_is_vaulted_for_the_next_challenger(self):
        folder = self.begin()
        self.final("render")
        self.assertEqual(self.final("close").returncode, 0)
        self.init(OTHER)
        self.assertFalse(folder.exists())
        self.assertFalse((self.arena / "human-reports").exists())

    def test_status_follows_the_final_blueprint(self):
        folder = self.begin()
        self.assertIn("FINAL: final-blueprint IN_PROGRESS", self.ok("status", "--arena", self.arena).stdout)
        self.final("render")
        self.final("close")
        self.assertIn("FINAL: final-blueprint CLOSED SEAL_OK", self.ok("status", "--arena", self.arena).stdout)
        write(folder / FINAL[1], "changed after the close\n")
        proc = self.bad("status", "--arena", self.arena)
        self.assertRegex(proc.stdout, rf"TAMPER final-blueprint/{FINAL[1]}")

    def test_where_final_lists_the_claims_and_the_next_step(self):
        self.begin()
        proc = self.final("where")
        self.assertEqual(proc.returncode, 0, out(proc))
        self.assertIn("PHASE: JUDGING", proc.stdout)
        self.assertRegex(proc.stdout, r"CLAIM: D-02-1 \| ")
        self.assertRegex(proc.stdout, r"NEXT: .*render --final")

    def test_a_final_pass_with_a_panel_closes_and_seals_the_panel_files(self):
        folder = self.begin()
        log = folder / FINAL[2]
        write(log, log.read_text(encoding="utf-8") + "\n".join([
            "", "## Panel", "", "| Seat | Model | Effort | How it ran | Wrote round | Rounds answered |",
            "|---|---|---|---|---|---|", "| A | Model 20 | high | subagent | none | 1 |", "",
            "## Panel Input That Changed a Ruling", "", "| Axis or claim | What changed | Seat | Evidence |",
            "|---|---|---|---|", "| 3 | PANELMARKER moved the ruling | A | TESTED: count 4 |", "",
            "## Panel Input Rejected", "", "None.", ""]))
        self.assertEqual(self.final("render").returncode, 0)
        proc = self.final("verify")
        self.assertEqual(proc.returncode, 0, out(proc))
        self.assertIn("PANELMARKER", (folder / FINAL_HTML).read_text(encoding="utf-8"))
        proc = self.final("close")
        self.assertEqual(proc.returncode, 0, out(proc))
        sealed = load(folder / "final-seal.json")["files"]
        self.assertIn("panel/seats.md", sealed)
        self.assertIn("panel/round-1/seat-A.md", sealed)
        write(folder / "panel" / "round-1" / "seat-A.md", "rewritten after the close\n")
        proc = self.bad("status", "--arena", self.arena)
        self.assertRegex(proc.stdout, r"TAMPER final-blueprint/panel/round-1/seat-A\.md")

    def test_final_close_publishes_nothing_when_verify_fails(self):
        self.begin(claim_ids=())
        self.final("render")
        proc = self.final("close")
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((self.arena / "final-blueprint" / "final-seal.json").exists())
        self.assertEqual(list((self.arena / "human-reports").glob("99-*")), [])


# ---------------------------------------------------------------- the skill's own files

import re

DOCS = ("SKILL.md", "modes/challenger.md", "modes/final-arbiter.md",
        "assets/arena/brief.md", "assets/arena/rubric.md")
TEMPLATES = ("assets/arena/AGENTS.md", "assets/arena/README.md", "assets/arena/council-arena.json",
             "assets/arena/operator-decisions.md")


def skill_text(rel):
    return (SKILL / rel).read_text(encoding="utf-8")


class SkillFilesTests(unittest.TestCase):

    def test_every_skill_file_exists(self):
        for rel in DOCS + TEMPLATES + ("scripts/council_gate.py", "scripts/render_briefing.py"):
            self.assertTrue((SKILL / rel).is_file(), rel)

    def test_name_matches_folder_and_heading(self):
        text = skill_text("SKILL.md")
        name = re.search(r"^name:\s*(\S+)\s*$", text, re.M).group(1)
        self.assertEqual(name, SKILL.name)
        self.assertRegex(text, rf"(?m)^# {re.escape(name)}\s*$")

    def test_description_says_when_to_use_and_fits(self):
        text = skill_text("SKILL.md")
        description = re.search(r'^description:\s*"?(.*?)"?\s*$', text, re.M).group(1)
        self.assertTrue(description.strip("'").startswith("Use for"), description[:40])
        self.assertLessEqual(len(description.strip("'").encode()), 200)

    def test_skill_has_the_required_sections(self):
        text = skill_text("SKILL.md")
        for heading in ("## Version History", "## Help", "### For the Operator", "### For the Agent"):
            self.assertIn(heading, text)

    def test_docs_name_only_commands_the_gate_has(self):
        known = set(re.search(r"\{([a-z,\-]+)\}", gate("--help").stdout).group(1).split(","))
        for rel in DOCS + TEMPLATES[:2]:
            for command in re.findall(r"council_gate\.py\"?\s+([a-z][a-z-]+)", skill_text(rel)):
                self.assertIn(command, known, f"{rel} names an unknown command: {command}")

    def test_docs_quote_only_tokens_the_gate_prints(self):
        source = GATE.read_text(encoding="utf-8")
        for rel in DOCS + TEMPLATES[:2]:
            for token in set(re.findall(r"`([A-Z]{3,}(?:_[A-Z]+)+)[`:]", skill_text(rel))):
                self.assertIn(token, source, f"{rel} quotes {token}, which the gate never prints")

    def test_mode_files_name_every_required_section(self):
        sys.path.insert(0, str(HERE))
        import council_gate
        challenger = skill_text("modes/challenger.md")
        for name, sections in council_gate.FIXED_HEADINGS.items():
            self.assertIn(name, challenger)
            for label, _ in sections:
                self.assertIn(label, challenger, f"challenger.md does not name the section: {label}")
        arbiter = skill_text("modes/final-arbiter.md")
        for label in (*council_gate.FINAL_FILES, council_gate.FINAL_HTML, "Decision Table", "Scoring by Axis",
                      "Disputed Claims Resolved", "Operator Decisions Applied"):
            self.assertIn(label, arbiter)

    def test_skill_docs_carry_no_arena_path_and_no_round_content(self):
        for rel in DOCS:
            text = skill_text(rel)
            self.assertNotIn("Mad Scientist", text, rel)
            self.assertNotRegex(text, r"round-0[1-9]-[a-z]", rel)

    def test_the_blindfold_rule_is_stated_the_same_way_everywhere(self):
        rule = f"do not open, list or extract `{VAULT}`"
        for rel in ("SKILL.md", "modes/challenger.md", "assets/arena/AGENTS.md"):
            self.assertIn(rule, skill_text(rel).replace("Do not", "do not"), rel)

    def test_mode_files_name_every_colour_variable_the_page_defines(self):
        # A summary fragment can only follow both themes if its author knows the names.
        sys.path.insert(0, str(HERE))
        import render_briefing
        names = re.findall(r"(--cb-[a-z0-9-]+):#", re.search(r":root\{([^}]*)\}", render_briefing.CSS).group(1))
        self.assertGreaterEqual(len(names), 8)
        for rel in ("modes/challenger.md", "modes/final-arbiter.md"):
            for name in names:
                self.assertIn(f"`{name}`", skill_text(rel), f"{rel} does not name {name}")

    def test_prompts_and_rules_agree_on_what_may_be_read_and_changed(self):
        for name in ("SKILL.md", "assets/arena/README.md", "modes/challenger.md"):
            text = skill_text(name)
            for rule in ("AUDIT_TARGET", "PRIVATE_PATHS", "read-only"):
                self.assertIn(rule, text)

    def test_a_panel_seat_gets_the_rules_a_round_gets(self):
        text = skill_text("modes/final-arbiter.md")
        for rule in ("PRIVATE_PATHS", "TESTED", "ASSERTED", "snapshot", "read-only"):
            self.assertIn(rule, text)

    def test_the_panel_step_says_how_answers_count(self):
        text = skill_text("modes/final-arbiter.md")
        for key in ("nc3-delivery-review-council-skill", "final-blueprint/panel", "three rounds",
                    "Panel Input That Changed a Ruling", "Panel Input Rejected", "Build Plan"):
            self.assertIn(key, text)
        self.assertLess(text.index("render --final"), text.index("verify --final"))

    def test_every_page_sends_a_seat_to_the_same_files(self):
        for name in ("SKILL.md", "modes/final-arbiter.md", "assets/arena/README.md", "assets/arena/AGENTS.md"):
            self.assertIn("nc3-delivery-review-council-skill", skill_text(name))
        self.assertFalse((SKILL / "modes" / "panelist.md").exists())

    def test_arena_config_template_is_complete(self):
        config = json.loads(skill_text("assets/arena/council-arena.json"))
        self.assertNotIn("audit_target", config)
        for key in ("brief", "rubric"):
            self.assertTrue((SKILL / "assets" / "arena" / config["question"][key]).is_file())
        self.assertEqual(set(config["word_caps"]), set(BLIND + POST))

    def test_decisions_template_holds_no_decision_yet(self):
        with tempfile.TemporaryDirectory() as tmp:
            arena = Path(tmp)
            write(arena / CONFIG, "{}")
            write(arena / "operator-decisions.md", skill_text("assets/arena/operator-decisions.md"))
            sys.path.insert(0, str(HERE))
            import council_gate
            self.assertEqual(council_gate.decision_ids(arena), [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
