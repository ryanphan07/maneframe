#!/usr/bin/env python3
"""Mechanical PR checks and the protected-file hook. Standard library only.

The rules live in .github/pr-guard.json, one per repo. Three callers use this file:
  CI:    pr_guard.py check --base origin/main   fails the job on a violation
  hook:  pr_guard.py hook                       Claude Code PreToolUse; blocks protected files
  wf:    review and merge import check()        the same facts, for the reviewer and for Ryan
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

CONFIG = ".github/pr-guard.json"


def git(repo, *args):
    run = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if run.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {run.stderr.strip()[:200]}")
    return run.stdout


def show(repo, ref, path):
    """The file at a ref, or None if it does not exist there."""
    try:
        return git(repo, "show", f"{ref}:{path}")
    except RuntimeError:
        return None


def matches(path, globs):
    """Glob match on a repo path: * stays inside one folder, ** crosses folders."""
    for glob in globs:
        pattern = (
            re.escape(glob)
            .replace(r"\*\*/", "(?:.*/)?")
            .replace(r"\*\*", ".*")
            .replace(r"\*", "[^/]*")
        )
        if re.fullmatch(pattern, path):
            return True
    return False


def deny_rules(text):
    try:
        return set(json.loads(text or "{}").get("permissions", {}).get("deny", []))
    except ValueError:
        return set()


def count_tests(repo, ref, patterns):
    total = 0
    for glob, regex in patterns.items():
        run = subprocess.run(
            ["git", "-C", str(repo), "grep", "-hcE", regex, ref, "--", glob],
            capture_output=True,
            text=True,
        )
        total += sum(int(line) for line in run.stdout.split() if line.isdigit())
    return total


def check(repo, base, head, config):
    """Compare head with its merge base. Returns facts for a reviewer and a list of violations."""
    start = git(repo, "merge-base", base, head).strip()
    changed = [
        line
        for line in git(repo, "diff", "--name-only", "--no-renames", start, head).splitlines()
        if line
    ]
    violations = []

    for path in config.get("append_only", []):
        if path in changed:
            numstat = git(repo, "diff", "--numstat", "--no-renames", start, head, "--", path)
            removed = numstat.split("\t")[1]
            if removed not in ("0", "-"):
                violations.append(
                    f"{path} is append-only, but this PR removes or edits {removed} line(s)"
                )

    rule = config.get("needs_decision")
    if rule:
        touched = [path for path in changed if matches(path, rule["files"])]
        numbers = [
            set(re.findall(rule["header"], show(repo, ref, rule["decisions"]) or "", re.MULTILINE))
            for ref in (start, head)
        ]
        if touched and not numbers[1] - numbers[0]:
            violations.append(
                f"{', '.join(touched)} changed without a new entry in {rule['decisions']}"
            )

    settings = config.get("settings")
    if settings in changed:
        lost = sorted(
            deny_rules(show(repo, start, settings)) - deny_rules(show(repo, head, settings))
        )
        if lost:
            violations.append(f"{settings} loses deny rule(s): {'; '.join(lost)}")

    before = after = 0
    if config.get("tests"):
        before = count_tests(repo, start, config["tests"])
        after = count_tests(repo, head, config["tests"])
        if after < before:
            violations.append(f"test functions fell from {before} to {after}")

    return {
        "changed": changed,
        "protected": [path for path in changed if matches(path, config.get("protected", []))],
        "risky": [path for path in changed if matches(path, config.get("risky", []))],
        "tests_before": before,
        "tests_after": after,
        "violations": violations,
    }


def run_check(args):
    repo = Path(args.repo)
    # The base's rules apply, so a PR cannot loosen the check it has to pass. Only the PR that
    # adds this file has no base copy.
    text = show(repo, args.base, CONFIG) or show(repo, args.head, CONFIG)
    if text is None:
        print(f"pr-guard: no {CONFIG}")
        return 1
    facts = check(repo, args.base, args.head, json.loads(text))
    print(f"files changed: {len(facts['changed'])}")
    print(f"test functions: {facts['tests_before']} -> {facts['tests_after']}")
    for kind in ("protected", "risky"):
        print(f"{kind} files touched: {', '.join(facts[kind]) or 'none'}")
    for line in facts["violations"]:
        print(f"VIOLATION: {line}")
    return 1 if facts["violations"] else 0


def run_hook():
    """Exit 2 tells Claude Code to refuse the edit and shows it the reason."""
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or ".").resolve()
    # Read bytes: on Windows, text stdin uses the system code page and fails on characters like ”.
    tool_input = json.loads(sys.stdin.buffer.read().decode("utf-8")).get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    try:
        path = (root / target).resolve().relative_to(root).as_posix()
    except ValueError:
        return 0  # outside the repo: the deny rules cover that, not this hook
    config = json.loads((root / CONFIG).read_text(encoding="utf-8"))
    allowed = [
        item.strip() for item in os.environ.get("WF_ALLOW_PROTECTED", "").split(",") if item.strip()
    ]
    if matches(path, config.get("protected", [])) and not matches(path, allowed):
        print(
            f"{path} is a protected file (.github/pr-guard.json), and this session's brief does "
            "not allow it. Do not change it another way. Record it under Deviations, or stop and "
            "ask if the task needs it.",
            file=sys.stderr,
        )
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    checker = commands.add_parser("check")
    checker.add_argument("--base", required=True)
    checker.add_argument("--head", default="HEAD")
    checker.add_argument("--repo", default=".")
    commands.add_parser("hook")
    args = parser.parse_args()
    return run_hook() if args.command == "hook" else run_check(args)


if __name__ == "__main__":
    sys.exit(main())
