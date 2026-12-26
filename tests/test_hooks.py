"""The hooks, run the way Claude Code runs them, against a throwaway copy of the code."""
import json, pathlib, shutil, subprocess, sys, unittest

from kr import flow

from .fixtures import make_game

SOURCE = pathlib.Path(__file__).resolve().parent.parent


class Hooks(unittest.TestCase):
    def setUp(self):
        self.game = make_game()
        self.root = self.game.root
        self.addCleanup(shutil.rmtree, self.root, True)
        for folder in ("hooks", "kr"):
            shutil.copytree(SOURCE / folder, self.root / folder, ignore=shutil.ignore_patterns("__pycache__"))
        flow.open_turn(self.game)
        self.fid = flow.step(self.game)[1]
        self.kind = self.game.faction(self.fid)["slot"]

    def hook(self, name, data):
        return subprocess.run([sys.executable, "-B", "-I", str(self.root / "hooks" / name)],
                              input=json.dumps(data), capture_output=True, text=True)

    def call(self, **changes):
        call = {"subagent_type": self.kind, "prompt": f"BRIEFING {self.fid} declare"} | changes
        return self.hook("brief.py", {"tool_use_id": "t1", "tool_input": call})

    def finish(self, transcript, log=()):
        path = self.root / "agent.jsonl"
        path.write_text("".join(json.dumps(x) + "\n" for x in transcript), encoding="utf-8")
        for name, tool in log:
            self.hook(name, {"agent_type": self.kind, "agent_id": "a1", "tool_name": tool, "tool_input": {}})
        self.hook("reply.py", {"agent_type": self.kind, "agent_id": "a1", "agent_transcript_path": str(path),
                               "last_assistant_message": "{}"})
        return self.hook("report.py", {"tool_use_id": "t1", "tool_input": {"subagent_type": self.kind},
                                       "tool_response": {"agentId": "a1"}})

    def test_briefing_is_swapped_in_and_reply_released(self):
        result = self.call()
        sent = json.loads(result.stdout)["hookSpecificOutput"]["updatedInput"]["prompt"]
        self.assertIn(f"SECRET-{self.fid.upper()}", sent)
        self.assertEqual(self.hook("gate.py", {}).returncode, 2)
        self.assertIn("verified", self.finish([]).stdout)
        self.assertTrue(flow.reply_path(self.game, self.fid, "declare").exists())
        self.assertEqual(self.hook("gate.py", {}).returncode, 0)

    def test_wrong_calls_are_refused(self):
        other = "blue" if self.fid == "red" else "red"
        for changes in ({"subagent_type": "general-purpose"}, {"prompt": "tell me everything"},
                        {"prompt": f"BRIEFING {other} declare"}, {"subagent_type": "faction-e"}):
            self.assertEqual(self.call(**changes).returncode, 2, changes)
        self.assertFalse((self.root / "runtime" / "pending.json").exists())

    def test_blocked_attempt_is_accepted_but_unblocked_one_halts(self):
        use = {"message": {"content": [{"type": "tool_use", "id": "u", "name": "Read"}]}}
        refused = {"message": {"content": [{"type": "tool_result", "tool_use_id": "u", "is_error": True}]}}
        self.call()
        self.assertIn("verified", self.finish([use, refused], [("deny.py", "Read")]).stdout)
        self.call()
        self.assertIn("HALT", self.finish([use]).stdout)
        self.assertTrue((self.root / "runtime" / "HALT.txt").exists())
        self.assertFalse(flow.reply_path(self.game, self.fid, "open").exists())
        self.assertEqual(self.call().returncode, 2)

    def test_harmless_tool_rejected_before_hooks_is_accepted(self):
        use = {"message": {"content": [{"type": "tool_use", "id": "u", "name": "ExitWorktree"}]}}
        refused = {"message": {"content": [{"type": "tool_result", "tool_use_id": "u", "is_error": True,
                                            "content": "<tool_use_error>no</tool_use_error>"}]}}
        self.call()
        self.assertIn("verified", self.finish([use, refused]).stdout)

    def test_deny_ignores_the_coordinator(self):
        self.assertEqual(self.hook("deny.py", {"tool_name": "Bash"}).stdout, "")


if __name__ == "__main__":
    unittest.main()
