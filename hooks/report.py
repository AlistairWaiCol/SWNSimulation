"""PostToolUse on Agent: verify the faction call and release the reply to the engine, or halt."""
import json, pathlib, sys, time

RUNTIME = pathlib.Path(__file__).resolve().parent.parent / "runtime"
LOGS = RUNTIME / "logs"
# Keep below the hook's timeout in .claude/settings.json. If the hook is killed
# anyway, pending.json stays behind and brief.py and gate.py refuse.
WAIT = 200


def verify(data, kind):
    """Return (attempted tools, problems, pending record, reply text)."""
    response = data.get("tool_response")
    agent = response.get("agentId") if isinstance(response, dict) else None
    marker = RUNTIME / "pending.json"
    pending = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else None
    if not pending or pending["id"] != data.get("tool_use_id"):
        return [], ["no matching briefing record"], None, ""
    if not agent:
        return [], ["the call returned no agent id"], pending, ""
    record = LOGS / "reports" / f"{agent}.json"
    deadline = time.time() + WAIT
    while not record.is_file() and time.time() < deadline:
        time.sleep(1)
    if not record.is_file():
        return [], ["access report missing or timed out"], pending, ""

    r = json.loads(record.read_text(encoding="utf-8"))
    problems = []
    if r.get("agent_id") != agent or r.get("agent") != kind:
        problems.append("access report is for a different agent")
    if r.get("problem"):
        problems.append(r["problem"])
    saved = LOGS / "replies" / f"{agent}.md"
    reply = saved.read_text(encoding="utf-8") if saved.is_file() else ""
    if not reply.strip():
        problems.append("no saved reply")

    log = LOGS / "access.jsonl"
    entries = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    blocked = [e["tool"] for e in entries if e.get("agent_id") == agent and e.get("outcome") == "blocked"]

    calls, errors, rejected = {}, {}, set()
    for line in pathlib.Path(r["transcript"]).expanduser().read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if (entry.get("attachment") or {}).get("type") == "mcp_instructions_delta":
            problems.append("connector instructions reached the faction")
        content = (entry.get("message") or {}).get("content")
        for part in content if isinstance(content, list) else []:
            if part.get("type") == "tool_use":
                calls[part["id"]] = part.get("name")
            elif part.get("type") == "tool_result":
                errors[part.get("tool_use_id")] = bool(part.get("is_error"))
                if "<tool_use_error>" in str(part.get("content")):
                    rejected.add(part.get("tool_use_id"))

    for call, tool in calls.items():
        if tool == "SubagentHandback":
            if errors.get(call):
                problems.append("the reply handback failed")
        elif tool == "ExitWorktree" and call in rejected:
            continue  # the faction's one harmless tool refused the call before it ran
        elif errors.get(call) is not True:
            problems.append(f"{tool} was not shown to be blocked")
        elif tool not in blocked:
            problems.append(f"blocked {tool} call is missing from the access log")
    return list(calls.values()), sorted(set(problems)), pending, reply


def halt(kind, problems):
    reason = f"HALT {kind}: {'; '.join(problems)}. Do not use this reply or continue."
    RUNTIME.mkdir(exist_ok=True)
    with open(RUNTIME / "HALT.txt", "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + reason + "\n")
    print(json.dumps({"continue": False, "stopReason": reason,
                      "hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": reason}}))


def main():
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    kind = data.get("tool_input", {}).get("subagent_type", "")
    if not kind.startswith("faction-"):
        return
    try:
        tools, problems, pending, reply = verify(data, kind)
        if not problems:
            name = f"{pending['faction']}-{pending['phase']}-T{pending['turn']}.md"
            (RUNTIME / "replies").mkdir(exist_ok=True)
            (RUNTIME / "replies" / name).write_text(reply, encoding="utf-8")
            (RUNTIME / "pending.json").unlink()
    except Exception as exc:
        tools, problems = [], [f"access report could not be verified: {exc!r}"]
    if problems:
        halt(kind, problems)
        return
    note = f"ACCESS REPORT {kind}: verified. Tool calls: {tools or 'no attempts'}."
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": note}}))


main()
