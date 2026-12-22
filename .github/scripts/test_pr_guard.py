"""Tests for pr_guard.py, on a throwaway git repo. Run: python3 .github/scripts/test_pr_guard.py"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GUARD = Path(__file__).with_name("pr_guard.py")
RULES = {
    "append_only": ["docs/decisions.md"],
    "settings": ".claude/settings.json",
    "tests": {"*.py": "^def test_"},
    "needs_decision": {
        "files": ["docs/plan.md"],
        "decisions": "docs/decisions.md",
        "header": "^## D\\d+ ",
    },
    "protected": ["docs/plan.md"],
}


def settings(*deny: str) -> str:
    return json.dumps({"permissions": {"deny": list(deny)}})


class PrGuard(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        self.git("init", "-q", "-b", "main")
        self.commit(
            {
                ".github/pr-guard.json": json.dumps(RULES),
                "docs/decisions.md": "## D1 one\n",
                "docs/plan.md": "plan\n",
                "test_a.py": "def test_a(): ...\ndef test_b(): ...\n",
                ".claude/settings.json": settings("Bash(rm *)", "Read(./.env)"),
            }
        )
        self.git("switch", "-q", "-c", "work")

    def git(self, *args: str) -> None:
        identity = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
        subprocess.run(["git", *identity, *args], cwd=self.repo, check=True)

    def commit(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")

    def check(self, files: dict[str, str]) -> subprocess.CompletedProcess[str]:
        self.commit(files)
        command = [sys.executable, str(GUARD), "check", "--base", "main"]
        return subprocess.run(command, cwd=self.repo, capture_output=True, text=True)

    def hook(self, path: str, allowed: str = "") -> int:
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.repo), "WF_ALLOW_PROTECTED": allowed}
        call = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": path}})
        command = [sys.executable, str(GUARD), "hook"]
        return subprocess.run(
            command, input=call, env=env, capture_output=True, text=True
        ).returncode

    def test_normal_pr_passes(self) -> None:
        done = self.check({"app.py": "x = 1\n", "docs/decisions.md": "## D1 one\n## D2 two\n"})
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_editing_an_append_only_file_fails(self) -> None:
        done = self.check({"docs/decisions.md": "## D1 edited\n"})
        self.assertEqual(done.returncode, 1)
        self.assertIn("append-only", done.stdout)

    def test_a_file_that_needs_a_decision_fails_without_one(self) -> None:
        self.assertIn("without a new entry", self.check({"docs/plan.md": "tuned\n"}).stdout)

    def test_a_new_decision_allows_it(self) -> None:
        done = self.check({"docs/plan.md": "x\n", "docs/decisions.md": "## D1 one\n## D2 two\n"})
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_removed_deny_rule_fails(self) -> None:
        done = self.check({".claude/settings.json": settings("Bash(rm *)")})
        self.assertIn("loses deny rule(s): Read(./.env)", done.stdout)

    def test_fewer_tests_fail(self) -> None:
        self.assertIn("fell from 2 to 1", self.check({"test_a.py": "def test_a(): ...\n"}).stdout)

    def test_a_pr_cannot_loosen_its_own_rules(self) -> None:
        done = self.check({".github/pr-guard.json": "{}", "docs/decisions.md": "gone\n"})
        self.assertIn("append-only", done.stdout)

    def test_hook_blocks_protected_files_unless_allowed(self) -> None:
        plan = str(self.repo / "docs/plan.md")
        self.assertEqual(self.hook(plan), 2)
        self.assertEqual(self.hook(plan, "docs/plan.md"), 0)
        self.assertEqual(self.hook(str(self.repo / "app.py")), 0)

    def test_hook_reads_utf8_when_the_system_encoding_is_not(self) -> None:
        call = {"tool_input": {"file_path": "docs/plan.md", "new_string": "a \u201d quote"}}
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.repo), "PYTHONUTF8": "0"}
        env.update({"PYTHONIOENCODING": "cp1252", "WF_ALLOW_PROTECTED": ""})  # Windows defaults
        done = subprocess.run(
            [sys.executable, str(GUARD), "hook"],
            input=json.dumps(call, ensure_ascii=False).encode("utf-8"),
            env=env,
            capture_output=True,
        )
        self.assertEqual(done.returncode, 2, done.stderr)

    def test_hook_checks_notebooks(self) -> None:
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.repo), "WF_ALLOW_PROTECTED": ""}
        call = json.dumps({"tool_input": {"notebook_path": "docs/plan.md"}})
        command = [sys.executable, str(GUARD), "hook"]
        done = subprocess.run(command, input=call, env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
