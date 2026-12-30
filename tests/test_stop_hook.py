"""Unit tests for Antigravity stop_hook contract compliance."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STOP_HOOK = ROOT / "integrations" / "antigravity" / "stop_hook.py"


def run_hook(payload):
    proc = subprocess.run(
        [sys.executable, str(STOP_HOOK)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, f"Hook failed: {proc.stderr}"
    return json.loads(proc.stdout)


def init_workspace(base, state, task_files=()):
    root = Path(base)
    ai = root / ".ai"
    tasks_dir = ai / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    (ai / "state.json").write_text(json.dumps(state), encoding="utf-8")
    for name in task_files:
        (tasks_dir / name).write_text("# Task\n", encoding="utf-8")
    return root


class TestStopHookContract(unittest.TestCase):
    def test_stop_hook_contract(self):
        # Isolated temp workspace with an active pending task (no live repo coupling)
        with tempfile.TemporaryDirectory() as tmpdir:
            root = init_workspace(
                tmpdir,
                {"tasks": {"T1": {"status": "in_progress"}}},
                task_files=("T1.md",),
            )
            data = run_hook({
                "executionNum": 1,
                "terminationReason": "NO_TOOL_CALL",
                "workspacePaths": [str(root)],
            })
            self.assertIn("decision", data, "Stop hook must return 'decision'")
            self.assertIn("reason", data, "Stop hook must return 'reason'")
            self.assertEqual(data["decision"], "continue", "Unfinished tasks must force decision 'continue'")

    def test_stop_hook_when_no_active_workflow(self):
        # When running in an empty workspace without .ai/, decision must be 'approve'
        with tempfile.TemporaryDirectory() as tmpdir:
            data = run_hook({
                "executionNum": 1,
                "terminationReason": "NO_TOOL_CALL",
                "workspacePaths": [tmpdir],
            })
            self.assertIn("decision", data)
            self.assertEqual(data["decision"], "approve")

    def test_stop_hook_approves_when_active_tasks_done_with_archived_state(self):
        # R-01: archived entries in state.json (including old todo) must not loop forever
        with tempfile.TemporaryDirectory() as tmpdir:
            root = init_workspace(
                tmpdir,
                {
                    "tasks": {
                        "T0": {"status": "todo"},
                        "T1": {"status": "done"},
                        "T26": {"status": "done"},
                    }
                },
                task_files=("T26.md",),
            )
            data = run_hook({
                "executionNum": 1,
                "terminationReason": "NO_TOOL_CALL",
                "workspacePaths": [str(root)],
            })
            self.assertEqual(data["decision"], "approve", f"Expected approve, got: {data}")

    def test_stop_hook_respects_non_continuable_termination_reasons(self):
        # R-02: USER_CANCELED, ERROR, MAX_INVOCATIONS, MAX_FORCED_INVOCATIONS must allow stop
        with tempfile.TemporaryDirectory() as tmpdir:
            root = init_workspace(
                tmpdir,
                {"tasks": {"T1": {"status": "in_progress"}}},
                task_files=("T1.md",),
            )
            for reason in ("USER_CANCELED", "ERROR", "MAX_INVOCATIONS", "MAX_FORCED_INVOCATIONS", "MAX_TOKEN_BUDGET_EXCEEDED"):
                data = run_hook({
                    "executionNum": 1,
                    "terminationReason": reason,
                    "workspacePaths": [str(root)],
                })
                self.assertEqual(data["decision"], "approve", f"{reason} must approve stop, got: {data}")

    def test_stop_hook_approves_when_osr_next_waits_for_human(self):
        # R-02: STOP:/BLOCKED: from osr next requires human input and must not force-continue
        with tempfile.TemporaryDirectory() as tmpdir:
            root = init_workspace(
                tmpdir,
                {"tasks": {"T1": {"status": "todo"}}},
                task_files=("T1.md",),
            )
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            (scripts_dir / "osr.py").write_text(
                'print("STOP: ask the human to review PLAN.md")\n',
                encoding="utf-8",
            )
            data = run_hook({
                "executionNum": 1,
                "terminationReason": "NO_TOOL_CALL",
                "workspacePaths": [str(root)],
            })
            self.assertEqual(data["decision"], "approve", f"Human-gated next must approve stop, got: {data}")

    def test_stop_hook_omits_post_invocation_only_fields(self):
        # R-03: Antigravity Stop contract accepts only decision and reason;
        # terminationBehavior and injectSteps are PostInvocation-only.
        with tempfile.TemporaryDirectory() as tmpdir:
            root = init_workspace(
                tmpdir,
                {"tasks": {"T1": {"status": "in_progress"}}},
                task_files=("T1.md",),
            )
            cont = run_hook({
                "executionNum": 1,
                "terminationReason": "NO_TOOL_CALL",
                "workspacePaths": [str(root)],
            })
            self.assertEqual(cont["decision"], "continue")
            self.assertIn("reason", cont)
            self.assertNotIn("terminationBehavior", cont)
            self.assertNotIn("injectSteps", cont)

            appr = run_hook({
                "executionNum": 1,
                "terminationReason": "USER_CANCELED",
                "workspacePaths": [str(root)],
            })
            self.assertEqual(appr["decision"], "approve")
            self.assertIn("reason", appr)
            self.assertNotIn("terminationBehavior", appr)
            self.assertNotIn("injectSteps", appr)

    def test_stop_hook_falls_back_to_bundled_osr_py(self):
        # R-03: Target repos that don't copy scripts/osr.py should still get real osr next guidance.
        with tempfile.TemporaryDirectory() as tmpdir:
            root = init_workspace(
                tmpdir,
                {"tasks": {"T1": {"status": "in_progress"}}},
                task_files=("T1.md",),
            )
            (root / ".ai" / "config.json").write_text(json.dumps({"commands": {}}), encoding="utf-8")
            data = run_hook({
                "executionNum": 1,
                "terminationReason": "NO_TOOL_CALL",
                "workspacePaths": [str(root)],
            })
            self.assertEqual(data["decision"], "continue")
            self.assertIn("osr detect", data["reason"], f"Expected bundled osr.py next output, got: {data}")


if __name__ == "__main__":
    unittest.main()
