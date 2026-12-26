"""PreToolUse on Agent: only faction calls are allowed, and the engine writes the briefing.

The coordinator sends a token; this swaps in the briefing, so briefing text never passes through the coordinator.
"""
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "runtime"


def refuse(why):
    print(why, file=sys.stderr)
    sys.exit(2)


def main():
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    if data.get("agent_id"):
        refuse("Agents cannot start other agents.")
    call = data.get("tool_input", {})
    kind = call.get("subagent_type", "")
    if not kind.startswith("faction-"):
        refuse("Only faction agents may be called here.")
    m = re.fullmatch(r"BRIEFING ([a-z0-9_-]+) (declare|open|reply|action)", call.get("prompt", "").strip())
    if not m:
        refuse("Faction calls take exactly the BRIEFING token that 'python -m kr next' gives.")
    fid, phase = m.groups()
    if (RUNTIME / "HALT.txt").exists():
        refuse("HALTED: see runtime/HALT.txt. Stop.")

    sys.path.insert(0, str(ROOT))
    from kr import flow, views
    from kr.store import Game, write_json, write_text

    game = Game(ROOT)
    if not game.state or flow.step(game) != ("faction", fid, phase):
        refuse("That is not the next step. Run: python -m kr next")
    if game.faction(fid)["slot"] != kind:
        refuse(f"The briefing for {fid} cannot go to {kind}.")
    text = views.briefing(game, fid, phase)
    views.check_briefing(game, fid, text)

    RUNTIME.mkdir(exist_ok=True)
    try:
        with open(RUNTIME / "pending.json", "x", encoding="utf-8") as f:
            json.dump({"id": data["tool_use_id"], "faction": fid, "phase": phase, "turn": game.state["turn"]}, f)
    except FileExistsError:
        refuse("HALTED: the previous faction call was never verified. Stop.")
    n = len(list((RUNTIME / "briefings").glob("*.md"))) + 1
    write_text(RUNTIME / "briefings" / f"{n:02}-{fid}-{phase}.md", text)

    new = {"description": "turn", "subagent_type": kind, "prompt": text, "run_in_background": False}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": new}}))


try:
    main()
except SystemExit:
    raise
except Exception as exc:
    refuse(f"The briefing could not be built: {exc!r}. Stop and report this.")
