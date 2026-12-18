import importlib.util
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
        ), patch.object(runner, "resolve_executable", return_value="cursor-agent"):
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
                        self.assertTrue(stdin)
                        self.assertEqual(fmt, "text")
                        self.assertEqual(args, ["cursor-agent", "--print", "--mode", "ask",
                                                "--output-format", "text", "--model", model])

    def test_no_standalone_fallback_or_cursor_write(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            runner, "effective_playbooks_path", return_value=runner.bundled_playbooks_path()
        ), patch.object(runner, "available_builtin_providers", return_value=["claude", "agy"]):
            path = Path(directory)
            for provider, error in [("auto", "no unconserved"), ("cursor", "ask mode")]:
                plan = {"version": 1, "workers": [{
                    "id": "edit", "provider": provider, "mode": "write",
                    "cwd": str(ROOT), "task": "Edit one file.",
                }]}
                with self.assertRaisesRegex(runner.PlanError, error):
                    runner.validate_plan(plan, path / "plan.json", policy_path=path / "policy.json")
