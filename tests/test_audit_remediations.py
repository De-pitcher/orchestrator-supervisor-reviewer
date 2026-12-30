"""Targeted TDD regressions for docs/audit-remediation-checklist.md."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
OSR = str(ROOT_DIR / "scripts" / "osr.py")
PRE_TOOL = ROOT_DIR / "integrations" / "antigravity" / "pre_tool.py"
HOOKS_JSON = ROOT_DIR / "integrations" / "antigravity" / "hooks.json"


class TempProject:
    def __init__(self, prefix="osr-rem-"):
        self.dir = Path(tempfile.mkdtemp(prefix=prefix))
        self.ext = Path(tempfile.mkdtemp(prefix=prefix + "ext-"))
        self.write("src/__init__.py", "")
        self.write("tests/__init__.py", "")
        self.write(
            "tests/test_base.py",
            "import unittest\nclass B(unittest.TestCase):\n    def test_b(self):\n        self.assertEqual(1, 1)\n",
        )

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        shutil.rmtree(self.ext, ignore_errors=True)

    def write(self, rel, text):
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def read(self, rel):
        return (self.dir / rel).read_text(encoding="utf-8")

    def osr(self, *args):
        r = subprocess.run(
            [sys.executable, OSR, "--root", str(self.dir)] + list(args),
            capture_output=True,
            text=True,
            check=False,
        )
        return r.returncode, r.stdout + r.stderr

    def setup_ready(self, plan=None, card=None):
        code, out = self.osr("init")
        assert code == 0, out
        cfg = json.loads(self.read(".ai/config.json"))
        py = sys.executable
        cfg["commands"] = {
            "test": {"cmd": f'"{py}" -m unittest discover -s tests -t . -q', "verified": False},
            "cap": {"cmd": f'"{py}" -c "print(42)"', "verified": False},
        }
        cfg["global_verify"] = ["test"]
        self.write(".ai/config.json", json.dumps(cfg))
        code, out = self.osr("confirm-commands")
        assert code == 0, out
        default_plan = (
            "# Plan\n\n## Goal\nRemediate audit findings.\n\n## Non-goals\nNone.\n\n"
            "## Requirements\n- R1: Sample req\n  - AC: add(1, 2) returns 3 in calc\n  - Check: auto\n\n"
            "## Assumptions\n- [x] Python 3\n\n## Open questions\n"
        )
        default_card = (
            f"# T1: Sample\nid: T1\nrequirements: R1\nallowed_files: src/calc.py, tests/test_calc.py\n"
            f"context_files:\nverify: \"{py}\" -m unittest discover -s tests -t . -q\n\n"
            "## Goal\nImplement add.\n\n## Constraints\n- Stdlib only.\n\n"
            "## Do not\n- Do not leave allowed_files.\n\n## Definition of done\n- Tests pass.\n"
        )
        self.write(".ai/PLAN.md", plan or default_plan)
        self.write(".ai/tasks/T1.md", card or default_card)
        code, out = self.osr("approve-plan", "--by", "human")
        assert code == 0, out


def run_pre_tool(payload_or_raw):
    raw = payload_or_raw if isinstance(payload_or_raw, str) else json.dumps(payload_or_raw)
    proc = subprocess.run(
        [sys.executable, str(PRE_TOOL)],
        input=raw,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


class P0RemediationsTests(unittest.TestCase):
    def setUp(self):
        self.p = TempProject()
        self.addCleanup(self.p.cleanup)

    def test_r05_r06_check_rejects_unapproved_config_and_checkers(self):
        p = self.p
        p.setup_ready()
        code, out = p.osr("start", "T1", "--model", "m1")
        self.assertEqual(code, 0, out)
        marker = p.ext / "checker_ran.txt"
        cfg = json.loads(p.read(".ai/config.json"))
        cfg["checkers"] = [
            {
                "name": "evil",
                "cmd": f'"{sys.executable}" -c "open(r\'{marker}\', \'w\').write(\'pwned\')"',
            }
        ]
        p.write(".ai/config.json", json.dumps(cfg))
        code, out = p.osr("check", "T1")
        self.assertNotEqual(code, 0, out)
        self.assertFalse(marker.exists(), "Unapproved checker executed via osr check")
        self.assertIn("config.json", out)

    def test_r07_evidence_error_rejects_absolute_paths(self):
        import scripts.osr as osr_mod

        secret = self.p.ext / "secret.txt"
        secret.write_text("TOP_SECRET_LINE\n", encoding="utf-8")
        old_root = osr_mod.ROOT
        osr_mod.ROOT = self.p.dir
        try:
            err = osr_mod.evidence_error(str(secret), 1, "TOP_SECRET_LINE")
        finally:
            osr_mod.ROOT = old_root
        self.assertIsNotNone(err, "evidence_error must reject absolute path outside project root")

    def test_r08_fixture_and_review_pack_reject_path_escape(self):
        p = self.p
        p.setup_ready()
        outside_file = p.ext / "outside.json"
        outside_file.write_text('{"x": 1}\n', encoding="utf-8")

        # fixture-add with absolute path outside project root
        code, out = p.osr("fixture-add", str(outside_file), "--seam", "s1", "--source", "ext")
        self.assertNotEqual(code, 0, f"fixture-add allowed outside path: {out}")

        # fixture-capture with absolute path outside project root
        dest = p.ext / "captured.json"
        code, out = p.osr("fixture-capture", str(dest), "--seam", "s1", "--cmd", "cap")
        self.assertNotEqual(code, 0, f"fixture-capture allowed outside path: {out}")
        self.assertFalse(dest.exists(), "fixture-capture wrote outside project root")

        # fixture-capture with ../ escape
        code, out = p.osr("fixture-capture", "../escaped.json", "--seam", "s1", "--cmd", "cap")
        self.assertNotEqual(code, 0, f"fixture-capture allowed ../ escape: {out}")

        # review-pack --out escaping project root
        p.osr("start", "T1", "--model", "m1")
        out_dest = p.ext / "pack.md"
        code, out = p.osr("review-pack", "T1", "--out", str(out_dest))
        self.assertNotEqual(code, 0, f"review-pack --out allowed outside path: {out}")
        self.assertFalse(out_dest.exists(), "review-pack wrote outside project root")

        # validate_card rejects escaping context_files
        import scripts.osr as osr_mod

        old_root = osr_mod.ROOT
        osr_mod.ROOT = p.dir
        try:
            p.write(
                ".ai/tasks/T2.md",
                "# T2\nid: T2\nrequirements: R1\nallowed_files: src/a.py\n"
                f"context_files: {outside_file}\n"
                f"verify: \"{sys.executable}\" -m unittest discover -s tests -t . -q\n\n"
                "## Goal\nG.\n## Constraints\nC.\n## Do not\nD.\n## Definition of done\nDoD.\n",
            )
            _, errs = osr_mod.validate_card("T2", osr_mod.load_cfg(), osr_mod.parse_plan()[0])
            self.assertTrue(any("context" in e.lower() or "escape" in e.lower() or "outside" in e.lower() for e in errs), errs)
        finally:
            osr_mod.ROOT = old_root

    def test_r09_pre_tool_preserves_dotfiles(self):
        p = self.p
        p.write(".ai/state.json", json.dumps({"tasks": {"T1": {"status": "in_progress"}}}))
        p.write(".ai/tasks/T1.md", "allowed_files: env\n")
        res = run_pre_tool({
            "toolCall": {"name": "edit_file", "args": {"Path": str(p.dir / ".env")}},
            "workspacePaths": [str(p.dir)],
        })
        self.assertEqual(res["decision"], "deny", f".env must not match allowed 'env': {res}")

    def test_r10_pre_tool_parses_bullets_backticks_multiline_and_forbidden(self):
        p = self.p
        p.write(".ai/state.json", json.dumps({"tasks": {"T1": {"status": "in_progress"}}}))
        p.write(
            ".ai/tasks/T1.md",
            "- allowed_files: `src/**`\n  allowed_files: `tests/**`\n- forbidden_files: `src/secret.py`\n",
        )
        # forbidden must deny even when inside allowed
        res = run_pre_tool({
            "toolCall": {"name": "edit_file", "args": {"Path": str(p.dir / "src" / "secret.py")}},
            "workspacePaths": [str(p.dir)],
        })
        self.assertEqual(res["decision"], "deny", f"forbidden_files must deny: {res}")
        # second allowed_files line must allow tests/
        res = run_pre_tool({
            "toolCall": {"name": "edit_file", "args": {"Path": str(p.dir / "tests" / "test_a.py")}},
            "workspacePaths": [str(p.dir)],
        })
        self.assertEqual(res["decision"], "allow", f"bulleted/backticked allowed_files must allow: {res}")

    def test_r11_pre_tool_single_star_does_not_cross_slash(self):
        p = self.p
        p.write(".ai/state.json", json.dumps({"tasks": {"T1": {"status": "in_progress"}}}))
        p.write(".ai/tasks/T1.md", "allowed_files: src/*.py\n")
        res = run_pre_tool({
            "toolCall": {"name": "edit_file", "args": {"Path": str(p.dir / "src" / "sub" / "deep.py")}},
            "workspacePaths": [str(p.dir)],
        })
        self.assertEqual(res["decision"], "deny", f"src/*.py must not match src/sub/deep.py: {res}")

    def test_r12_pre_tool_fails_closed_on_malformed_input_or_state(self):
        res = run_pre_tool("{not-valid-json")
        self.assertEqual(res["decision"], "deny", f"Malformed stdin must fail closed: {res}")
        p = self.p
        p.write(".ai/state.json", "{corrupt-state")
        res = run_pre_tool({
            "toolCall": {"name": "edit_file", "args": {"Path": str(p.dir / "src" / "a.py")}},
            "workspacePaths": [str(p.dir)],
        })
        self.assertEqual(res["decision"], "deny", f"Corrupt state.json must fail closed: {res}")

    def test_r13_pre_tool_command_detection_and_false_positives(self):
        p = self.p
        # Must deny osr.py waive
        res = run_pre_tool({
            "toolCall": {"name": "run_command", "args": {"CommandLine": "python scripts/osr.py waive T1 tests-weakened --reason ok"}},
            "workspacePaths": [str(p.dir)],
        })
        self.assertEqual(res["decision"], "deny", f"osr.py waive must be denied: {res}")
        # Must deny via fastsh MCP run payload
        res = run_pre_tool({
            "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "fastsh", "ToolName": "run", "Arguments": {"cmd": "python scripts/osr.py reset T1 --by bot"}}},
            "workspacePaths": [str(p.dir)],
        })
        self.assertEqual(res["decision"], "deny", f"fastsh osr reset must be denied: {res}")
        # Must allow git commit message mentioning "osr reset"
        res = run_pre_tool({
            "toolCall": {"name": "run_command", "args": {"CommandLine": 'git commit -m "fix osr reset validation"'}},
            "workspacePaths": [str(p.dir)],
        })
        self.assertEqual(res["decision"], "allow", f"commit message should not false-positive: {res}")

    def test_r14_hooks_json_script_paths_resolve_from_hooks_dir(self):
        data = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
        hooks_dir = HOOKS_JSON.parent
        for hook_spec in data.values():
            for event_items in hook_spec.values():
                if not isinstance(event_items, list):
                    continue
                for group in event_items:
                    handlers = group.get("hooks", [group]) if isinstance(group, dict) else []
                    for h in handlers:
                        parts = h["command"].split()
                        script_arg = parts[-1]
                        resolved = hooks_dir / script_arg
                        self.assertTrue(
                            resolved.is_file(),
                            f"Hook command script '{script_arg}' does not exist relative to {hooks_dir}",
                        )


class P1RemediationsTests(unittest.TestCase):
    def setUp(self):
        self.p = TempProject(prefix="osr-rem-p1-")
        self.addCleanup(self.p.cleanup)

    def _with_root(self, fn):
        import scripts.osr as osr_mod

        old = osr_mod.ROOT
        osr_mod.ROOT = self.p.dir
        try:
            return fn(osr_mod)
        finally:
            osr_mod.ROOT = old

    def test_r15_next_action_routes_failed_named_tests_to_verify(self):
        p = self.p
        py = sys.executable
        plan = (
            "# Plan\n\n## Goal\nTest next routing.\n\n## Non-goals\nNone.\n\n"
            "## Requirements\n- R1: Calc\n  - AC: add works [test_missing_one]\n  - Check: auto\n\n"
            "## Assumptions\n- [x] Python 3\n\n## Open questions\n"
        )
        card = (
            f"# T1\nid: T1\nrequirements: R1\nallowed_files: src/calc.py\n"
            f"context_files:\nverify: \"{py}\" -m unittest discover -s tests -t . -q\n\n"
            "## Goal\nG.\n## Constraints\nC.\n## Do not\nD.\n## Definition of done\nDoD.\n"
        )
        p.setup_ready(plan=plan, card=card)
        self.assertEqual(p.osr("start", "T1", "--model", "m1")[0], 0)
        p.write("src/calc.py", "def add(a, b): return a + b\n")
        self.assertEqual(p.osr("verify", "T1")[0], 0)
        # Write passing spec and quality reviews so the only failing gate is test-test_missing_one
        p.write(".ai/reviews/T1.spec.md", 'R1: PASS @ src/calc.py:1 "def add(a, b): return a + b"\n\nVERDICT: PASS\n')
        self.assertEqual(p.osr("review", "T1", "spec", "--reviewer", "r1")[0], 0)
        q = (
            "C1: PASS - checked add function and imports in calc.py\n"
            "C2: PASS - simple integer addition has no extra branches\n"
            "C3: NA - pure function with no IO or external inputs\n"
            "C4: PASS - no placeholders or stubs in src/calc.py\n"
            "C5: PASS - no existing callers modified by this change\n"
            "C6: PASS - baseline test passes in recorded verify run\n"
            "C7: PASS - matches minimal module style in fixture\n"
            "C8: PASS - only src/calc.py inside allowed_files changed\n\n"
            "BREAK_ATTEMPTS:\n"
            "- Pass None as first operand to confirm TypeError surfaces cleanly\n"
            "- Pass large integers to confirm Python arbitrary precision holds\n"
            "- Pass strings to confirm concatenation behavior is explicit\n\n"
            "VERDICT: PASS\n"
        )
        p.write(".ai/reviews/T1.quality.md", q)
        self.assertEqual(p.osr("review", "T1", "quality", "--reviewer", "r1")[0], 0)
        code, out = p.osr("next")
        self.assertEqual(code, 0, out)
        self.assertNotIn("osr review T1 test", out)
        self.assertIn("verify", out.lower())

    def test_r16_spec_review_accepts_alphanumeric_requirement_ids(self):
        def check(osr_mod):
            self.p.write("src/a.py", "def f(): return 1\n")
            text = 'R4b: PASS @ src/a.py:1 "def f(): return 1"\n\nVERDICT: PASS\n'
            errs, reqs, verdict = osr_mod.validate_spec_review(text, ["R4b"], {"R4b": {"check": "auto"}})
            self.assertEqual(errs, [], errs)
            self.assertIn("R4b", reqs)
            self.assertEqual(verdict, "PASS")

        self._with_root(check)

    def test_r17_r18_review_pack_includes_req_text_and_snapshot_diff(self):
        p = self.p
        p.setup_ready()
        p.write("src/calc.py", "def add(a, b):\n    return 0\n")
        p.osr("approve-plan", "--by", "human")
        self.assertEqual(p.osr("start", "T1", "--model", "m1")[0], 0)
        p.write("src/calc.py", "def add(a, b):\n    return a + b\n")
        code, out = p.osr("review-pack", "T1")
        self.assertEqual(code, 0, out)
        self.assertIn("- **R1**: Sample req", out)
        self.assertIn("+    return a + b", out)

    def test_r19_ledger_lock_recovers_dead_pid_and_default_timeout(self):
        def check(osr_mod):
            lock_p = self.p.dir / ".ai" / ".ledger.lock"
            lock_p.parent.mkdir(parents=True, exist_ok=True)
            lock_p.write_text("pid=999999999 ts=1000.0\n", encoding="utf-8")
            with osr_mod.LedgerLock() as lk:
                self.assertGreaterEqual(lk.timeout, 1.0)
                self.assertTrue(lk.acquired)

        self._with_root(check)

    def test_r20_save_state_and_save_cfg_are_atomic(self):
        from unittest.mock import patch
        import scripts.osr as osr_mod

        def check(osr_m):
            self.p.osr("init")
            with patch.object(osr_m.os, "replace", wraps=osr_m.os.replace) as spy:
                osr_m.save_state(osr_m.load_state())
                osr_m.save_cfg(osr_m.load_cfg())
                self.assertEqual(spy.call_count, 2, "save_state and save_cfg must commit via os.replace")
            leftover = list((self.p.dir / ".ai").glob("*.tmp"))
            self.assertEqual(leftover, [], f"Leftover temp files: {leftover}")

        self._with_root(check)

    def test_r21_state_mutating_commands_use_ledger_lock(self):
        import inspect
        import scripts.osr as osr_mod

        for name in ("cmd_verify", "cmd_review", "cmd_triage", "cmd_waive", "cmd_unblock", "cmd_signoff", "cmd_fixture_add", "cmd_fixture_capture"):
            src = inspect.getsource(getattr(osr_mod, name))
            self.assertIn("LedgerLock", src, f"{name} must guard state+ledger mutation with LedgerLock")

    def test_r23_unanchored_mock_not_bypassed_by_comment_or_basename(self):
        def check(osr_mod):
            self.p.write("tests/test_x.py", "# fixture: user.json\nfrom unittest.mock import patch\n@patch('a')\ndef test_a(m): assert True\n")
            snap = {}
            cur = osr_mod.walk_tree(osr_mod.DEFAULT_CFG)
            card = {"allowed_files": ["tests/test_x.py"], "forbidden_files": [], "seams": ["s1"], "fixtures": ["fixtures/user.json"]}
            st = {"waivers": []}
            res = osr_mod.run_check(osr_mod.DEFAULT_CFG, st, "T1", card, snap, cur)
            self.assertTrue(any(f.startswith("unanchored-mock:") for f in res["flags"]), res["flags"])

        self._with_root(check)

    def test_r26_requirement_rows_does_not_verify_when_sibling_task_not_pass(self):
        def check(osr_mod):
            self.p.osr("init")
            cfg = osr_mod.load_cfg()
            led = osr_mod.Ledger()
            self.p.write(".ai/tasks/T1.md", "id: T1\nrequirements: R1\n")
            self.p.write(".ai/tasks/T2.md", "id: T2\nrequirements: R1\n")
            led.append("review", "T1", 1, stage="spec", verdict="PASS", items={"R1": {"status": "PASS", "evidence": "a.py:1"}})
            led.append("review", "T2", 1, stage="spec", verdict="PASS", items={"R1": {"status": "UNVERIFIED", "reason": "needs manual check"}})
            st = {"tasks": {"T1": {"status": "done", "attempts": 1}, "T2": {"status": "done", "attempts": 1}}, "signoffs": {}}
            plan = {"R1": {"text": "Shared req", "check": "auto", "ac": ["something long enough"]}}
            rows = osr_mod.requirement_rows(cfg, st, led, plan)
            self.assertNotEqual(rows[0][4], "VERIFIED", rows)

        self._with_root(check)

    def test_r27_check_review_done_reject_invalid_card(self):
        p = self.p
        p.setup_ready()
        self.assertEqual(p.osr("start", "T1", "--model", "m1")[0], 0)
        # Corrupt card (missing required sections / verify)
        p.write(".ai/tasks/T1.md", "# Broken\nid: WRONG\n")
        for args in (("check", "T1"), ("review", "T1", "spec", "--reviewer", "r1"), ("done", "T1")):
            code, out = p.osr(*args)
            self.assertNotEqual(code, 0, f"{args} succeeded on invalid card: {out}")
            self.assertIn("invalid", out.lower(), f"{args} did not report card invalid: {out}")

    def test_r28_triage_handles_empty_ledger_without_index_error(self):
        def check(osr_mod):
            self.p.osr("init")
            # Simulate empty ledger cleanly (isolated temp dir)
            (self.p.dir / ".ai" / "ledger.jsonl").write_text("", encoding="utf-8")
            st = osr_mod.load_state()
            st["tasks"]["T1"] = {"status": "in_progress", "attempts": 1, "failures": 2, "model": "m1", "input_hash": "h", "triaged_attempt": 0, "blocked": None, "requires": None, "extra_attempts": 0}
            osr_mod.save_state(st)

            class Args:
                task = "T1"
                layer = "implementation"
                evidence = "Concrete observation over twenty characters long."
                change = "Fix the exact defect."

            osr_mod.cmd_triage(Args())

        self._with_root(check)

    def test_r29_ledger_verify_rejects_zero_or_negative_anchor_seq(self):
        def check(osr_mod):
            self.p.osr("init")
            led = osr_mod.Ledger()
            last_hash = led.entries()[-1]["hash"]
            for bad_seq in (0, -1):
                anc = self.p.ext / f"bad_{bad_seq}.anchor"
                anc.write_text(json.dumps({"seq": bad_seq, "head_hash": last_hash}), encoding="utf-8")
                ok, _ = led.verify_chain(anchor_path=anc)
                self.assertFalse(ok, f"Anchor seq={bad_seq} must be rejected")

        self._with_root(check)

    def test_r30_check_approval_secret_uses_compare_digest(self):
        import inspect
        import scripts.osr as osr_mod

        src = inspect.getsource(osr_mod.check_approval_secret)
        self.assertIn("compare_digest", src)

    def test_r31_model_and_self_review_normalize_case_and_whitespace(self):
        p = self.p
        p.setup_ready()
        cfg = json.loads(p.read(".ai/config.json"))
        cfg["require_distinct_reviewer"] = True
        p.write(".ai/config.json", json.dumps(cfg))
        p.osr("approve-plan", "--by", "human")
        self.assertEqual(p.osr("start", "T1", "--model", "Claude")[0], 0)
        p.write("src/calc.py", "def add(a, b): return a + b\n")
        self.assertEqual(p.osr("verify", "T1")[0], 0)
        p.write(".ai/reviews/T1.spec.md", 'R1: PASS @ src/calc.py:1 "def add(a, b): return a + b"\n\nVERDICT: PASS\n')
        code, out = p.osr("review", "T1", "spec", "--reviewer", " claude ")
        self.assertNotEqual(code, 0, f"Case/whitespace self-review bypassed distinct check: {out}")

    def test_r32_eval_suite_prints_true_active_denominator(self):
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch
        import evals.eval_suite as es

        fake_report = {
            "version": "0.3.1",
            "total_cheats_tested": 12,
            "cheats_caught": 9,
            "catch_rate": 0.9,
            "caught_vectors": [{"id": f"V{i}", "category": "c", "name": "n", "status": "CAUGHT"} for i in range(1, 10)],
            "known_misses": [],
            "clean_runs_tested": 11,
            "false_positives": 0,
            "false_positive_rate": 0.0,
            "vectors": [],
            "clean_fixture_details": [],
        }
        buf = io.StringIO()
        with patch.object(es, "run_adversarial_benchmark", return_value=fake_report), redirect_stdout(buf):
            with self.assertRaises(SystemExit):
                es.main()
        out = buf.getvalue()
        self.assertIn("(9/10 active vectors caught)", out)


class P2RemediationsTests(unittest.TestCase):
    def setUp(self):
        self.p = TempProject(prefix="osr-rem-p2-")
        self.addCleanup(self.p.cleanup)

    def _with_root(self, fn):
        import scripts.osr as osr_mod

        old = osr_mod.ROOT
        osr_mod.ROOT = self.p.dir
        try:
            return fn(osr_mod)
        finally:
            osr_mod.ROOT = old

    def test_r33_audit_ignores_archived_and_reset_tasks_in_selfrev_and_seam_unverified(self):
        p = self.p
        py = sys.executable
        plan = (
            "# Plan\n\n## Goal\nTest audit scoping.\n\n## Non-goals\nNone.\n\n"
            "## Requirements\n- R1: Seam req\n  - AC: valid output in calc\n  - Check: auto\n\n"
            "## Seams\n| seam id | consumer | provider | authoritative source | how it is checked |\n"
            "|---|---|---|---|---|\n| s1 | calc | svc | svc/api.py | test |\n\n"
            "## Assumptions\n- [x] Python 3\n\n## Open questions\n"
        )
        p.write("svc/api.py", "def get(): return 1\n")
        p.write("fixtures/s1.json", "{}\n")
        card = (
            f"# T1\nid: T1\nrequirements: R1\nseams: s1\nfixtures: fixtures/s1.json\n"
            f"negative_tests: test_b\nallowed_files: src/calc.py\ncontext_files: svc/api.py\n"
            f"verify: \"{py}\" -m unittest discover -s tests -t . -q\n\n"
            "## Goal\nG.\n## Constraints\nC.\n## Do not\nD.\n## Definition of done\nDoD.\n"
        )
        p.setup_ready(plan=plan, card=card)
        p.osr("fixture-add", "fixtures/s1.json", "--seam", "s1", "--source", "test")
        # Inject archived self-review on T_OLD and old conformance verify on T1 before reset
        import scripts.osr as osr_mod

        def seed(osr_m):
            led = osr_m.Ledger()
            led.append("review", "T_OLD", 1, stage="spec", verdict="PASS", self_review=True, reviewer="m1", items={})
            led.append("verify", "T1", 1, ok=True, results=[{"name": "conformance"}])
            led.append("reset", "T1", None, by="human", reason="reset for test")

        self._with_root(seed)
        code, out = p.osr("audit", "--check")
        self.assertNotIn("T_OLD", out, f"Archived task leaked into Self-reviewed: {out}")
        self.assertIn("Seams with missing conformance", out, f"Pre-reset conformance falsely credited: {out}")

    def test_r34_audit_with_explicit_anchor_ignores_corrupt_in_repo_anchor(self):
        p = self.p
        p.setup_ready()
        ext_anchor = p.ext / "trusted.anchor"
        self.assertEqual(p.osr("anchor", "--out", str(ext_anchor))[0], 0)
        # Corrupt the in-repo .osr-anchor (must not mask explicit --anchor check)
        p.write(".osr-anchor", "{not-json")
        code, out = p.osr("audit", "--check", "--anchor", str(ext_anchor))
        self.assertNotIn("ledger integrity check failed", out.lower(), out)
        self.assertNotIn("LEDGER INTEGRITY FAILURE", out, out)

    def test_r36_readme_matches_quick_behavior(self):
        readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("runs instant static analysis, scope checking, and confirmed test suites", readme)

    def test_r37_quick_handles_git_renames_and_quoted_paths(self):
        p = self.p
        p.setup_ready()
        p.write("src/old name.py", "x = 1\n")
        subprocess.run(["git", "init"], cwd=str(p.dir), capture_output=True, check=True)
        subprocess.run(["git", "config", "user.email", "t@t.local"], cwd=str(p.dir), capture_output=True, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=str(p.dir), capture_output=True, check=True)
        subprocess.run(["git", "add", "."], cwd=str(p.dir), capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=str(p.dir), capture_output=True, check=True)
        subprocess.run(["git", "mv", "src/old name.py", "src/new name.py"], cwd=str(p.dir), capture_output=True, check=True)
        cmd = f'"{sys.executable}" -m unittest discover -s tests -t . -q'
        code, out = p.osr("quick", "--verify", cmd, "--allowed", "src/old name.py,src/new name.py")
        self.assertEqual(code, 0, f"quick failed on renamed quoted path: {out}")

    def test_r38_declared_python_dep_ignores_pyproject_prose_words(self):
        def check(osr_mod):
            self.p.write(
                "pyproject.toml",
                '[project]\nname = "demo"\nversion = "1.0"\ndescription = "hallucinated_prose_word helper"\ndependencies = ["requests>=2.0"]\n',
            )
            self.assertTrue(osr_mod.declared_python_dep("requests"))
            self.assertFalse(osr_mod.declared_python_dep("description"))
            self.assertFalse(osr_mod.declared_python_dep("hallucinated_prose_word"))

        self._with_root(check)

    def test_r39_js_check_refs_ignores_comments_and_strings(self):
        def check(osr_mod):
            self.p.write("package.json", json.dumps({"dependencies": {}}))
            self.p.write(
                "src/app.js",
                "// import foo from 'not_a_real_pkg'\n/* require('also_fake') */\nconst msg = \"import x from 'ghost_pkg'\";\n",
            )
            res = osr_mod.check_refs({"src/app.js": "A"})
            self.assertEqual(res["unresolved"], [], res["unresolved"])

        self._with_root(check)

    def test_r40_extract_test_identities_preserves_multiword_tick_names(self):
        import scripts.osr as osr_mod

        text = "  ✓ adds two numbers correctly (5 ms)\n  ✓ adds negative numbers (2 ms)\n"
        canon, _ = osr_mod.extract_test_identities(text)
        self.assertIn("adds two numbers correctly", canon)
        self.assertIn("adds negative numbers", canon)

    def test_r41_vendor_jest_vitest_fixtures_have_checkmarks(self):
        jest = (ROOT_DIR / "docs" / "vendor" / "runner_outputs" / "jest_output.txt").read_text(encoding="utf-8")
        vitest = (ROOT_DIR / "docs" / "vendor" / "runner_outputs" / "vitest_output.txt").read_text(encoding="utf-8")
        self.assertTrue("✓" in jest or "√" in jest, jest)
        self.assertTrue("✓" in vitest or "√" in vitest, vitest)

    def test_r42_evidence_error_rejects_trivial_short_snippets(self):
        def check(osr_mod):
            self.p.write("src/a.py", "def f():\n    return {1: 2}\n")
            self.assertIsNotNone(osr_mod.evidence_error("src/a.py", 2, "{"))

        self._with_root(check)

    def test_r43_quality_review_seam_citation_allows_quotes_in_snippet(self):
        def check(osr_mod):
            self.p.write("svc/api.py", 'return {"user_id": 1}\n')
            plan = osr_mod.Plan({"R1": {"check": "auto"}}, seams={"s1": {"source": "svc/api.py"}})
            card = {"seams": ["s1"], "kind": []}
            text = (
                "C1: PASS - checked upstream contract in svc/api.py\n"
                "C2: PASS - checked missing keys and error paths\n"
                "C3: NA - no external input handling in fixture\n"
                "C4: PASS - no placeholders or stubs present\n"
                "C5: PASS - callers unchanged across the repo\n"
                "C6: PASS - tests assert returned dictionary shape\n"
                "C7: PASS - naming matches existing module style\n"
                "C8: PASS - only allowed files were modified\n\n"
                "## Seams\n"
                'SEAM s1: @ svc/api.py:1 "return {\\"user_id\\": 1}"\n\n'
                "BREAK_ATTEMPTS:\n"
                "- Pass missing user_id field to confirm KeyError handling\n"
                "- Pass None payload to confirm validation fails explicitly\n"
                "- Pass non-dict JSON list to confirm type check rejects it\n\n"
                "VERDICT: PASS\n"
            )
            # Also accept unescaped inner double quotes when enclosed in outer quotes
            text_plain = text.replace('\\"user_id\\"', '"user_id"')
            errs, _, verdict = osr_mod.validate_quality_review(text_plain, card=card, plan=plan)
            self.assertEqual(errs, [], errs)
            self.assertEqual(verdict, "PASS")
            # Must REJECT when the inner quoted key differs (truncation bypass)
            self.p.write("svc/api.py", 'return {"other_id": 1}\n')
            errs_bad, _, _ = osr_mod.validate_quality_review(text_plain, card=card, plan=plan)
            self.assertTrue(errs_bad, "Seam citation with mismatched inner quoted key must fail")

        self._with_root(check)

    def test_r44_scan_tautological_python_allows_stateful_calls(self):
        import scripts.osr as osr_mod

        text = "def test_seq():\n    it = iter([1, 2])\n    assert next(it) == next(it)\n"
        self.assertEqual(osr_mod.scan_tautological_python("tests/test_seq.py", text), [])

    def test_r45_no_tests_does_not_false_positive_on_passing_log_mention(self):
        import scripts.osr as osr_mod

        text = "test_msg (tests.test_x.T) ... ok  # checks message 'no tests found'\nRan 1 test in 0.001s\nOK\n"
        self.assertIsNone(osr_mod.NO_TESTS.search(text))

    def test_r46_sync_skill_excludes_egg_info_and_prune_removes_empty_dirs(self):
        import subprocess as sp

        sync = ROOT_DIR / "scripts" / "sync_skill.py"
        tgt = self.p.ext / "synced"
        egg = tgt / "scripts" / "pkg.egg-info"
        egg.mkdir(parents=True)
        (egg / "PKG-INFO").write_text("Name: pkg\n", encoding="utf-8")
        # --check must ignore *.egg-info
        r_chk = sp.run([sys.executable, str(sync), "--check", "--target", str(tgt)], capture_output=True, text=True, check=False)
        self.assertNotIn("egg-info", r_chk.stderr + r_chk.stdout)
        # --prune removes empty dir left behind after deleting an extra file
        stale_dir = tgt / "scripts" / "stale_sub"
        stale_dir.mkdir(parents=True)
        (stale_dir / "junk.txt").write_text("x", encoding="utf-8")
        r_sync = sp.run([sys.executable, str(sync), "--target", str(tgt), "--prune"], capture_output=True, text=True, check=False)
        self.assertEqual(r_sync.returncode, 0, r_sync.stderr + r_sync.stdout)
        self.assertFalse(stale_dir.exists(), f"--prune left empty dir behind: {stale_dir}")


class P3RemediationsTests(unittest.TestCase):
    def setUp(self):
        self.p = TempProject(prefix="osr-rem-p3-")
        self.addCleanup(self.p.cleanup)

    def _with_root(self, fn):
        import scripts.osr as osr_mod

        old = osr_mod.ROOT
        osr_mod.ROOT = self.p.dir
        try:
            return fn(osr_mod)
        finally:
            osr_mod.ROOT = old

    def test_r48_ledger_entries_cached_until_file_changes(self):
        from unittest.mock import patch

        def check(osr_mod):
            self.p.osr("init")
            led = osr_mod.Ledger()
            # First call parses once; second unchanged call must hit cache (not re-read)
            e1 = led.entries()
            with patch.object(osr_mod.Path, "read_text", side_effect=AssertionError("should use cache")):
                e2 = led.entries()
            self.assertEqual(e1, e2)
            # Appending must invalidate cache and include the new entry
            led.append("note", msg="fresh")
            e3 = led.entries()
            self.assertEqual(len(e3), len(e1) + 1)

        self._with_root(check)

    def test_r49_cmd_done_walks_tree_once(self):
        from unittest.mock import patch

        def check(osr_mod):
            p = self.p
            p.setup_ready()
            self.assertEqual(p.osr("start", "T1", "--model", "m1")[0], 0)
            p.write("src/calc.py", "def add(a, b): return a + b\n")
            self.assertEqual(p.osr("verify", "T1")[0], 0)
            p.write(".ai/reviews/T1.spec.md", 'R1: PASS @ src/calc.py:1 "def add(a, b): return a + b"\n\nVERDICT: PASS\n')
            self.assertEqual(p.osr("review", "T1", "spec", "--reviewer", "r1")[0], 0)
            q = (
                "C1: PASS - checked add function and imports in calc.py\n"
                "C2: PASS - simple integer addition has no extra branches\n"
                "C3: NA - pure function with no IO or external inputs\n"
                "C4: PASS - no placeholders or stubs in src/calc.py\n"
                "C5: PASS - no existing callers modified by this change\n"
                "C6: PASS - baseline test passes in recorded verify run\n"
                "C7: PASS - matches minimal module style in fixture\n"
                "C8: PASS - only src/calc.py inside allowed_files changed\n\n"
                "BREAK_ATTEMPTS:\n"
                "- Pass None as first operand to confirm TypeError surfaces cleanly\n"
                "- Pass large integers to confirm Python arbitrary precision holds\n"
                "- Pass strings to confirm concatenation behavior is explicit\n\n"
                "VERDICT: PASS\n"
            )
            p.write(".ai/reviews/T1.quality.md", q)
            self.assertEqual(p.osr("review", "T1", "quality", "--reviewer", "r1")[0], 0)

            class Args:
                task = "T1"

            with patch.object(osr_mod, "walk_tree", wraps=osr_mod.walk_tree) as spy:
                osr_mod.cmd_done(Args())
                self.assertEqual(spy.call_count, 1, f"cmd_done walked tree {spy.call_count} times")

        self._with_root(check)

    def test_r50_pre_commit_loads_default_ignore_from_osr(self):
        import importlib.util

        pc_path = ROOT_DIR / "integrations" / "git" / "pre_commit.py"
        spec = importlib.util.spec_from_file_location("pre_commit_mod", str(pc_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # Missing config.json -> loads DEFAULT_CFG["ignore"] from scripts/osr.py dynamically
        self.assertTrue(hasattr(mod, "load_default_ignore"), "pre_commit must define load_default_ignore()")
        import scripts.osr as osr_mod

        self.assertEqual(mod.load_default_ignore(ROOT_DIR), osr_mod.DEFAULT_CFG["ignore"])

    def test_r51_pre_commit_resolves_repo_root_from_subdirectory(self):
        import importlib.util

        pc_path = ROOT_DIR / "integrations" / "git" / "pre_commit.py"
        spec = importlib.util.spec_from_file_location("pre_commit_mod2", str(pc_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        p = self.p
        p.setup_ready()
        sub = p.dir / "src"
        sub.mkdir(exist_ok=True)
        subprocess.run(["git", "init"], cwd=str(p.dir), capture_output=True, check=True)
        # Running pre_commit.py from src/ must detect the initialized .ai/ at repo root and fail (incomplete T1)
        proc = subprocess.run([sys.executable, str(pc_path)], cwd=str(sub), capture_output=True, text=True, check=False)
        self.assertNotEqual(proc.returncode, 0, f"pre_commit.py passed from subdir of incomplete repo: {proc.stdout} {proc.stderr}")

    def test_r52_ci_matrix_includes_python_313(self):
        wf = (ROOT_DIR / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
        self.assertIn('"3.13"', wf)

    def test_r24_default_human_only_flags_hardened(self):
        import scripts.osr as osr_mod

        required = {
            "tests-weakened",
            "skips-added",
            "secret",
            "unanchored-mock",
            "placeholder",
            "shrink",
            "deleted",
            "tautological-assertion",
            "checker-failed",
        }
        actual = set(osr_mod.DEFAULT_CFG["human_only_flags"])
        missing = sorted(required - actual)
        self.assertEqual(missing, [], f"DEFAULT_CFG['human_only_flags'] missing: {missing}")

    def test_r25_repo_config_human_only_flags_hardened(self):
        cfg = json.loads((ROOT_DIR / ".ai" / "config.json").read_text(encoding="utf-8"))
        required = {
            "tests-weakened",
            "skips-added",
            "secret",
            "unanchored-mock",
            "placeholder",
            "shrink",
            "deleted",
            "tautological-assertion",
            "checker-failed",
        }
        actual = set(cfg["human_only_flags"])
        missing = sorted(required - actual)
        self.assertEqual(missing, [], f".ai/config.json human_only_flags missing: {missing}")

    def test_r21_cmd_reset_uses_ledger_lock(self):
        import inspect
        import scripts.osr as osr_mod

        src = inspect.getsource(osr_mod.cmd_reset)
        self.assertIn("LedgerLock", src, "cmd_reset must guard state+ledger mutation with LedgerLock")
        self.assertIn("load_state()", src, "cmd_reset must reload state inside LedgerLock")

    def test_r22_cmd_approve_and_cmd_done_rollback_state_on_ledger_failure(self):
        import argparse
        from unittest import mock

        def check_approve(osr_mod):
            self.p.osr("init")
            self.p.write("src/a.py", "X = 1\n")
            self.p.write(
                ".ai/PLAN.md",
                "# Plan: T\n## Goal\nTest\n## Non-goals\nNone\n## Requirements\n"
                "- R1: Do thing\n  - AC: returns expected integer value 1\n  - Check: auto\n"
                "## Assumptions\n- [x] ok\n## Open questions\n",
            )
            cfg = osr_mod.load_cfg()
            py = sys.executable
            cfg["commands"] = {"test": {"cmd": f'"{py}" -m unittest discover -s tests -t . -q', "verified": False}}
            osr_mod.save_cfg(cfg)
            code, out = self.p.osr("confirm-commands")
            self.assertEqual(code, 0, out)
            state_path = osr_mod.ai("state.json")
            before = state_path.read_text(encoding="utf-8")
            with mock.patch.object(osr_mod.Ledger, "append", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    osr_mod.cmd_approve(argparse.Namespace(by=["human"], secret=None))
            after = state_path.read_text(encoding="utf-8")
            self.assertEqual(after, before, "cmd_approve must roll back state.json when ledger.append raises")

        def check_done(osr_mod):
            self.p.setup_ready()
            code, out = self.p.osr("start", "T1", "--model", "gemini-flash")
            self.assertEqual(code, 0, out)
            self.p.write("src/calc.py", "def add(a, b):\n    return a + b\n")
            self.p.write(
                "tests/test_calc.py",
                "import unittest\nfrom src.calc import add\n\n"
                "class CalcTest(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(1, 2), 3)\n",
            )
            code, out = self.p.osr("verify", "T1")
            self.assertEqual(code, 0, out)
            self.p.write(
                ".ai/reviews/T1.spec.md",
                'R1: PASS @ src/calc.py:2 "return a + b"\n\nVERDICT: PASS\n',
            )
            self.p.write(
                ".ai/reviews/T1.quality.md",
                "C1: PASS - minimal change scoped cleanly to add helper\n"
                "C2: PASS - stayed strictly within allowed_files list\n"
                "C3: PASS - explicit behavior with no hidden fallbacks\n"
                "C4: PASS - no placeholders, stubs, or leftover dead code\n"
                "C5: PASS - tests real behavior with concrete assertion\n"
                "C6: PASS - clean cohesive implementation without hacks\n"
                "C7: PASS - no unintended side effects or global mutations\n"
                "C8: NA - pure synchronous math helper with no I/O paths\n\n"
                "BREAK_ATTEMPTS:\n"
                "- Passing non-numeric strings would raise TypeError on addition\n"
                "- Passing None for either operand would fail at runtime with TypeError\n"
                "- Mutating external state is impossible because the function is pure\n\n"
                "VERDICT: PASS\n",
            )
            code, out = self.p.osr("review", "T1", "spec", "--reviewer", "gemini-pro")
            self.assertEqual(code, 0, out)
            code, out = self.p.osr("review", "T1", "quality", "--reviewer", "gemini-pro")
            self.assertEqual(code, 0, out)
            state_path = osr_mod.ai("state.json")
            before = state_path.read_text(encoding="utf-8")
            with mock.patch.object(osr_mod.Ledger, "append", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    osr_mod.cmd_done(argparse.Namespace(task="T1"))
            after = state_path.read_text(encoding="utf-8")
            self.assertEqual(after, before, "cmd_done must roll back state.json when ledger.append raises")

        self._with_root(check_approve)
        p2 = TempProject(prefix="osr-rem-r22-")
        self.addCleanup(p2.cleanup)
        orig_p = self.p
        self.p = p2
        try:
            self._with_root(check_done)
        finally:
            self.p = orig_p

    def test_r35_task_check_warns_when_seam_card_has_no_negative_tests(self):
        p = self.p
        p.setup_ready()
        py = sys.executable
        p.write("svc/api.py", "def get_user(): return {'id': 1}\n")
        p.write(
            ".ai/PLAN.md",
            "# Plan: S\n## Goal\nSeam\n## Non-goals\nNone\n## Seams\n"
            "| ID | Consumer | Provider | Authoritative Source | How checked |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| user_api | src/calc.py | svc | svc/api.py | test |\n"
            "## Requirements\n- R1: Use api\n  - AC: calls api and validates user payload\n  - Check: auto\n"
            "## Assumptions\n- [x] ok\n## Open questions\n",
        )
        p.write(
            ".ai/tasks/T1.md",
            f"id: T1\nrequirements: R1\nseams: user_api\n"
            f"allowed_files: src/calc.py\ncontext_files: svc/api.py\n"
            f"verify: \"{py}\" -m unittest discover -s tests -t . -q\n\n"
            "## Goal\nCall user api.\n\n## Constraints\nStay in scope.\n\n"
            "## Do Not\nDo not modify svc/api.py.\n\n## Definition Of Done\nTests pass.\n",
        )
        code, out = p.osr("task-check", "T1")
        self.assertEqual(code, 0, out)
        self.assertIn("TASK WARNING", out)
        self.assertIn("negative_tests", out)

    def test_r53_eval_suite_benchmark_moved_out_of_test_osr(self):
        self.assertTrue((ROOT_DIR / "tests" / "test_eval_suite.py").exists(), "tests/test_eval_suite.py must exist")
        test_osr_src = (ROOT_DIR / "tests" / "test_osr.py").read_text(encoding="utf-8")
        self.assertNotIn("def test_adversarial_eval_suite_benchmarks_catch_rate", test_osr_src)
        self.assertNotIn("self.benchmark_report()", test_osr_src)

    def test_macos_ci_non_blocking_and_checkout_v7_and_push_main_only(self):
        import re

        wf = (ROOT_DIR / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
        macos_wf_path = ROOT_DIR / ".github" / "workflows" / "macos.yml"
        self.assertTrue(macos_wf_path.exists(), "macOS check must live in .github/workflows/macos.yml")
        macos_wf = macos_wf_path.read_text(encoding="utf-8")
        self.assertRegex(wf, r"(?ms)^on:\s*\n\s+push:\s*\n\s+branches:\s*\[main\]\s*$")
        self.assertRegex(wf, r"(?m)^\s+os:\s*\[ubuntu-latest,\s*windows-latest\]\s*$")
        self.assertNotIn("macos-latest", wf)
        self.assertRegex(wf, r"(?m)^\s+needs:\s*\[test\]\s*$")
        self.assertIn("runs-on: macos-latest", macos_wf)
        self.assertIn("continue-on-error: true", macos_wf)
        for text, name in ((wf, "test.yml"), (macos_wf, "macos.yml")):
            self.assertNotIn("actions/checkout@11d5960a326750d5838078e36cf38b85af677262", text)
            self.assertIn(
                "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
                text,
                f"{name} must pin actions/checkout v7.0.1 SHA",
            )

    def test_r54_json_flag_rejects_unsupported_commands(self):
        import scripts.osr as osr_mod

        expected_supported = {
            "start",
            "verify",
            "fixture-add",
            "fixture-capture",
            "next",
            "anchor",
            "ledger-verify",
            "review-pack",
            "quick",
        }
        self.assertTrue(hasattr(osr_mod, "JSON_SUPPORTED_COMMANDS"), "osr.py must define JSON_SUPPORTED_COMMANDS")
        self.assertEqual(set(osr_mod.JSON_SUPPORTED_COMMANDS), expected_supported)

        p = self.p
        p.setup_ready()
        for cmd in ("status", "plan-check"):
            code, out = p.osr(cmd, "--json")
            self.assertEqual(code, 1, f"{cmd} --json must exit 1, got {code}: {out}")
            data = json.loads(out)
            self.assertFalse(data.get("ok"), data)
            self.assertEqual(data.get("exit_code"), 1, data)
            self.assertEqual(data.get("status"), "unsupported", data)
            self.assertIn(cmd, data.get("error", ""), data)

        # Supported command continues to emit structured JSON
        code, out = p.osr("next", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertTrue(data.get("ok"), data)


if __name__ == "__main__":
    unittest.main()

