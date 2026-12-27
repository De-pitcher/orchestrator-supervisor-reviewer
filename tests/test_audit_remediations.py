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


if __name__ == "__main__":
    unittest.main()
