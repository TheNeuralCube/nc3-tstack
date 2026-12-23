"""Offline delivery tests using local repositories, recorded observations and temporary profiles."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import install
SKILLS = Path(os.environ.get("NC3_TEST_SKILLS", ROOT/"skills"))
sys.path[:0] = [str(p/"scripts") for p in SKILLS.glob("nc3-delivery-*-skill")]
import outbound_check as scan
import pr_wait
import pr_body
import modernize
import delivery_gate
import takeover
import catch_up
import hub_port
import council_pack as pack
import panel
import snapshot
sys.path.append(str(ROOT / "skills/nc3-delivery-review-council-skill/scripts"))
from test_review import capabilities, vote


class Suite(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = dict(repo="example/orchard", number=12, state="OPEN", base="a"*40, head="b"*40,
                          auto_merge=False, queued=False, draft=False, unresolved=0, changes_requested=False,
                          merge_state="CLEAN", base_drift=False, checks={"ci":dict(head="b"*40,state="SUCCESS")},
                          required=["ci"], observed=40)
        self.first = dict(self.state, observed=30)
        self.repo = self.root/"repo"
        self.repo.mkdir()
        self.profile = self.root/".nc3-tstack"
        self.profile.mkdir()
        (self.profile/"private-terms.txt").write_text("fictional-canary  allow: example/safe\n",encoding="utf-8-sig")

    def git(self,*args):
        return subprocess.check_output(["git","-C",str(self.repo),"-c","user.name=Fixture","-c",
            "user.email=fixture@example.invalid","-c","commit.gpgsign=false","-c","core.hooksPath="+os.devnull,
            *args],stderr=subprocess.PIPE).decode().strip()

    def commit(self,file,text,message="fixture"):
        (self.repo/file).write_text(text,encoding="utf8")
        self.git("add","--",file)
        self.git("commit","-qm",message)
        return self.git("rev-parse","HEAD")

    def fixture(self):
        self.git("init","-q","-b","trunk")
        self.git("remote","add","origin","https://github.com/example/orchard.git")
        base=self.commit("plan.md","pump")
        self.git("switch","-qc","topic")
        head=self.commit("plan.md","two pumps")
        return dict(head=head,base=base,repo="example/orchard",branch="topic",base_branch="trunk",
                    paths=["plan.md"],open_prs=[])

    def test_private_terms_and_redaction(self):
        terms=scan.private_terms(self.root,"example/orchard")
        self.assertFalse(scan.private_terms(self.root,"example/safe"))
        hits=scan.check(json.dumps({"extra":["FICTIONAL-CANARY"]}).encode(),terms,True)
        self.assertEqual(hits[0]["field"],"$.extra[0]")
        self.assertNotIn("canary",str(hits))
        self.assertTrue(scan.check(("ghp_"+"0"*16).encode(),[]))
        self.assertTrue(scan.check(b"/home/example/test",[]))
        self.assertFalse(scan.check(b"https://example.invalid",[]))
        with self.assertRaises(ValueError):
            scan.check("abc".encode("utf-8-sig"),[])

    def test_attribution(self):
        comment="> [!NOTE]\n> 🤖 **gpt-7-astra responding on behalf of demo**\n\nEvidence."
        raw=json.dumps(dict(body="",comments=[dict(body=comment)])).encode()
        self.assertFalse(scan.check(raw,[],True,"demo"))
        self.assertTrue(scan.check(raw,[],True,"different"))
        self.assertFalse(scan.model_token_ok("gpt-7-astra-xhigh"))

    def test_both_diff_sides(self):
        f=self.fixture()
        diff=scan.git(self.repo,"diff",f["base"]+"..."+f["head"])
        for side in ("LEFT","RIGHT"):
            self.assertTrue(scan.anchor(diff,"plan.md",1,side))
            self.assertFalse(scan.anchor(diff,"missing",1,side))
            self.assertFalse(scan.anchor(diff,"plan.md",2,side))

    def test_removed_term_in_history(self):
        f=self.fixture()
        self.commit("plan.md","fictional-canary")
        head=self.commit("plan.md","clean")
        with self.assertRaisesRegex(ValueError,"Outbound hit"):
            scan.scan_push(self.repo,head,[f["base"]],["fictional-canary"])

    def test_watch_is_read_only_and_idempotent(self):
        self.assertEqual(pr_wait.readiness(self.first,self.state)[0],"READY")
        failed=dict(self.state,unresolved=1)
        prior=pr_wait.event(failed,failed,"writer","babysit",{})
        self.assertEqual(prior["action"],"INSPECT_ONCE")
        self.assertEqual(pr_wait.event(failed,failed,"writer","babysit",prior)["action"],"REPORT")
        with self.assertRaises(ValueError):
            pr_wait.event(failed,failed,"different","babysit",prior)
        self.assertEqual(pr_wait.event(failed,failed,"writer","watch",{})["action"],"REPORT")

    def test_stale_queue_missing_and_timeout(self):
        for field,value in [("base_drift",True),("auto_merge",True),("draft",True),("queued",True),
                            ("changes_requested",True),("merge_state","BEHIND")]:
            self.assertEqual(pr_wait.readiness(self.first,dict(self.state,**{field:value}))[0],"BLOCKED")
        self.assertEqual(pr_wait.readiness(self.first,dict(self.state,head="c"*40))[0],"PENDING")
        self.assertEqual(pr_wait.readiness(self.first,dict(self.state,checks={}))[0],"PENDING")
        self.assertEqual(pr_wait.readiness(self.first,dict(self.state,checks={},minutes_since_push=30))[0],"BLOCKED")

    def test_title_and_attribution(self):
        valid=b"Explain pumps\n## Verification\nReplay passed\nCreated with gpt-7-astra in Codex."
        self.assertTrue(pr_body.validate(b"Topic",valid,[]))
        for bad in (b"Fixes TASK-8\n"+valid,valid+b"\nGenerated by Codex",b"No evidence"):
            with self.assertRaises(ValueError):
                pr_body.validate(b"Topic",bad,[])

    def test_redirected_push_is_held(self):
        f=self.fixture()
        self.git("remote","set-url","--push","origin","https://github.com/example/different.git")
        with self.assertRaisesRegex(ValueError,"redirected"):
            pr_body.prepare(self.repo,f,[])

    def test_description_boundaries(self):
        original=b"Body\r\n\r\nCreated with Codex.\r\n"
        first=pr_body.splice(original,b"Old",[])
        self.assertTrue(first.startswith(b"Body\r\n\r\n<!-- review-council -->\r\n"))
        self.assertTrue(first.endswith(b"\r\nCreated with Codex.\r\n"))
        self.assertEqual(pr_body.splice(first,b"New",[]),first.replace(b"Old",b"New"))
        for bad in (first+first, b"~~~\n"+first+b"~~~", b"<!-- /review-council -->", b"~~~\n"):
            with self.assertRaises(ValueError):
                pr_body.splice(bad,b"Test",[])
        for block in (b"Fixes #12",b"private-phrase",b"<!-- review-council -->"):
            with self.assertRaises(ValueError):
                pr_body.splice(first,block,["private-phrase"])

    def test_ignored_tree_is_one_pending_entry(self):
        self.fixture()
        self.commit(".gitignore","cache/\n")
        cache = self.repo / "cache"
        cache.mkdir()
        for i in range(15):
            (cache / str(i)).write_bytes(b"example")
        self.assertEqual(modernize.receipt(self.repo)["ignored"], ["cache/"])

    def test_pinned_base_behind_branch_tip(self):
        self.fixture()
        self.git("switch", "-q", "trunk")
        base = self.commit("pinned.txt", "include")
        self.commit("later.txt", "omit")
        self.git("switch", "-q", "topic")
        tip = self.git("rev-parse", "HEAD")
        for version in ("default", "0"):
            with self.subTest(protocol=version):
                settings = {} if version == "default" else {
                    "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "protocol.version", "GIT_CONFIG_VALUE_0": version}
                with patch.dict(os.environ, settings):
                    out = self.root / version
                    proof = modernize.rehearse(self.repo, base, out, "merge", True)
                self.assertEqual((proof["state"], proof["base"], proof["rollback"]), ("REVIEW", base, tip))
                self.assertTrue((out / "candidate/pinned.txt").is_file())
                self.assertFalse((out / "candidate/later.txt").exists())
                self.assertEqual(self.git("rev-parse", "HEAD"), tip)

    def test_remote_tracking_only_base_and_detached_topic(self):
        self.fixture()
        self.git("switch","-q","trunk")
        base=self.commit("remote-only.md","remote")
        self.git("update-ref","refs/remotes/origin/trunk",base)
        self.git("switch","-q","--detach","topic")
        self.git("branch","-f","trunk","trunk^")
        tip=self.commit("detached.md","local")
        proof=modernize.rehearse(self.repo,"origin/trunk",self.root/"candidate","merge",True)
        self.assertEqual((proof["state"],proof["base"],proof["rollback"]),("REVIEW",base,tip))
        self.assertEqual(self.git("rev-parse","HEAD"),tip)

    def test_protection_state_and_thread_count(self):
        for change in (dict(merge_state="BLOCKED"),dict(unresolved=False)):
            with self.subTest(change=change):
                row=dict(self.state,**change)
                self.assertEqual(pr_wait.readiness(dict(row,observed=30),row)[0],"BLOCKED")

    def test_replacement_after_claim_without_branch(self):
        src=dict(self.state,author="demo",authors=["demo"],open_items=["A"],complete=True,other_writer=False)
        run=takeover.claim(self.root/"claims",src,"owner")
        fresh=self.root/"fresh.json"
        fresh.write_text(json.dumps(dict(src,branch="topic",refs_complete=True,local_branches=[],
                                         remote_branches=[],open_pr_branches=[])))
        raw=subprocess.check_output([sys.executable,"-B",takeover.__file__,"replacement","--source",fresh,
                                     "--run",run,"--slug","pump","--owner","owner"])
        self.assertEqual(json.loads(raw)["branch"],"takeover/12-pump")
        claimed=takeover.claim(self.root/"other",dict(src,branch="original"),"owner")
        with self.assertRaisesRegex(ValueError,"Source changed"):
            takeover.recheck(json.loads(claimed.read_bytes()),dict(src,branch="changed"),"owner")

    def test_other_issue_closures_require_authority(self):
        valid=b"Topic\n## Verification\nReplay passed\nCreated with Codex."
        for line in (b"Fixes: #12",b"Closes example/orchard#12"):
            with self.subTest(line=line), self.assertRaisesRegex(ValueError,"closure"):
                pr_body.validate(line,valid,[])
            with self.subTest(line=line), self.assertRaisesRegex(ValueError,"issue state"):
                pr_body.splice(valid,line,[])

    def test_non_ascii_inline_anchor(self):
        f=self.fixture()
        path="space d'été.txt"
        head=self.commit(path,"new example\n")
        self.git("config","diff.mnemonicPrefix","true")
        diff=scan.review_diff(self.repo,f["base"],head)
        self.assertTrue(scan.anchor(diff,path,1,"RIGHT"))

    def test_protection_and_workflow_evidence(self):
        def state(row):
            return pr_wait.readiness(dict(row,observed=30),row)[0]
        no_ci=dict(self.state,required=[],checks={})
        self.assertEqual(state(no_ci),"BLOCKED")
        known=dict(no_ci,policy="none",workflows=[])
        self.assertEqual(state(known),"READY")
        missing=dict(known,workflows=["build"],minutes_since_push=6)
        self.assertEqual(state(missing),"PENDING")
        self.assertEqual(pr_wait.deadline(missing,["waiting for workflow build"]),280)
        self.assertEqual(state(dict(missing,minutes_since_push=10)),"READY")
        pinned=dict(self.state,bindings={"ci":{"app_id":17}})
        self.assertEqual(state(pinned),"BLOCKED")
        self.assertEqual(state(dict(pinned,checks={"ci":dict(self.state["checks"]["ci"],app_id=17)})),"READY")
        checks=dict(self.state["checks"],extra=dict(head=self.state["head"],state="FAILURE",isRequired=True))
        self.assertEqual(state(dict(self.state,checks=checks)),"BLOCKED")
        self.assertEqual(state(dict(self.state,review_requests=["demo"])),"PENDING")

    def test_json_duplicate_and_private_key(self):
        with self.assertRaises(ValueError):
            scan.check(b'{"a":1,"a":2}',[],True)
        hit=scan.check(b'{"secretword":"ok"}',["secretword"],True)
        self.assertTrue(hit)
        self.assertNotIn("secretword",str(hit))

    def test_target_and_scope(self):
        f=self.fixture()
        self.assertEqual(pr_body.prepare(self.repo,f,[])["action"],"DRAFT")
        pr=dict(f,head_owner="example",number=12)
        self.assertEqual(pr_body.prepare(self.repo,dict(f,open_prs=[pr]),[])["existing"],12)
        for change in (dict(paths=[]),dict(head=f["base"]),dict(repo="other/target"),dict(head_owner="fork")):
            with self.assertRaises(ValueError):
                pr_body.prepare(self.repo,dict(f,**change),[])
        self.git("add","-N","plan.md")
        (self.repo/"new.md").write_text("unrelated")
        self.git("add","new.md")
        with self.assertRaisesRegex(ValueError,"scope"):
            pr_body.prepare(self.repo,f,[])

    def test_rehearsals_preserve_source(self):
        f=self.fixture()
        self.git("switch","-q","trunk")
        base=self.commit("different.md","updated")
        self.git("switch","-q","topic")
        before=modernize.receipt(self.repo)
        for mode in ("merge","rebase"):
            result=modernize.rehearse(self.repo,base,self.root/mode,mode,mode=="merge")
            self.assertEqual(result["state"],"REVIEW")
            self.assertEqual(result["rollback"],f["head"])
            self.assertEqual(before,modernize.receipt(self.repo))
        with self.assertRaises(ValueError):
            modernize.rehearse(self.repo,base,self.root/"hold","rebase",True)

    def test_hidden_lane_changes(self):
        f=self.fixture()
        self.git("update-index","--assume-unchanged","plan.md")
        (self.repo/"plan.md").write_text("local edit")
        with self.assertRaisesRegex(ValueError,"hidden"):
            modernize.rehearse(self.repo,f["base"],self.root/"out","merge",True)

    def test_delivery_stop_and_stale_proof(self):
        row=dict(head=self.state["head"],base=self.state["base"],passed=True)
        run=dict(self.state,command="full stop",cancelled=False,direct=True,owner=True,delegated=False,
                 proof=row,review=row,filing=row,reads=[self.first,self.state])
        self.assertEqual(delivery_gate.advance(run),"BLOCKED")
        for field in ("proof","review","filing"):
            self.assertEqual(delivery_gate.advance(dict(run,**{field:dict(row,head="c"*40)})),"BLOCKED")
        self.assertEqual(delivery_gate.advance(dict(run,delegated=True)),"BLOCKED")
        self.assertEqual(delivery_gate.advance(dict(run,cancelled=True)),"STOPPED")

    def test_loop_to_filing_and_readiness(self):
        target=self.fixture()
        draft=pr_body.prepare(self.repo,target,[])
        row=dict(head=draft["head"],base=draft["base"],passed=True)
        snap=self.root/"snap"
        data=snapshot.take(self.repo,snap,row["base"])
        folder=self.root/"loop"
        plan=panel.initialize(folder,capabilities(),tier="loop",authors=["gpt-6.2-sol"],arbiter="gpt-6.2-sol")
        question=self.root/"question.md"
        question.write_text("Verify pump redundancy.")
        vote(panel.prepare(folder,snap,question),plan,data["manifest_sha256"])
        panel.seal_round(folder)
        panel.finish(folder,dict(verdict="APPROVE",arbiter="gpt-6.2-sol",evidence="Fixture proof"))
        latest=dict(self.state,head=row["head"],base=row["base"],checks={"ci":dict(head=row["head"],state="SUCCESS")})
        review=dict(row,manifest_sha256=data["manifest_sha256"])
        run=dict(latest,command="full send",cancelled=False,direct=True,owner=True,delegated=False,
                 proof=row,review=review,filing=dict(row,repo=target["repo"],number=12),
                 reads=[dict(latest,observed=30),latest])
        self.assertEqual(delivery_gate.advance(run,self.repo,folder),"READY")
        self.assertEqual(delivery_gate.advance(dict(run,worker=True),self.repo,folder),"FILED")
        self.assertEqual(delivery_gate.advance(dict(run,filing=row),self.repo,folder),"BLOCKED")
        self.assertEqual(delivery_gate.advance(dict(run,review=row,filing=None),self.repo,folder),"BLOCKED")
        out = self.root/"update"
        original=b"Summary\r\nCreated with Codex.\r\n"
        req=dict(target,body_sha256=scan.digest(original))
        proposal=pr_body.update(self.repo,req,folder/"review/manifest.json",original,b"Verified.",[],out)
        self.assertEqual(proposal["action"],"REVIEW_UPDATE")
        self.assertEqual((out/"original.md").read_bytes(),original)
        with self.assertRaisesRegex(ValueError,"changed"):
            pr_body.update(self.repo,req,folder/"review/manifest.json",original+b"!",b"Test",[],out)
        sources=pack.plan(folder,"runs",[])
        pack.build(sources,self.root/"reading")
        self.assertEqual(pack.verify(self.root/"reading")["uploaded"],False)
        self.assertEqual(delivery_gate.advance(dict(run,review=row),self.repo,folder),"BLOCKED")
        (folder/"review/verdict.json").write_text("{}")
        self.assertEqual(delivery_gate.advance(run,self.repo,folder),"BLOCKED")

    def test_single_owner_and_credit(self):
        src=dict(self.state,author="demo",authors=["demo","coauthor"],open_items=["A"],complete=True,other_writer=False)
        folder=self.root/"claims"
        path=takeover.claim(folder,src,"first")
        with self.assertRaises(FileExistsError):
            takeover.claim(folder,src,"second")
        saved=json.loads(path.read_bytes())
        result=takeover.recheck(saved,dict(src,open_items=["B"]),"first")
        self.assertEqual(result["open_items"],["A","B"])
        self.assertEqual(result["authors"],src["authors"])
        self.assertFalse(result["original_close"])
        with self.assertRaises(ValueError):
            takeover.recheck(saved,dict(src,head="f"*40),"first")

    def test_named_close_requires_current_owned_target(self):
        target=dict(repo="example/orchard",number=12,id="fixture",head="a"*40)
        current=dict(target,fresh=True,author="example",kind="pr",factory=False,state="OPEN",
                     queued=False,auto_merge=False)
        record=dict(target=target,current=current,action="close-pr",direct=True,cancelled=False)
        self.assertFalse(modernize.close_plan(record,"example")["external_actions"])
        for changes in (dict(author="other"),dict(head="b"*40),dict(queued=True),dict(factory=True)):
            with self.assertRaises(ValueError):
                modernize.close_plan(dict(record,current=dict(current,**changes)),"example")
        issue=dict(current,kind="issue",complete=True,references=[])
        record.update(action="close-issue",current=issue)
        self.assertEqual(modernize.close_plan(record,"example","issue")["reason"],"NOT_PLANNED")
        record["by"]=dict(current,state="MERGED",number=19)
        self.assertEqual(modernize.close_plan(record,"example","issue")["reason"],"COMPLETED")
        issue["references"].append(dict(state="OPEN"))
        with self.assertRaises(ValueError):
            modernize.close_plan(record,"example","issue")

    def test_replacement_avoids_existing_names(self):
        src=dict(self.state,author="demo",authors=["demo"],open_items=["A"],complete=True,other_writer=False,
                 refs_complete=True,branch="takeover/12-pump",local_branches=["takeover/12-pump-2"],
                 remote_branches=["takeover/12-pump-3"],open_pr_branches=["takeover/12-pump-4"])
        self.assertEqual(takeover.replacement(src,"pump")["branch"],"takeover/12-pump-5")
        with self.assertRaises(ValueError):
            takeover.replacement(dict(src,refs_complete=False),"pump")

    def test_resume_needs_every_condition(self):
        record=dict(fresh=True,state="CLOSED",evidence=["receipt"],drop_requested=True,t3=True,owned=True,
                    all_pages=True,linked=["MERGED"],completed=True,has_lane=False)
        self.assertTrue(catch_up.assess(record)["settle_eligible"])
        for k in ("t3","owned","all_pages","completed","fresh","drop_requested"):
            self.assertFalse(catch_up.assess(dict(record,**{k:False}))["settle_eligible"])
        self.assertFalse(catch_up.assess(dict(record,linked=["OPEN"]))["settle_eligible"])
        self.assertEqual(catch_up.assess({})["remote_actions"],[])

    def test_closed_work_with_changed_lane_is_held(self):
        source=self.fixture()
        record=dict(fresh=True,state="MERGED",evidence=["receipt"],drop_requested=True,t3=True,owned=True,
                    all_pages=True,linked=["MERGED"],completed=True,has_lane=True,lane_head=source["head"])
        self.assertTrue(catch_up.assess(record,self.repo)["settle_eligible"])
        self.assertFalse(catch_up.assess(dict(record,lane_head=source["base"]),self.repo)["settle_eligible"])
        (self.repo/".git"/"MERGE_HEAD").write_text(source["base"])
        self.assertFalse(catch_up.assess(record,self.repo)["settle_eligible"])

    def test_port_pin_and_limits(self):
        with patch.dict(os.environ,NC3_PORT_ROOT=str(self.root)):
            p=self.repo/"SKILL.md"
            p.write_bytes(b"description: 'test'\r\n")
            result=hub_port.inspect_component(self.repo,"skill",True)
            p.write_bytes(b"description: 'test'\n")
            self.assertEqual(result["src"],hub_port.inspect_component(self.repo,"skill",True)["src"])
            status=hub_port.inspect_component(self.repo,"skill",True)
            self.assertEqual(status["static"],"FAIL")
            meta=dict(import_id="example",row="X1",sources={"SKILL.md":status["files"]["SKILL.md"]["sha256"]})
            (self.repo/"hub_port.json").write_text(json.dumps(meta))
            checked=hub_port.inspect_component(self.repo,"skill",True)
            self.assertEqual((checked["static"],checked["run"],checked["admission"]),("PASS","held",False))
            (self.repo/"blocked.skill").touch()
            with self.assertRaises(hub_port.Refused):
                hub_port.inspect_component(self.repo,"skill",False)
            with self.assertRaises(hub_port.Refused):
                hub_port.authorized(self.root.parent)

    def test_pack_includes_opted_in_opinions_and_checks_vault(self):
        out = self.root / "nested" / "reading"
        pack.build({"R-test-FINAL.md": b"Result", "R-test-OPINION.md": b"Opinion"}, out)
        guide = (out / "START-HERE.html").read_text(encoding="utf8")
        self.assertIn("Select R-test-FINAL.md, R-test-OPINION.md", guide)
        (self.root / "council-vault.zip").touch()
        with self.assertRaisesRegex(ValueError, "Open arena"):
            pack.select(self.root / "final-blueprint", "arena", False)

    def test_delivery_intent(self):
        from select_skill import delivery_job
        self.assertEqual(delivery_job('File a PR for the documentation update'), "file-pr")
        self.assertEqual(delivery_job('Draft a PR comment: "do not merge"'), "leaving-pr-comments")
        self.assertIsNone(delivery_job("Council pack status"))
        self.assertIsNone(delivery_job("Do not draft a PR comment"))

    def test_ratification_pack_keeps_return_opinions_opt_in(self):
        root = self.root / "panel"
        root.mkdir()
        files = {"report.md": b"review-council: APPROVE tier=full\nPump recovered"}
        for n in range(1, 5):
            (root / f"round-{n}").mkdir()
            files[f"round-{n}/seat-A.md"] = f"Pump opinion {n}".encode()
        for name, data in files.items():
            (root / name).write_bytes(data)
        receipt = dict(schema="review-council/2", architecture=True, tier="full", rounds=4,
                       verdict="APPROVE", files={k: scan.digest(v) for k, v in files.items()})
        (root / "receipt.json").write_text(json.dumps(receipt))
        self.assertEqual(set(pack.plan(root, "runs", [])), {"R-panel-FINAL.md"})
        opinions = pack.plan(root, "runs", [], opinions=True)["R-panel-OPINION.md"]
        self.assertIn(b"Pump opinion 4", opinions)
        (root / "round-4/seat-A.md").write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "drift"):
            pack.plan(root, "runs", [], opinions=True)

    def test_pack_refresh_and_drift(self):
        root=self.root/"run"
        root.mkdir()
        def source(text):
            raw=("review-council: CHANGES tier=panel\n"+text).encode()
            (root/"report.md").write_bytes(raw)
            (root/"receipt.json").write_text(json.dumps(dict(schema="review-council/1",verdict="CHANGES",
                    files={"report.md":scan.digest(raw)})))
            return pack.plan(root,"runs",[])
        old=self.root/"v1"
        new=self.root/"v2"
        pack.build(source("orchard"),old)
        pack.build(source("revised"),new,old)
        self.assertEqual(set(pack.verify(new)["delta"].values()),{"REPLACE"})
        guide=(new/"START-HERE.html").read_text(encoding="utf8")
        self.assertEqual(guide.count("<article>"),9)
        self.assertEqual(len(list((new/"prompts").glob("*.txt"))),8)
        self.assertEqual(pack.read(new/"manifest.json")["sources"][0]["role"],"FINAL")
        self.assertTrue((new/"upload-sources/R-run-FINAL.md").is_file())
        (new/"START-HERE.html").write_text("changed")
        with self.assertRaises(ValueError):
            pack.verify(new)
        with self.assertRaises(ValueError):
            source("ghp_"+"0"*18)

    def test_closed_panel_and_arena(self):
        unit=self.root/"pass-02-example"
        unit.mkdir()
        for name in ("02-spec","03-build-plan","01-audit","04-adjudication-log","arbiter-tests"):
            (unit/(name+".md")).write_text("fixture")
        ledger=self.root/"ledger.md"
        ledger.write_text("| 2 | OPEN |")
        with self.assertRaises(ValueError):
            pack.plan(unit,"panel",[])
        ledger.write_text("| 2 | CLOSED |")
        self.assertEqual(len(pack.plan(unit,"panel",[])),2)
        files={}
        for name in ("01-master-forensic-synthesis.md","02-master-architecture-spec-v1-0.md",
                     "03-council-adjudication-log.md","04-master-human-blueprint.html"):
            raw=b"<p>visible</p><script>omitted</script>" if name.endswith(".html") else b"evidence"
            (self.repo/name).write_bytes(raw)
            files[name]=dict(bytes=len(raw),sha256=scan.digest(raw))
        (self.repo/"final-seal.json").write_text(json.dumps(dict(files=files,closed_at="fixture")))
        data=pack.plan(self.repo,"arena",[])
        self.assertNotIn(b"omitted",data["A-BLUEPRINT-FINAL.md"])
        (self.root/"rounds"/"r001").mkdir(parents=True)
        with self.assertRaisesRegex(ValueError,"Unsealed"):
            pack.plan(self.repo,"arena",[])
        ledger.write_text("| 2 | NOT CLOSED |")
        with self.assertRaises(ValueError):
            pack.plan(unit,"panel",[])

    def test_operator_pack_is_excluded_on_workers(self):
        for username, user in (("w-build", "operator"), ("operator", "W-build")):
            with self.subTest(username=username), patch.dict(os.environ, USERNAME=username, USER=user):
                with self.assertRaisesRegex(ValueError, "Worker accounts"):
                    install.select("operator")
            with self.subTest(user=user), patch.dict(os.environ, USERNAME=username, USER=user):
                with patch.object(sys, "argv", ["pack", "verify", str(self.root)]):
                    with self.assertRaisesRegex(ValueError, "Operator only"):
                        pack.main()

    def test_export_status_checks_each_file(self):
        with patch.dict(os.environ, NC3_PORT_ROOT=str(self.root)):
            (self.repo/"proof").write_bytes(b"evidence")
            manifest=dict(files={"proof":scan.digest(b"evidence")}, verified="yes", holds=[], run="example")
            (self.repo/"manifest.json").write_text(json.dumps(manifest))
            self.assertEqual(hub_port.port_status(self.repo)["verified"],"yes")
            (self.repo/"unlisted").touch()
            with self.assertRaises(hub_port.Refused):
                hub_port.port_status(self.repo)
            (self.repo/"unlisted").unlink()
            (self.repo/"proof").write_bytes(b"drift")
            with self.assertRaises(hub_port.Refused):
                hub_port.port_status(self.repo)

    def test_install_profiles_and_restore(self):
        self.addCleanup(install.select,"councils")
        for profile,count in (("suite",10),("operator",11)):
            install.select(profile)
            version,files=install.payload()
            self.assertEqual(len(files),count)
            self.assertEqual("nc3-delivery-council-pack-skill" in files,profile=="operator")
            pin=install.manifest(version,files)["pin"]
            home=self.root/profile
            with contextlib.redirect_stdout(io.StringIO()):
                install.configure_operator(home,"fixture",{"login":"fixture"})
                install.install(home,pin)
                install.retire(home)
                install.restore(home,pin)
                self.assertEqual(install.check(home)["pin"],pin)
                install.retire(home)

    def test_installed_help(self):
        for d in SKILLS.glob("nc3-delivery-*-skill"):
            if "council-skill" in d.name:
                continue
            for path in (d/"scripts").glob("*.py"):
                result=subprocess.run([sys.executable,"-I","-B",str(path),"--help"],capture_output=True)
                self.assertEqual(result.returncode,0,result.stderr)


if __name__ == "__main__":
    unittest.main()
