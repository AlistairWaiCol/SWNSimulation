"""Run turns unattended, one fresh coordinator session per turn, with no connectors.

  python run.py --turn-zero        declarations only (first launch)
  python run.py --turns 3          run the next three turns
"""
import argparse, json, os, pathlib, re, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
EXE = pathlib.Path.home() / ".local" / "bin" / "claude.exe"
LAST_TURN = 120
END = pathlib.Path.home() / ".kestrel" / "end.json"  # a drawn final turn, kept away from the project
# Fixed text: the instruction is visible to faction agents, so it must hold no game information.
PROMPT = "Run one turn, following CLAUDE.md."
ALLOWED = ["Agent", "Read", "Glob", "Grep", "Bash(python -m kr:*)", "Edit(./runtime/work/changes.json)"]


def halted():
    return (RUNTIME / "HALT.txt").exists() or (RUNTIME / "pending.json").exists()


def committed(project):
    pointer = project / "07 - Records" / "CURRENT.json"
    return json.loads(pointer.read_text(encoding="utf-8"))["turn"] if pointer.exists() else -1


def last_turn():
    return min(LAST_TURN, json.loads(END.read_text(encoding="utf-8"))["end_turn"]) if END.exists() else LAST_TURN


def one_turn(project, model):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
    command = [str(EXE), "-p", PROMPT, "--strict-mcp-config", "--permission-mode", "dontAsk",
               "--output-format", "stream-json", "--verbose", "--add-dir", str(project),
               "--allowedTools", *ALLOWED, "--disallowedTools", "mcp__*"]
    if model:
        command += ["--model", model]
    record = RUNTIME / "logs" / f"run-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    record.parent.mkdir(parents=True, exist_ok=True)
    checked = False
    with open(record, "w", encoding="utf-8") as out:
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   encoding="utf-8", errors="replace")
        for line in process.stdout:
            out.write(line)
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "system" and event.get("subtype") == "init":
                if event.get("mcp_servers") != []:
                    process.kill()
                    (RUNTIME / "HALT.txt").write_text(f"HALT: connectors at start: {event.get('mcp_servers')}\n", encoding="utf-8")
                    break
                checked = True
            elif event.get("type") == "result":
                print(event.get("result") or event.get("subtype"))
        process.wait()
    if not checked and not halted():
        print(f"The run did not start properly. See {record}")
    return checked and process.returncode == 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=int, default=0)
    parser.add_argument("--turn-zero", action="store_true")
    parser.add_argument("--model")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # summaries use characters cp1252 lacks
    if halted():
        sys.exit("Halted earlier. Read runtime/HALT.txt, then remove it and runtime/pending.json yourself.")
    version = subprocess.run([EXE, "--version"], capture_output=True, text=True).stdout
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", version)
    if not found or tuple(map(int, found.groups())) < (2, 1, 295):
        sys.exit(f"Claude Code 2.1.295 or later is needed; found {version.strip() or 'none'}. Run: claude update")
    project = pathlib.Path(json.loads((RUNTIME / "config.json").read_text(encoding="utf-8"))["project"])

    start = committed(project)
    if start < 0:
        if not args.turn_zero:
            sys.exit("Turn 0 has not run. It starts only with: python run.py --turn-zero")
        wanted = 1
    else:
        if start >= last_turn():
            sys.exit(f"The game ended after Turn {start}.")
        wanted = min(args.turns, last_turn() - start)
    for _ in range(wanted):
        before = committed(project)
        if (RUNTIME / "PAUSE").exists():
            sys.exit("Paused: remove runtime/PAUSE to continue.")
        ok = one_turn(project, args.model)
        if halted():
            sys.exit("HALTED. See runtime/HALT.txt")
        if not ok or committed(project) != before + 1:
            sys.exit(f"Stopped: turn {before + 1} was not committed. Run the same command again to resume it.")
        print(f"Turn {before + 1} committed.")
        if before + 1 == last_turn():
            print(f"The game has ended after Turn {before + 1}.")


if __name__ == "__main__":
    main()
