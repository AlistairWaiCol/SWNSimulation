"""PreToolUse for faction agents: log the attempt, then refuse it.

SubagentHandback only returns the faction's answer to the coordinator, so it is logged and allowed.
"""
import json, pathlib, sys, time

RUNTIME = pathlib.Path(__file__).resolve().parent.parent / "runtime"
data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
if not str(data.get("agent_type", "")).startswith("faction-"):
    sys.exit(0)
allowed = data.get("tool_name") == "SubagentHandback"
entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "agent": data.get("agent_type"), "agent_id": data.get("agent_id"),
         "tool": data.get("tool_name"), "input": data.get("tool_input"), "outcome": "allowed" if allowed else "blocked"}
(RUNTIME / "logs").mkdir(parents=True, exist_ok=True)
with open(RUNTIME / "logs" / "access.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(entry) + "\n")
if not allowed:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                      "permissionDecisionReason": "Faction agents have no file or tool access. This attempt was logged."}}))
