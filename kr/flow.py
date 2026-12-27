"""The turn: open, say what comes next, apply replies, referee commands, commit."""
import copy, json, re, secrets, shutil

from . import actions, combat, views
from .store import ATTRS, RuleError, digest, max_hp, read_json, write_json, write_text

TRIES = 3


def first_state(game):
    """Turn -1: built from setup.json, before anyone has declared anything."""
    setup = read_json(game.records / "setup.json")
    game.state = {"turn": -1, "asset_no": 0, "queue_no": 0, "rolls": 0, "seed": "", "dice": [], "events": [],
                  "factions": {}, "assets": [], "systems": setup["systems"],
                  "messages": [], "news": [], "rulings": [], "permissions": [], "taught": [], "commitments": [],
                  "referee_queue": [], "errors": {}, "done": [], "order": [], "phase": "", "parked": []}
    for fid, f in setup["factions"].items():
        game.state["factions"][fid] = dict(
            name=f["name"], slot=f["slot"], dossier=f.get("dossier"), force=f["force"], cunning=f["cunning"],
            wealth=f["wealth"], hp=0, faccreds=f.get("faccreds", 0), xp=0, homeworld=f["homeworld"], tags=f["tags"],
            goal=None, goals_completed=[], success_criteria="", strategy="", posture="", memory="", standing_orders={},
            intel=[], log=[], alive=True, moving=None, seizing=None, attacked_this_turn=False, used_bonus_die=False)
        game.state["factions"][fid]["hp"] = max_hp(f)
        for name in f["assets"]:
            game.new_asset(fid, name, f["homeworld"], inactive=False)
        actions.new_base(game, fid, f["homeworld"], max_hp(f))["inactive"] = False
    return game.state


def open_turn(game):
    if game.state:
        raise RuleError("A turn is already open. Run: python -m kr next")
    if (game.runtime / "PAUSE").exists():
        raise RuleError("Paused: remove runtime/PAUSE to continue.")
    previous = game.committed()
    game.state = previous or first_state(game)
    s = game.state
    s.update(turn=s["turn"] + 1, seed=secrets.token_hex(8), rolls=0, dice=[], events=[], done=[], errors={},
             referee_queue=[], parked=[], exchanges={})
    for f in s["factions"].values():
        f["used_bonus_die"] = False
    living = game.living()
    if s["turn"] == 0:
        s["order"], s["phase"] = living, "declare"
    else:
        sides = max(6, len(living))
        first = game.roll(f"1d{sides}", "initiative")
        while first > len(living):
            first = game.roll(f"1d{sides}", "initiative reroll")
        s["order"], s["phase"] = living[first - 1:] + living[:first - 1], "open"
    shutil.rmtree(game.runtime / "replies", ignore_errors=True)
    game.save()


def reply_path(game, fid, phase):
    return game.runtime / "replies" / f"{fid}-{phase}-T{game.state['turn']}.md"


def waiting_replies(game):
    """Factions holding a message that asks for an answer they have not yet given."""
    s = game.state
    out = []
    for fid in s["order"]:
        if not game.faction(fid)["alive"] or s["exchanges"].get(fid, 0) >= 6:
            continue
        last_spoke = max((i for i, m in enumerate(s["messages"]) if m["from"] == fid), default=-1)
        asked = any(fid in m["to"] and m["reply_wanted"] and m["turn"] == s["turn"] and m["id"] not in s["parked"]
                    and i > max(last_spoke, s.get("answered", {}).get(fid, -1))
                    for i, m in enumerate(s["messages"]))
        if asked:
            out.append(fid)
    return out


def step(game):
    """Return (kind, faction, phase) for what must happen next."""
    s = game.state
    if not s:
        return "open", None, None
    if s["referee_queue"]:
        return "queue", None, None
    phase = s["phase"]
    if phase in ("declare", "open"):
        left = [f for f in s["order"] if f not in s["done"] and game.faction(f)["alive"]]
        if left:
            return "faction", left[0], phase
        s["phase"], s["done"] = ("referee", []) if phase == "declare" else ("reply", [])
        game.save()
        return step(game)
    if phase == "reply":
        waiting = waiting_replies(game)
        if waiting:
            return "faction", waiting[0], "reply"
        s["phase"], s["done"] = "action", []
        game.save()
        return step(game)
    if phase == "action":
        left = [f for f in s["order"] if f not in s["done"] and game.faction(f)["alive"]]
        if left:
            return "faction", left[0], "action"
        s["phase"] = "referee"
        game.save()
    return ("referee" if s["phase"] == "referee" else "commit"), None, None


def next_instruction(game):
    kind, fid, phase = step(game)
    if kind == "open":
        return "Run: python -m kr open"
    if kind == "queue":
        lines = [f"  {q['id']}. [{q['faction']}] {q['text']}" for q in game.state["referee_queue"]]
        return ("Rule on each item. Record it with: python -m kr rule QUEUE_ID \"decision\" \"rationale\" "
                "[--changes runtime/work/changes.json]\n" + "\n".join(lines))
    if kind == "faction":
        if reply_path(game, fid, phase).exists():
            return f"Run: python -m kr apply {fid} {phase}"
        slot = game.faction(fid)["slot"]
        return (f"Call the Agent tool once: subagent_type \"{slot}\", description \"turn\", prompt exactly "
                f"\"BRIEFING {fid} {phase}\". Then run: python -m kr next")
    if kind == "referee":
        return ("Referee phase. Read: python -m kr show events. Add intelligence, news or events only where the fiction "
                "justifies them (kr intel, kr news, kr rule). Then run: python -m kr done")
    return "Run: python -m kr commit"


def parse_reply(text):
    blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    raw = blocks[-1] if blocks else text[text.find("{"):text.rfind("}") + 1]
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise RuleError(f"No readable JSON object in the reply: {exc}")
    if not isinstance(data, dict):
        raise RuleError("The reply must be one JSON object.")
    return data


def send(game, fid, messages):
    for m in messages or []:
        to = m.get("to")
        to = to if isinstance(to, list) else [to]
        if "public" in to:  # accepted alone or inside a list
            to = [f for f in game.living() if f != fid] + [t for t in to if t == "referee"]
        if not to or any(t != "referee" and (t not in game.state["factions"] or t == fid) for t in to):
            raise RuleError("A message needs 'to': faction ids, \"referee\" or \"public\".")
        text = str(m.get("text", ""))[:2000]
        if not text:
            raise RuleError("A message needs text.")
        game.state["messages"].append({"id": f"M{len(game.state['messages']) + 1}", "turn": game.state["turn"], "from": fid,
                                       "to": to, "type": str(m.get("type", "information")), "text": text,
                                       "reply_wanted": bool(m.get("reply_wanted"))})
        if "referee" in to:
            game.refer(fid, f"Question or request to the referee: {text}")


def remember(game, fid, reply):
    faction = game.faction(fid)
    contest, plan = game.endgame(), reply.get("strategy")
    if (contest and game.state["turn"] == contest.get("rethink_turn") and not faction.get("rethought")
            and isinstance(plan, str) and plan.strip()):
        faction["strategy"], faction["rethought"] = plan[:4000], True
    if isinstance(reply.get("memory"), str) and reply["memory"].strip():
        faction["memory"] = " ".join(reply["memory"].split()[:1500])
    orders = reply.get("standing_orders")
    if isinstance(orders, dict):
        allowed = {"defence_order", "base_absorbs", "attack_new_bases", "oppose_seizure", "grant_permission_to", "unpaid_first"}
        faction["standing_orders"].update({k: v for k, v in orders.items() if k in allowed})


def perform(game, fid, phase, reply):
    faction = game.faction(fid)
    if phase == "declare":
        for key in ("success_criteria", "strategy", "posture"):
            if not str(reply.get(key, "")).strip():
                raise RuleError(f"{key} is required.")
            faction[key] = str(reply[key])[:4000]
        combat.adopt_goal(game, fid, reply.get("goal"), reply.get("goal_target"))
    remember(game, fid, reply)
    send(game, fid, reply.get("messages"))
    if phase != "action":
        return
    may_act = actions.start_of_turn(game, fid, reply)
    if reply.get("abandon_seizure"):
        faction["seizing"] = None
    if faction["moving"]:
        actions.progress_move(game, fid)
        may_act = False
    if may_act and faction["alive"]:
        order = reply.get("action") or {"type": "pass"}
        kind = order.get("type")
        if kind not in actions.ACTIONS:
            raise RuleError(f"Unknown action type: {kind}")
        if faction["seizing"] and kind != "seize":
            raise RuleError("While seizing a world your only action is seize, unless you abandon_seizure.")
        actions.ACTIONS[kind](game, fid, order)
    actions.check_seizure(game, fid)
    combat.end_of_turn_goals(game, fid)


def apply(game, fid, phase):
    kind, expected_fid, expected_phase = step(game)
    if kind != "faction" or (fid, phase) != (expected_fid, expected_phase):
        raise RuleError(f"That is not the next step. {next_instruction(game)}")
    path = reply_path(game, fid, phase)
    if not path.exists():
        raise RuleError("There is no verified reply for that call.")
    text = path.read_text(encoding="utf-8")
    path.unlink()
    before = copy.deepcopy(game.state)
    key = f"{fid}:{phase}"
    try:
        reply = parse_reply(text)
        perform(game, fid, phase, reply)
    except (RuleError, TypeError, KeyError, ValueError, AttributeError) as exc:
        game.state = before
        tries = before["errors"].get(key + ":n", 0) + 1
        before["errors"][key + ":n"] = tries
        before["errors"][key] = str(exc)
        if tries < TRIES:
            game.save()
            return f"Rejected ({tries} of {TRIES}): {exc}"
        game.event(fid, "no-action", "No valid reply this step; nothing was done.", [fid])
        if phase == "action":
            actions.start_of_turn(game, fid, {})
        reply = {}
    game.state["reasoning"] = game.state.get("reasoning", [])
    game.state["reasoning"].append({"turn": game.state["turn"], "faction": fid, "phase": phase, "reply": reply})
    if phase == "reply":
        game.state["exchanges"][fid] = game.state["exchanges"].get(fid, 0) + 1
        game.state.setdefault("answered", {})[fid] = len(game.state["messages"]) - 1
    else:
        game.state["done"].append(fid)
    game.save()
    return "Applied."


# ---- referee commands --------------------------------------------------------------
def change(game, c):
    """The only ways a ruling can alter the state."""
    op = c.get("op")
    if op == "faccreds":
        f = game.faction(c["faction"])
        f["faccreds"] = max(0, f["faccreds"] + int(c["amount"]))
    elif op == "damage":
        combat.damage_asset(game, game.asset(c["asset"]), int(c["amount"]), c.get("source") or game.asset(c["asset"])["owner"])
    elif op == "faction_hp":
        f = game.faction(c["faction"])
        f["hp"] = min(max_hp(f), f["hp"] + int(c["amount"]))
        if f["hp"] <= 0:
            combat.eliminate(game, c["faction"])
    elif op == "set_asset":
        a = game.asset(c["asset"])
        for key in ("system", "hp", "stealthed", "disabled", "owner", "inactive"):
            if key in c:
                a[key] = c[key]
    elif op == "add_asset":
        game.new_asset(c["faction"], c["name"], c["system"])
    elif op == "remove_asset":
        combat.destroy(game, game.asset(c["asset"]))
    elif op == "set_system":
        s = game.system(c["system"])
        for key in ("government", "tl", "inhabited", "large", "attitude"):
            if key in c:
                s[key] = c[key]
    elif op == "permission":
        game.state["permissions"].append([c["faction"], c["system"]])
    elif op == "add_faction":
        fid = c["id"]
        ratings = {a: int(c[a]) for a in ATTRS}
        slots = {f["slot"] for f in game.state["factions"].values() if f["alive"]}
        free = [f"faction-{x}" for x in "abcde" if f"faction-{x}" not in slots]
        base = copy.deepcopy(next(iter(game.state["factions"].values())))
        base.update(ratings, name=c["name"], slot=free[0] if free else "faction-minor", dossier=c.get("dossier"),
                    homeworld=c["homeworld"], tags=c.get("tags", []), faccreds=0, xp=0, goal=None, goals_completed=[],
                    success_criteria="", strategy="", posture="", memory="", standing_orders={}, intel=[], log=[],
                    alive=True, moving=None, seizing=None)
        base["hp"] = max_hp(base)
        game.state["factions"][fid] = base
        for name in c.get("assets", []):
            game.new_asset(fid, name, c["homeworld"])
        actions.new_base(game, fid, c["homeworld"], base["hp"])
    else:
        raise RuleError(f"Unknown change: {op}")


def rule(game, queue_id, decision, rationale, changes_file=None):
    """Record a ruling. queue_id 0 means the referee's own initiative."""
    item = next((q for q in game.state["referee_queue"] if q["id"] == queue_id), None)
    if queue_id and not item:
        raise RuleError("No such queued item.")
    before = copy.deepcopy(game.state)
    try:
        for c in read_json(changes_file) if changes_file else []:
            change(game, c)
    except (RuleError, KeyError, ValueError, TypeError) as exc:
        game.state = before
        raise RuleError(f"Nothing changed: {exc}")
    n = len(game.state["rulings"]) + 1
    game.state["rulings"].append({"n": n, "turn": game.state["turn"], "question": item["text"] if item else "Referee initiative.",
                                  "decision": decision, "rationale": rationale,
                                  "changes": read_json(changes_file) if changes_file else []})
    if item:
        game.state["referee_queue"] = [q for q in game.state["referee_queue"] if q["id"] != queue_id]
        if item["faction"] in game.state["factions"]:
            game.event("referee", "ruling", f"Referee on your request: {decision}", [item["faction"]])
    game.save()
    return f"Recorded R-{n:03}."


def intel(game, fid, text, source, reliability):
    game.faction(fid)["intel"].append({"turn": game.state["turn"], "text": text, "source": source, "reliability": reliability})
    game.save()


def news(game, text, to):
    for t in to:
        if t != "all":
            game.faction(t)
    game.state["news"].append({"turn": game.state["turn"], "text": text, "to": to})
    game.save()


def done(game):
    if step(game)[0] != "referee":
        raise RuleError(next_instruction(game))
    game.state["phase"] = "commit"
    game.save()


# ---- commit -------------------------------------------------------------------------
def check(game):
    s = game.state
    for fid, f in s["factions"].items():
        if f["faccreds"] < 0 or f["hp"] > max_hp(f) or (f["alive"] and f["hp"] <= 0):
            raise RuleError(f"Invariant broken for {fid}: FacCreds or HP.")
    ids = [a["id"] for a in s["assets"]]
    bases = [(a["owner"], a["system"]) for a in s["assets"] if a["name"] == "Base of Influence"]
    if len(ids) != len(set(ids)) or len(bases) != len(set(bases)):
        raise RuleError("Invariant broken: duplicate asset or second Base on a world.")
    if any(a["owner"] not in s["factions"] or a["system"] not in s["systems"] or a["hp"] <= 0 for a in s["assets"]):
        raise RuleError("Invariant broken: an asset is orphaned, lost or dead.")


def commit(game):
    if step(game)[0] != "commit":
        raise RuleError(next_instruction(game))
    check(game)
    s = game.state
    name = f"T{s['turn']:03}"
    final = game.records / "turns" / name
    if final.exists():
        current = game.records / "CURRENT.json"
        if current.exists() and read_json(current)["turn_dir"] == name:
            raise RuleError(f"{name} is already committed.")
        shutil.rmtree(final)  # left by an interrupted commit; the pointer never named it
    for fid, f in s["factions"].items():  # each faction keeps what it learned this turn
        f["log"] = (f["log"] + [e for e in s["events"] if fid in e["to"] or "all" in e["to"]])[-60:]
    reasoning, events, dice = s.pop("reasoning", []), s["events"], s["dice"]
    report = views.turn_report(game)
    staging = game.runtime / "staging" / name
    shutil.rmtree(staging, ignore_errors=True)
    s["events"], s["dice"] = [], []
    write_json(staging / "state.json", s)
    write_text(staging / "events.jsonl", "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events))
    write_json(staging / "replies.json", reasoning)
    write_json(staging / "dice.json", dice)
    sent = game.runtime / "briefings"
    if sent.exists():
        shutil.copytree(sent, staging / "briefings")
    final.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(staging, final)
    fingerprint = digest(final / "state.json")
    if fingerprint != digest(staging / "state.json"):
        raise RuleError("The committed copy does not match. Nothing was committed.")
    write_json(game.records / "CURRENT.json", {"turn": s["turn"], "turn_dir": name, "sha256": fingerprint})
    write_text(game.project / "04 - Turn Reports" / f"{name} - Report.md", report)
    write_text(game.records / "STATUS.md", views.status(game))
    write_text(game.records / "RULINGS.md", "# Rulings\n\n" + "".join(
        f"## R-{r['n']:03} (turn {r['turn']})\n\nQuestion: {r['question']}\n\nDecision: {r['decision']}\n\nWhy: {r['rationale']}\n\n"
        for r in s["rulings"]))
    for fid, f in s["factions"].items():
        write_text(game.project / "03 - Intelligence" / f"{f['name']}.md", f"# Intelligence received: {f['name']}\n\n" + "".join(
            f"- Turn {i['turn']}: {i['text']} (source: {i['source']}; {i['reliability']})\n" for i in f["intel"]))
    shutil.rmtree(staging)
    shutil.rmtree(sent, ignore_errors=True)
    game.work_file.unlink()
    game.state = None
    return f"Turn {s['turn']} committed."
