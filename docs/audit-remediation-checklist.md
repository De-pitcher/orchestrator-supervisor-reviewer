# OSR Audit Remediation Checklist

- **Source audit:** Principal Software Architect review of `chore/open-source-foundation` @ `9402d28` (2026-12-27).
- **Workflow mode:** Direct patch set (no `.ai/` OSR workflow, per user instruction).
- **Baseline:** `osr ledger-verify`, `osr plan-check`, `osr audit --check` pass; 164 unit tests across 12 modules pass; `evals.eval_suite` passes (12/12 active caught, 0/11 FP, 106.9s). `sync_skill.py --check` exits 1 (stray `egg-info` in global skill dir). `test_osr.py`, `test_commit_gate.py`, and full discovery timed out at 120s on Windows. `ruff check scripts integrations evals --statistics` reports 438 pre-existing findings (350 `UP031`, 23 `FURB167`, 19 `RUF059`, 18 `BLE001`, 9 `PLW1510`, 4 `S110`, 3 `F401`, etc.); `flake8` not installed.

## Open-Question Decisions (Principal-Engineer Recommendations)

| Q | Decision | Rationale |
|---|---|---|
| Q1 | Direct patch set (no OSR `.ai/` workflow) | Locked by user prompt. |
| Q2 | Update `README.md` for `osr quick` (do not run static checks in `quick`) | `quick` has no start snapshot; running `placeholder`/`shrink`/`tests-weakened` without one forces git coupling or duplicates `osr check`. Keep `quick` exact-command + scope only, and fix porcelain `-z` parsing (`R-37`). |
| Q3 | Fail `task-check` when a seam card has zero `negative_tests` | Matches `README.md:153` and closes the contract gap; note `evals/eval_suite.py` clean canary #10 (`seam_registered_fixture`) declares `seams: user_svc` with no `negative_tests`, so it must be updated alongside `R-35`. |
| Q4 | Leave `~/.gemini/config/skills/orchestrator-supervisor-reviewer/` untouched | Approval Gate 4. Fix `sync_skill.py` (`R-46`) first; global `egg-info` cleanup stays `needs-decision` (`R-47`). |
| Q5 | Leave `human_only_flags`, `.ai/config.json`, and 27 untracked files untouched | Approval Gates 1 & 5. Editing `.ai/config.json` voids plan approval in `.ai/state.json` and turns `audit --check` red. Both stay `needs-decision` (`R-24`, `R-25`, `R-55`). |
| Q6 | Keep `scripts/osr.py` modularization deferred and `.osr-anchor` untouched | Approval Gates 2 & 6; matches `docs/ARCHITECTURE.md`. Both stay `deferred` / `needs-decision` (`R-56`, `R-57`). |

## Checklist

| ID | Priority | Issue | Status | Test | Evidence | Notes |
|---|---|---|---|---|---|---|
| R-01 | P0 | `stop_hook.py` loops infinitely when archived tasks remain in `state.json["tasks"]` or after `AUDIT: PASS` (`len(tasks) == len(task_files)` mismatch) | done | `tests/test_stop_hook.py::test_stop_hook_approves_when_active_tasks_done_with_archived_state` | Before: `AssertionError: 'continue' != 'approve'` (and live repo returned `continue`). After: 5/5 pass; live repo returns `approve`. | Touched: `integrations/antigravity/stop_hook.py`, `tests/test_stop_hook.py`. |
| R-02 | P0 | `stop_hook.py` ignores `terminationReason` (`USER_CANCELED`, `ERROR`, `MAX_INVOCATIONS`) and loops on `STOP:` / `BLOCKED:` from `osr next` | done | `test_stop_hook_respects_non_continuable_termination_reasons`, `test_stop_hook_approves_when_osr_next_waits_for_human` | Before: both failed (`'continue' != 'approve'`). After: 5/5 pass. | Touched: `integrations/antigravity/stop_hook.py`, `tests/test_stop_hook.py`. |
| R-03 | P0 | `stop_hook.py` emits `PostInvocation`-only fields (`terminationBehavior`, `injectSteps`) and only resolves `root/scripts/osr.py` | needs-decision | `tests/test_osr.py:653` | `tests/test_osr.py:653` asserts `data.get("terminationBehavior") == "force_continue"`. | Kept `terminationBehavior`/`injectSteps` for zero regressions; confirm whether to update `test_osr.py:653` to drop non-Stop fields (and bundle `osr.py` fallback resolution). |
| R-04 | P0 | `test_stop_hook_contract` runs against live repo `.ai/` state instead of an isolated temp fixture | done | `tests/test_stop_hook.py::test_stop_hook_contract` | Now creates `TemporaryDirectory` with `.ai/tasks/T1.md` + `in_progress` state; passes (5/5). | Touched: `tests/test_stop_hook.py`. Coupled with `R-01`. |
| R-05 | P0 | `cmd_check()` omits `ensure_plan_and_config_approved(st)` | pending | - | audit finding #2 | `scripts/osr.py:2121-2128` |
| R-06 | P0 | `run_check()` runs pluggable `checkers` via `shell=True` without checking `confirmed()` | pending | - | audit finding #2 | `scripts/osr.py:1224-1255` |
| R-07 | P0 | `evidence_error()` allows absolute paths (`ROOT / "/abs/path"` discards `ROOT`) | pending | - | audit finding #3 | `scripts/osr.py:1315-1320` |
| R-08 | P0 | `context_files` (`input_hash`), `PLAN.md` `script`, `fixture-add`, `fixture-capture`, and `review-pack --out` lack project-root containment checks | pending | - | audit finding #3 | `scripts/osr.py:898-904, 2572, 2611, 3418` |
| R-09 | P0 | `pre_tool.py` uses `.lstrip("./")` which corrupts dotfile names (e.g. `.env` -> `env`) | pending | - | audit finding #4 | `integrations/antigravity/pre_tool.py:18-20` |
| R-10 | P0 | `pre_tool.py` `allowed_files` parsing ignores indentation, bullets, backticks, multiple lines, and `forbidden_files` | pending | - | audit finding #4 | `integrations/antigravity/pre_tool.py:80-100` |
| R-11 | P0 | `pre_tool.py` uses `fnmatch.fnmatch`, letting `*` match across `/` on POSIX | pending | - | audit finding #4 | `integrations/antigravity/pre_tool.py:21-28` |
| R-12 | P0 | `pre_tool.py` fails open (`except Exception: pass` -> `decision: allow`) | pending | - | audit finding #4 | `integrations/antigravity/pre_tool.py:34-36, 98-99` |
| R-13 | P0 | `pre_tool.py` command regex misses `osr.py`, `waive`, and `fastsh` MCP tools, and false-positives on commit messages / `echo` | pending | - | audit finding #4 | `integrations/antigravity/pre_tool.py:48-60` |
| R-14 | P0 | `hooks.json` relative path `python integrations/antigravity/pre_tool.py` breaks when copied to `.agents/` or `~/.gemini/config/` per `integrations/README.md` | pending | - | audit finding #4 | `integrations/antigravity/hooks.json:1-21`, `integrations/README.md:19` |
| R-15 | P1 | `next_action()` misroutes failed `test-*` / `negative-test-*` gates to bogus `osr review T1 test*` commands/templates | pending | - | audit finding #5 | `scripts/osr.py:1662-1670, 1734-1740` |
| R-16 | P1 | `validate_spec_review()` regex `R\d+` rejects alphanumeric IDs (`R4b`, `R5a`) allowed by `parse_plan()` (`R\d+[a-zA-Z]?`) | pending | - | audit finding #6 | `scripts/osr.py:690, 1335` |
| R-17 | P1 | `cmd_review_pack()` reads `rinfo.get('title', '')` instead of `'text'`, leaving requirement headers blank | pending | - | audit finding #7 | `scripts/osr.py:3386` |
| R-18 | P1 | `cmd_review_pack()` runs unfiltered `git diff` / dumps full modified files instead of diffing against `snap` | pending | - | audit finding #7 | `scripts/osr.py:3360-3381` |
| R-19 | P1 | `LedgerLock` uses 0.3s timeout and has no stale-lock recovery after a crash | pending | - | audit finding #8 | `scripts/osr.py:266-300` |
| R-20 | P1 | `save_state()` and `save_cfg()` write directly via `write_text` (non-atomic; crash can corrupt JSON) | pending | - | audit finding #8 | `scripts/osr.py:314, 380` |
| R-21 | P1 | `verify`, `review`, `triage`, `waive`, `unblock`, `signoff`, `reset`, and `fixture-*` mutate `state.json` outside `LedgerLock` (lost updates) | pending | - | audit finding #8 | `scripts/osr.py:2280-2285, 2346-2350, 2511-2660` (note: Gate 2 applies if touching `reset`) |
| R-22 | P1 | `cmd_approve()` and `cmd_done()` write `state.json` before `ledger.append` with no rollback on append failure | needs-decision | - | audit finding #8 | Approval Gate 2 (`approve-plan`) & Gate 3 (double-write / data-loss risk); needs explicit GO before editing `cmd_approve` |
| R-23 | P1 | `unanchored-mock` accepts fixture basename/substring anywhere in test file (e.g. a comment) | pending | - | audit finding #9 | `scripts/osr.py:1202-1220` |
| R-24 | P1 | `DEFAULT_CFG["human_only_flags"]` omits `placeholder`, `shrink`, `deleted`, `tautological-assertion`, `checker-failed` (AI self-waivable) | needs-decision | - | audit finding #9 | Approval Gate 1; wait for explicit sign-off |
| R-25 | P1 | Repo `.ai/config.json` omits `unanchored-mock` from `human_only_flags` (caused `AI only` waiver in `.ai/AUDIT.md:50`) | needs-decision | - | audit finding #9, `.ai/AUDIT.md:50` | Approval Gate 1; editing `.ai/config.json` also voids plan approval |
| R-26 | P1 | `requirement_rows()` marks multi-task requirements `VERIFIED` via `any()` even if a sibling task reported `FAIL` or `UNVERIFIED` | pending | - | audit finding #10 | `scripts/osr.py:3171` |
| R-27 | P1 | `cmd_check()`, `cmd_review()`, and `cmd_done()` silently ignore `validate_card()` errors | pending | - | audit finding #11 | `scripts/osr.py:2124, 2306, 2471` |
| R-28 | P1 | `cmd_triage()` computes `seq` outside `LedgerLock` (race + `IndexError` on empty ledger) | pending | - | audit finding #20 | `scripts/osr.py:2521` |
| R-29 | P1 | `Ledger.verify_chain()` accepts `aseq <= 0` via Python negative indexing (`entries[aseq - 1]`) | pending | - | audit finding #19 | `scripts/osr.py:429-431` |
| R-30 | P1 | `check_approval_secret()` uses `!=` instead of `hmac.compare_digest` (and unsalted SHA-256) | pending | - | audit finding #21 | `scripts/osr.py:367` (note: keep SHA-256 backward-compat unless redesign approved) |
| R-31 | P1 | `self_review` and `model` triage checks are case-/whitespace-sensitive | pending | - | audit finding #21 | `scripts/osr.py:1994-1995` (re-check exact line in `cmd_start`), `2341` |
| R-32 | P1 | `eval_suite.py` prints tautological `N/N` active-vector denominator (`active_total = len(report["caught_vectors"])`) | pending | - | audit finding #13 | `evals/eval_suite.py:778-779` |
| R-33 | P2 | `cmd_audit()` `selfrev` and `seam_unverified` scan archived/reset tasks across all epochs | pending | - | audit finding #14, `.ai/AUDIT.md:52-53` | `scripts/osr.py:3246-3270` |
| R-34 | P2 | `cmd_audit()` validates in-repo `.osr-anchor` via `ctx()` before honoring caller-supplied `--anchor` | pending | - | audit finding #14 | `scripts/osr.py:3196-3204` |
| R-35 | P2 | `validate_card()` skips `negative_tests` check when empty on seam cards (contradicts `README.md:153`) | pending | - | audit finding #12 | `scripts/osr.py:890-894`; Q3 decision: enforce + update `eval_suite.py` canary #10 |
| R-36 | P2 | `README.md:101` claims `osr quick` runs static analysis, which `cmd_quick()` does not | pending | - | audit finding #15 | Q2 decision: update `README.md` to match current behavior |
| R-37 | P2 | `cmd_quick()` parses `git status --porcelain` without `-z` (breaks renames/quoted paths/untracked dirs) and falls back to all repo files outside git | pending | - | audit finding #15 | `scripts/osr.py:3462-3485` |
| R-38 | P2 | `declared_python_dep()` raw-text greps `pyproject.toml`/`setup.py`, matching prose words as declared deps | pending | - | audit finding #16 | `scripts/osr.py:1066-1075` |
| R-39 | P2 | JS import regex in `check_refs()` matches `from 'x'` inside comments and string literals | pending | - | audit finding #16 | `scripts/osr.py:1143` |
| R-40 | P2 | `extract_test_identities()` truncates multi-word Jest/Vitest test names via `(\S+)` | pending | - | audit finding #17 | `scripts/osr.py:1541` |
| R-41 | P2 | Vendor Jest/Vitest fixtures contain `?` instead of real runner checkmarks | pending | - | audit finding #17 | `docs/vendor/runner_outputs/jest_output.txt`, `vitest_output.txt` |
| R-42 | P2 | `evidence_error()` accepts 1-character snippets (no minimum meaningful length) | pending | - | audit finding #18 | `scripts/osr.py:1324-1327` |
| R-43 | P2 | `validate_quality_review()` seam citation regex `(.+?)` truncates snippets containing `"` | pending | - | audit finding #18 | `scripts/osr.py:1414` |
| R-44 | P2 | `scan_tautological_python()` false-positives on stateful repeated calls (e.g. `next(it)`) | pending | - | audit finding #22 | `scripts/osr.py:155-183` |
| R-45 | P2 | `NO_TESTS` can false-positive on passing logs containing phrases like `"no tests found"` | pending | - | audit finding #22 | `scripts/osr.py:103-107` |
| R-46 | P2 | `sync_skill.py` does not exclude `*.egg-info` and `--prune` leaves empty dirs | pending | - | audit finding #23 | `scripts/sync_skill.py:23, 115-120` |
| R-47 | P2 | Stray `scripts/orchestrator_supervisor_reviewer.egg-info/` in `~/.gemini/config/skills/orchestrator-supervisor-reviewer/` breaks `sync_skill.py --check` | needs-decision | - | baseline: `sync_skill.py --check` exit 1 | Approval Gate 4 (global skill dir); leave untouched unless explicitly approved |
| R-48 | P3 | `Ledger.entries()` re-parses the entire JSONL on every call (`O(N²)`) | pending | - | audit finding #25 | `scripts/osr.py:397-402, 1020-1041` |
| R-49 | P3 | `cmd_done()` calls `walk_tree()` twice | pending | - | audit finding #25 | `scripts/osr.py:2472, 2481` |
| R-50 | P3 | `pre_commit.py` duplicates `DEFAULT_IGNORE` from `scripts/osr.py` | pending | - | audit finding #24 | `integrations/git/pre_commit.py:41-47` |
| R-51 | P3 | `pre_commit.py` assumes `Path.cwd()` equals repo root instead of `git rev-parse --show-toplevel` | pending | - | audit finding #24 | `integrations/git/pre_commit.py:521` |
| R-52 | P3 | CI matrix omits Python 3.13 / 3.14 | pending | - | audit finding #25 | `.github/workflows/test.yml:15` |
| R-53 | P3 | `test_osr.py` embeds ~107s `eval_suite.py`; `test_osr.py` and `test_commit_gate.py` time out at 120s locally on Windows | pending | - | baseline: 120s timeout | Consider marking/separating slow benchmark test |
| R-54 | P3 | `--json` accepted globally via `common` parser but ignored by most subcommands | pending | - | audit finding #25 | `scripts/osr.py` CLI handlers |
| R-55 | P3 | 27 untracked scratch/log files under `.ai/` and `docs/planning/v0.3.2-proposal/` | needs-decision | - | baseline: `git status -sb` | Approval Gate 5; leave untouched |
| R-56 | P3 | In-repo `.osr-anchor` pinned at `seq 56` (314 entries behind `seq 370`) | needs-decision | - | audit finding #26 | Approval Gate 2; leave untouched |
| R-57 | P3 | Monolithic 3,616-line `scripts/osr.py` | deferred | - | audit finding #25, `docs/ARCHITECTURE.md` | Approval Gate 6; deferred |
