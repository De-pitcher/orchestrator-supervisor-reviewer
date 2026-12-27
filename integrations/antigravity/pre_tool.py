#!/usr/bin/env python3
"""Pre-tool enforcement hook for Antigravity.

Enforces:
1. Iron Rule 10: hard-blocks agent execution of human-only commands (approve-plan, unblock, signoff, reset, waive).
2. Protects against approval-secret inspection.
3. Scope enforcement: hard-blocks file modifications outside allowed_files (or inside forbidden_files) for the currently active task.
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

HUMAN_ONLY_SUBCOMMANDS = {"approve-plan", "unblock", "signoff", "reset", "waive"}
WRAPPER_EXECUTABLES = {"python", "python.exe", "python3", "python3.exe", "py", "py.exe", "env", "sudo", "call", "&"}


def deny(reason: str) -> None:
    print(json.dumps({"decision": "deny", "reason": reason}))
    sys.exit(0)


def _strip_dot_slash(path_str: str) -> str:
    clean = path_str.replace("\\", "/")
    return re.sub(r"^(?:\./)+", "", clean)


def glob_re(pat: str) -> re.Pattern[str]:
    pat = _strip_dot_slash(pat)
    if pat.endswith("/"):
        pat += "**"
    i, res = 0, ""
    while i < len(pat):
        if pat.startswith("**/", i):
            res += "(?:.*/)?"
            i += 3
            continue
        if pat.startswith("**", i):
            res += ".*"
            i += 2
            continue
        c = pat[i]
        res += "[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c)
        i += 1
    return re.compile("^" + res + "$")


def matches_pattern(path_str: str, pat: str) -> bool:
    return bool(glob_re(pat).match(_strip_dot_slash(path_str)))


def parse_card_scope(card_text: str) -> tuple[list[str], list[str]]:
    allowed, forbidden = [], []
    for ln in card_text.splitlines():
        m = re.match(r"^\s*(?:[-*]\s*)?(allowed_files|forbidden_files)\s*:\s*(.+?)\s*$", ln, re.I)
        if not m:
            continue
        key = m.group(1).lower()
        val = m.group(2).strip().strip("`").strip()
        items = [x.strip().strip("`") for x in val.split(",") if x.strip()]
        if key == "allowed_files":
            allowed.extend(items)
        else:
            forbidden.extend(items)
    return allowed, forbidden


def _split_shell_segments(cmd: str) -> list[str]:
    segments, buf, quote, escape = [], [], None, False
    i = 0
    while i < len(cmd):
        ch = cmd[i]
        if escape:
            buf.append(ch)
            escape = False
            i += 1
            continue
        if ch == "\\" and quote != "'":
            buf.append(ch)
            escape = True
            i += 1
            continue
        if ch in ("'", '"'):
            if quote == ch:
                quote = None
            elif quote is None:
                quote = ch
            buf.append(ch)
            i += 1
            continue
        if quote is None and ch in (";", "|", "&", "\n", "\r"):
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            if ch in ("|", "&") and i + 1 < len(cmd) and cmd[i + 1] == ch:
                i += 2
                continue
            i += 1
            continue
        buf.append(ch)
        i += 1
    seg = "".join(buf).strip()
    if seg:
        segments.append(seg)
    return segments


def _strip_outer_quotes(tok: str) -> str:
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ("'", '"'):
        return tok[1:-1]
    return tok


def is_human_only_osr_command(cmd: str) -> bool:
    for seg in _split_shell_segments(cmd):
        try:
            tokens = [_strip_outer_quotes(t) for t in shlex.split(seg, posix=False)]
        except ValueError:
            tokens = [_strip_outer_quotes(t) for t in seg.split()]
        if not tokens:
            continue
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
                idx += 1
                continue
            base = Path(tok.replace("\\", "/")).name.lower()
            if base in WRAPPER_EXECUTABLES or (idx > 0 and tok in ("-3", "-u")):
                idx += 1
                continue
            if base in ("osr", "osr.py"):
                sub_idx = idx + 1
                while sub_idx < len(tokens):
                    sub = tokens[sub_idx]
                    if sub in ("--root",):
                        sub_idx += 2
                        continue
                    if sub.startswith("-"):
                        sub_idx += 1
                        continue
                    if sub.lower() in HUMAN_ONLY_SUBCOMMANDS:
                        return True
                    break
            break
    return False


def extract_commands(name: str, args: dict) -> list[str]:
    if name == "run_command":
        cmd = args.get("CommandLine", "")
        return [cmd] if isinstance(cmd, str) else []
    if name == "call_mcp_tool" and args.get("ServerName") == "fastsh":
        mcp_args = args.get("Arguments") or {}
        cmds = []
        for key in ("cmd", "input"):
            if isinstance(mcp_args.get(key), str):
                cmds.append(mcp_args[key])
        if isinstance(mcp_args.get("cmds"), list):
            cmds.extend(c for c in mcp_args["cmds"] if isinstance(c, str))
        if isinstance(mcp_args.get("jobs"), list):
            cmds.extend(j["cmd"] for j in mcp_args["jobs"] if isinstance(j, dict) and isinstance(j.get("cmd"), str))
        return cmds
    return []


def main():
    try:
        raw = sys.stdin.read().strip()
        if not raw:
            deny("Pre-tool hook received empty payload; failing closed.")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            deny("Pre-tool hook payload must be a JSON object; failing closed.")
    except (ValueError, OSError) as exc:
        deny(f"Pre-tool hook could not parse payload; failing closed ({exc}).")

    ws = payload.get("workspacePaths", [])
    root = Path(ws[0]).resolve() if ws else Path.cwd()

    tool_call = payload.get("toolCall", {})
    name = tool_call.get("name", "")
    args = tool_call.get("args", {})

    # 1. Block human-only commands and secret references in shell / fastsh calls
    for cmd in extract_commands(name, args):
        if is_human_only_osr_command(cmd):
            deny("Iron Rule 10: osr approve-plan/unblock/reset/signoff/waive is human-only and blocked from agent execution.")
        if re.search(r"OSR_APPROVAL_SECRET|\.osr-secret", cmd):
            deny("Access to approval secrets is blocked.")

    # 2. Scope enforcement for file edits
    if name in ("edit_file", "write_file"):
        target_path_str = args.get("Path", "")
        if target_path_str:
            p = Path(target_path_str)
            try:
                rel = p.resolve().relative_to(root).as_posix() if p.is_absolute() else p.as_posix()
            except ValueError:
                rel = p.as_posix()

            state_file = root / ".ai" / "state.json"
            if state_file.exists():
                try:
                    st = json.loads(state_file.read_text(encoding="utf-8"))
                    if not isinstance(st, dict):
                        raise ValueError("state.json must be a JSON object")
                except (ValueError, OSError) as exc:
                    deny(f"Pre-tool hook could not read .ai/state.json; failing closed ({exc}).")

                active_task = None
                for tid, tinfo in (st.get("tasks") or {}).items():
                    if isinstance(tinfo, dict) and tinfo.get("status") == "in_progress":
                        active_task = tid
                        break
                if active_task:
                    card_file = root / ".ai" / "tasks" / f"{active_task}.md"
                    if not card_file.exists():
                        deny(f"Pre-tool hook could not find task card for active task {active_task}; failing closed.")
                    try:
                        card_text = card_file.read_text(encoding="utf-8")
                    except OSError as exc:
                        deny(f"Pre-tool hook could not read task card {active_task}; failing closed ({exc}).")
                    allowed_patterns, forbidden_patterns = parse_card_scope(card_text)
                    if forbidden_patterns and any(matches_pattern(rel, pat) for pat in forbidden_patterns):
                        deny(f"Scope violation: file '{rel}' matches forbidden_files for active task {active_task}.")
                    if allowed_patterns and not any(matches_pattern(rel, pat) for pat in allowed_patterns):
                        deny(f"Scope violation: file '{rel}' is not in allowed_files for active task {active_task}.")

    print(json.dumps({"decision": "allow"}))
    sys.exit(0)


if __name__ == "__main__":
    main()
