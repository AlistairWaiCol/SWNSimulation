"""SubagentStop: save the faction's reply and list the tool calls in its transcript."""
import json, pathlib, sys

LOGS = pathlib.Path(__file__).resolve().parent.parent / "runtime" / "logs"
data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
kind = data.get("agent_type") or ""
if not kind.startswith("faction-"):
    sys.exit(0)
agent = data.get("agent_id", "unknown")
reply = data.get("last_assistant_message") or ""
for sub in ("replies", "reports"):
    (LOGS / sub).mkdir(parents=True, exist_ok=True)

problem = None
try:
    path = pathlib.Path(data["agent_transcript_path"]).expanduser()
    for line in path.read_text(encoding="utf-8").splitlines():
        content = (json.loads(line).get("message") or {}).get("content")
        for part in content if isinstance(content, list) else []:
            if part.get("type") == "tool_use" and part.get("name") == "SubagentHandback":
                reply = (part.get("input") or {}).get("message") or reply
except Exception as exc:
    problem = f"transcript not checked: {exc!r}"

(LOGS / "replies" / f"{agent}.md").write_text(reply, encoding="utf-8")
report = {"agent": kind, "agent_id": agent, "transcript": data.get("agent_transcript_path"), "problem": problem}
target = LOGS / "reports" / f"{agent}.json"
partial = target.with_suffix(".tmp")
partial.write_text(json.dumps(report), encoding="utf-8")
partial.replace(target)  # rename, so report.py never reads a half-written file
