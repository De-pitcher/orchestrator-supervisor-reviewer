# Integrations

This directory provides out-of-the-box integration hooks for development environments, agent harnesses, and version control.

## Antigravity Workspace Integration (`integrations/antigravity/`)

Enforces the gates below for the tool-call shapes configured in the Antigravity harness. It is **not an OS permission boundary**: a process that invokes `scripts/osr.py` directly bypasses these hooks. `--by` is a self-reported label and `OSR_APPROVAL_SECRET` is optional, so neither the hooks nor the label authenticate the human actor.

- **`hooks.json`**: Configures workspace-level hooks for `PreToolUse` and `Stop` events.
- **`pre_tool.py`**:
  - Intercepts file modification tools (`write_file`, `edit_file`) and blocks any edit outside the active task's `allowed_files` boundary with an immediate `deny` decision.
  - Intercepts command execution tools (`run_command`) to hard-block agent execution of the human-only commands it recognises: `approve-plan`, `unblock`, `signoff`, `reset`.
  - Blocks attempts to read the approval secret.
- **`stop_hook.py`**:
  - Intercepts `Stop` events when the agent attempts to conclude its work.
  - Inspects task state and, when it considers the workflow incomplete, calls `osr next` (falling back to the bundled `scripts/osr.py`) and returns `decision: continue` with `reason` containing actionable instructions. This requests continuation in the configured harness; it is not an independent acceptance audit or an OS enforcement boundary.

### Installation in Antigravity
Antigravity runs hook commands with the working directory set to the directory containing `hooks.json`. Either copy `hooks.json`, `pre_tool.py`, and `stop_hook.py` together into your workspace `.agents/` directory or `~/.gemini/config/`, or copy `hooks.json` alone and update the `command` paths to point to the absolute locations of `pre_tool.py` and `stop_hook.py`.

---

## Git Pre-Commit Hook (`integrations/git/`)

Checks the governed staged artifact when Git invokes this hook. The hook is deliberately read-only: it never stages, repairs, refreshes or rewrites anything, and it never runs a configured test command.

- **`pre_commit.py`**:
  - Runs `osr audit --check` against the current working artifact and refuses the commit unless it exits `0`. This includes the hash-chained ledger check, approval freshness and the requirement/evidence audit.
  - Compares the **complete governed** proposed index with the audited working tree using NUL-safe Git plumbing (`ls-files --stage`, `cat-file --batch`, `check-attr`). The guarantee covers the governed artifact under the current governance and configured ignore policy, not every workspace file.
  - Equal bytes pass for a supported regular-file entry, including `-text`/`binary` paths. A difference confined to CRLF/LF is accepted only when Git's effective attributes treat the path as text. Differing `-text`/`binary` bytes are rejected without newline normalization. Unsupported clean filters, `working-tree-encoding`, `ident`, merge stages and non-regular modes are rejected with a diagnostic even when the bytes happen to be equal.
  - Fails closed when the OSR tooling is unavailable or the governance artifact is missing.
- **`pre-commit`**: Shell entry point invoking `python pre_commit.py`.

> **Trust boundary:** the hook's parity check is local evidence for one checkout. It does not verify an out-of-band `.osr-anchor`, and it cannot prove that another platform or checkout reproduces the same bytes. Use `osr ledger-verify --anchor <external-path>` and `osr audit --anchor <external-path>` for rollback evidence kept outside the builder's write access. An external anchor protects the ledger prefix it pinned only while a trusted verifier compares it; it does not establish the truth of later entries, test quality, actor identity, or the correctness of mutable state and tooling.

### Installation in Git
Copy `integrations/git/pre-commit` into `.git/hooks/pre-commit` and ensure executable permissions:
```bash
cp integrations/git/pre-commit .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
```
On Windows PowerShell:
```powershell
Copy-Item integrations/git/pre-commit .git/hooks/pre-commit
```

The wrapper is tracked as executable (`100755`). On POSIX, preserve that mode when copying; Git silently ignores a nonexecutable hook. The helper must be available at `integrations/git/pre_commit.py`, or copy it beside the wrapper at `.git/hooks/pre_commit.py` for the documented pair layout. Unsupported layouts fail with a diagnostic. Windows mode checks do not substitute for POSIX installation validation.

The hook, wrapper layouts and the rest of the configured suite passed the [Ubuntu/macOS/Windows × Python 3.8–3.12 PR matrix](https://github.com/De-pitcher/orchestrator-supervisor-reviewer/actions/runs/40043053441) for `58a16e6`. This verifies the tested paths; it does not prove every external harness honors hook responses or that raw approval baselines are portable between checkouts. See [the guarantees](../references/guarantees.md) for remaining limits.
