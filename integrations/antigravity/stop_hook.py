#!/usr/bin/env python3
"""Stop lifecycle hook for Antigravity.

Inspects OSR task progress and prevents the agent from terminating when tasks
are in progress or unverified, returning decision: continue with the next action from osr next.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


NON_CONTINUABLE_REASONS = {
    "USER_CANCELED",
    "ERROR",
    "MAX_INVOCATIONS",
    "MAX_FORCED_INVOCATIONS",
    "MAX_TOKEN_BUDGET_EXCEEDED",
    "TERMINAL_STEP_TYPE",
    "TERMINAL_CUSTOM_HOOK",
}


def approve(reason):
    print(json.dumps({
        "decision": "approve",
        "reason": reason,
        "terminationBehavior": "",
        "injectSteps": []
    }))
    sys.exit(0)


def main():
    try:
        raw = sys.stdin.read().strip()
        payload = json.loads(raw) if raw else {}
    except Exception:
        payload = {}

    term_reason = payload.get("terminationReason", "")
    if term_reason in NON_CONTINUABLE_REASONS:
        approve(f"OSR Gate: allowing stop due to terminationReason={term_reason}.")

    ws = payload.get("workspacePaths", [])
    root = Path(ws[0]).resolve() if ws else Path.cwd()

    state_file = root / ".ai" / "state.json"
    if state_file.exists():
        try:
            st = json.loads(state_file.read_text(encoding="utf-8"))
            tasks = st.get("tasks", {})
            task_files = list((root / ".ai" / "tasks").glob("*.md")) if (root / ".ai" / "tasks").exists() else []
            active_ids = [p.stem for p in task_files]
            active_incomplete = [tid for tid in active_ids if tasks.get(tid, {}).get("status") != "done"]
            in_progress = [tid for tid, tinfo in tasks.items() if tinfo.get("status") == "in_progress"]

            if active_incomplete or in_progress:
                osr_script = root / "scripts" / "osr.py"
                next_act = "run osr next"
                if osr_script.exists():
                    res = subprocess.run([sys.executable, str(osr_script), "--root", str(root), "next"], capture_output=True, text=True)
                    if res.returncode == 0 and res.stdout.strip():
                        next_act = res.stdout.strip()
                if next_act.startswith(("STOP:", "BLOCKED")):
                    approve(f"OSR Gate: waiting on human input. {next_act}")
                print(json.dumps({
                    "decision": "continue",
                    "reason": f"OSR Gate: workflow is not complete. Next required action: {next_act}",
                    "terminationBehavior": "force_continue",
                    "injectSteps": [
                        {
                            "ephemeralMessage": f"OSR Gate: workflow is not complete. Next required action: {next_act}"
                        }
                    ]
                }))
                sys.exit(0)
        except Exception:
            pass

    approve("OSR Gate: all tasks complete or no active workflow.")


if __name__ == "__main__":
    main()
