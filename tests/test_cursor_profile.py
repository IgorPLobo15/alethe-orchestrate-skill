import importlib.util
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fork_runner", ROOT / "skills/alethe/scripts/orchestrate.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class CursorProfileTest(unittest.TestCase):
    def test_models_and_cursor_command(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            runner, "effective_playbooks_path", return_value=runner.bundled_playbooks_path()
        ), patch.object(runner, "resolve_executable", return_value="cursor-agent"), patch.dict(
            os.environ, {"ALETHE_CURSOR_TRUST_ROOT": ""}
        ):
            path = Path(directory).resolve()
            policy = path / "policy.json"
            settings = runner.playbook_settings(policy)
            self.assertEqual(settings["providers"], ["codex", "cursor"])
            self.assertEqual(len(set(settings["models"]["codex"])), 9)
            for tier, codex, cursor in [
                ("cheap", "gpt-6-luna", "gemini-3.5-flash"),
                ("standard", "gpt-6.2-sol", "claude-sonnet-5-thinking-high"),
                ("strong", "gpt-6.3-astra", "claude-opus-5-thinking-high"),
            ]:
                for provider, model in [("codex", codex), ("cursor", cursor)]:
                    self.assertIn(model, settings["models"][provider])
                    plan = {"version": 1, "workers": [{
                        "id": "review", "provider": provider, "tier": tier,
                        "cwd": str(ROOT), "task": "Read & review.\nReport.",
                    }]}
                    worker = runner.validate_plan(plan, path / "plan.json", policy_path=policy)["workers"][0]
                    self.assertEqual(worker["model"], model)
                    if provider == "cursor":
                        self.assertIsNone(worker["effort"])
                        args, stdin, fmt, _ = runner.build_invocation(worker, ROOT, path, {}, threading.Lock(), 60)
                        self.assertFalse(stdin)
                        self.assertTrue(worker["verifyReadOnly"])
                        self.assertEqual(fmt, "text")
                        self.assertEqual(args, ["cursor-agent", "--print", "--output-format", "text",
                                                "--mode", "ask", "--model", model, "--", worker["task"]])

    def test_cursor_write_isolated_and_trust_scoped_to_checkout(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            runner, "effective_playbooks_path", return_value=runner.bundled_playbooks_path()
        ), patch.object(runner, "resolve_executable", return_value="cursor-agent"):
            path = Path(directory)
            plan = {"version": 1, "workers": [{
                "id": "edit", "provider": "cursor", "mode": "write", "isolate": False,
                "cwd": str(ROOT), "task": "--force\nEdit a & b.",
            }]}
            worker = runner.validate_plan(plan, path / "plan.json", policy_path=path / "policy.json")["workers"][0]
            self.assertTrue(worker["isolate"])
            self.assertFalse(worker["verifyReadOnly"])
            for trusted in (ROOT, path):
                with patch.dict(os.environ, {"ALETHE_CURSOR_TRUST_ROOT": str(trusted)}):
                    args, stdin, _, _ = runner.build_invocation(worker, path, path, {}, threading.Lock(), 60)
                    self.assertFalse(stdin)
                    self.assertNotIn("--mode", args)
                    self.assertNotIn("--force", args)
                    self.assertEqual("--trust" in args, trusted == ROOT)
                    self.assertEqual(args[-2:], ["--", worker["task"]])

    def test_windows_cursor_launcher_uses_latest_complete_build(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runner, "is_batch_file", return_value=True):
            folder = Path(directory)
            for version in ("2026.9.1-abc", "2026.10.1-01-02-03-abc", "2026.11.1-def"):
                build = folder / "versions" / version
                build.mkdir(parents=True)
                (build / "node.exe").touch()
                if not version.endswith("def"):
                    (build / "index.js").touch()
            expected = folder / "versions" / "2026.10.1-01-02-03-abc"
            self.assertEqual(runner.cursor_launch(str(folder / "cursor-agent.cmd")),
                             [str(expected / "node.exe"), str(expected / "index.js")])

    def test_no_standalone_fallback(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            runner, "effective_playbooks_path", return_value=runner.bundled_playbooks_path()
        ), patch.object(runner, "available_builtin_providers", return_value=["claude", "agy"]):
            path = Path(directory)
            plan = {"version": 1, "workers": [{
                "id": "edit", "provider": "auto", "mode": "write",
                "cwd": str(ROOT), "task": "Edit one file.",
            }]}
            with self.assertRaisesRegex(runner.PlanError, "no unconserved"):
                runner.validate_plan(plan, path / "plan.json", policy_path=path / "policy.json")
