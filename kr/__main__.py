"""The only commands the coordinator runs: python -m kr <command>."""
import argparse, json, sys

from . import flow, views
from .store import Game, RuleError


def main(argv=None):
    p = argparse.ArgumentParser(prog="kr")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("open", "next", "done", "commit"):
        sub.add_parser(name)
    a = sub.add_parser("apply"); a.add_argument("faction"); a.add_argument("phase")
    r = sub.add_parser("rule"); r.add_argument("queue_id", type=int); r.add_argument("decision")
    r.add_argument("rationale"); r.add_argument("--changes")
    i = sub.add_parser("intel"); i.add_argument("faction"); i.add_argument("text")
    i.add_argument("--source", required=True); i.add_argument("--reliability", required=True)
    n = sub.add_parser("news"); n.add_argument("text"); n.add_argument("--to", nargs="+", default=["all"])
    k = sub.add_parser("park"); k.add_argument("message_id"); k.add_argument("reason")
    s = sub.add_parser("show"); s.add_argument("what", choices=["state", "events", "messages", "status"])
    args = p.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        game = Game()
        if args.cmd in ("open", "apply", "rule", "done", "commit") and ((game.runtime / "HALT.txt").exists()
                                                                    or (game.runtime / "pending.json").exists()):
            raise RuleError("HALTED: a faction call failed or was never verified. Stop.")
        if args.cmd == "open":
            flow.open_turn(game); print(flow.next_instruction(game))
        elif args.cmd == "next":
            print(flow.next_instruction(game))
        elif not game.state:
            raise RuleError("No turn is open. Run: python -m kr open")
        elif args.cmd == "apply":
            print(flow.apply(game, args.faction, args.phase)); print(flow.next_instruction(game))
        elif args.cmd == "rule":
            print(flow.rule(game, args.queue_id, args.decision, args.rationale, args.changes)); print(flow.next_instruction(game))
        elif args.cmd == "intel":
            flow.intel(game, args.faction, args.text, args.source, args.reliability); print("Recorded.")
        elif args.cmd == "news":
            flow.news(game, args.text, args.to); print("Recorded.")
        elif args.cmd == "park":
            game.state["parked"].append(args.message_id)
            game.event("referee", "diplomacy", f"Thread {args.message_id} parked: {args.reason}"); game.save()
            print(flow.next_instruction(game))
        elif args.cmd == "done":
            flow.done(game); print(flow.next_instruction(game))
        elif args.cmd == "commit":
            print(flow.commit(game))
        elif args.what == "state":
            print(json.dumps({k: v for k, v in game.state.items() if k not in ("reasoning", "dice")}, indent=1, ensure_ascii=False))
        elif args.what == "events":
            print("\n".join(f"{e['id']} [{', '.join(e['to'])}] {e['text']}" for e in game.state["events"]) or "none")
        elif args.what == "messages":
            print("\n".join(f"{m['id']} T{m['turn']} {m['from']} > {', '.join(m['to'])}: {m['text']}" for m in game.state["messages"]) or "none")
        else:
            print(views.status(game))
    except RuleError as exc:
        print(f"REFUSED: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
