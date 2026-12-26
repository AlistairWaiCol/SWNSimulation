"""Attacks, damage, destruction, elimination and goals."""
from .store import ATTRS, RuleError

# Specials the engine applies itself; any other special that matters goes to the referee.
HANDLED = {"Blackmail", "Saboteurs", "Zealots", "Informers", "Base of Influence"}
REACTIONS = {"False Front", "Boltholes", "Medical Center", "Bank", "Book of Secrets", "Cracked Comms"}


def usable(a):
    return not (a["inactive"] or a["disabled"] or a["unpaid"])


def contest(game, attacker_faction, attr, defender_faction, defence_attr, note, extra_attack=False, extra_defence=False):
    a, d = game.faction(attacker_faction), game.faction(defender_faction)
    rolls = [game.roll("1d10", f"{note} attack") for _ in range(2 if extra_attack else 1)]
    defs = [game.roll("1d10", f"{note} defence") for _ in range(2 if extra_defence else 1)]
    return max(rolls) + a[attr], max(defs) + d[defence_attr]


def damage_asset(game, asset, amount, source):
    """Apply damage; destroy at 0 HP. Damage to a Base also hits the faction, without overflow."""
    owner = game.faction(asset["owner"])
    dealt = min(amount, asset["hp"])
    asset["hp"] -= dealt
    if asset["name"] == "Base of Influence":
        owner["hp"] -= dealt
    record_goal(game, source, "damage", asset=asset, amount=dealt)
    game.event(source, "damage", f"{asset['owner']} {asset['name']} ({asset['id']}) at {asset['system']} takes {dealt} damage.",
               [source, asset["owner"]])
    if asset["hp"] <= 0:
        destroy(game, asset, source)
    if owner["hp"] <= 0:
        eliminate(game, asset["owner"], source)


def destroy(game, asset, source=None):
    if asset not in game.state["assets"]:
        return
    reactions = [a["name"] for a in game.assets(asset["owner"], asset["system"]) if a["name"] in REACTIONS and a is not asset]
    if reactions:
        game.refer(asset["owner"], f"{asset['name']} {asset['id']} was destroyed at {asset['system']}; "
                                   f"the owner has {', '.join(reactions)} there. Does a reaction apply?")
    game.state["assets"].remove(asset)
    game.event(source or asset["owner"], "destroyed",
               f"{asset['owner']} loses {asset['name']} ({asset['id']}) at {asset['system']}.",
               [asset["owner"], source] if source else [asset["owner"]])
    if source and source != asset["owner"]:
        record_goal(game, source, "destroyed", asset=asset)


def eliminate(game, fid, source=None):
    faction = game.faction(fid)
    if not faction["alive"]:
        return
    faction["alive"], faction["hp"] = False, 0
    game.state["assets"] = [a for a in game.state["assets"] if a["owner"] != fid]
    for s in game.state["systems"].values():
        if s["government"] == fid:
            s["government"] = None
    game.event(source or fid, "eliminated", f"The faction {faction['name']} has been destroyed.", ["all"])
    for other in game.living():
        goal = game.state["factions"][other].get("goal")
        if goal and goal["name"] == "Destroy the Foe" and goal.get("target") == fid and other == source:
            complete_goal(game, other, 1 + sum(faction[a] for a in ATTRS) / 3)


def attack(game, fid, system, target, attacker_ids, note=""):
    """Each attacking asset is matched against a defender chosen by the target's standing orders."""
    if target == fid or not game.faction(target)["alive"]:
        raise RuleError("Choose a living rival to attack.")
    if not [a for a in game.assets(target, system) if not a["stealthed"]] and not all(
            game.asset(i, fid)["name"] == "Informers" for i in attacker_ids):
        raise RuleError(f"No known assets of {target} at {system}.")
    if len(set(attacker_ids)) != len(attacker_ids) or not attacker_ids:
        raise RuleError("List each attacking asset once.")
    for aid in attacker_ids:
        a = game.asset(aid, fid)
        info = game.info(a["name"])
        if a["system"] != system:
            raise RuleError(f"{aid} is not at {system}.")
        if not usable(a):
            raise RuleError(f"{aid} cannot attack yet (new, refitted, unpaid or disabled).")
        if not info["attack"]:
            raise RuleError(f"{a['name']} has no attack.")
    for aid in attacker_ids:
        mine = next((a for a in game.state["assets"] if a["id"] == aid), None)
        if mine is None or not game.faction(target)["alive"]:
            continue
        one_attack(game, fid, mine, target, system, note)


def one_attack(game, fid, mine, target, system, note):
    me, them = game.faction(fid), game.faction(target)
    info = game.info(mine["name"])
    attr, defence_attr, dice = info["attack"]
    mine["stealthed"] = False
    if mine["name"] == "Informers":
        total, against = contest(game, fid, attr, target, defence_attr, "Informers")
        if total >= against:
            found = [a for a in game.assets(target, system) if a["stealthed"]]
            for a in found:
                a["stealthed"] = False
            game.event(fid, "intelligence", f"Informers at {system}: {', '.join(a['name'] for a in found) or 'no stealthed assets'} "
                                            f"belonging to {target}.", [fid])
        return
    defender = choose_defender(game, target, system, mine)
    base = game.base(target, system)
    if defender is None and base is None:
        return
    d_info = game.info(defender["name"]) if defender else None
    plutocrat = ("Plutocratic" in me["tags"] and attr == "wealth" and not me["used_bonus_die"]
                 and not (defender and defender["name"] == "Blackmail"))
    if plutocrat:
        me["used_bonus_die"] = True
    total, against = contest(game, fid, attr, target, defence_attr, f"{mine['id']} v {target}", extra_attack=plutocrat)
    where = f"{fid}'s {mine['name']} attacks {target} at {system}: {total} against {against}."
    game.event(fid, "attack", where + (f" {note}" if note else ""), [fid, target])
    if defender:
        defender["stealthed"] = False
    if total >= against:
        if dice:
            amount = game.roll(dice, f"{mine['name']} damage")
            victim = defender
            policy = them["standing_orders"].get("base_absorbs", "to_save_asset")
            if base and (defender is None or policy == "always" or (policy == "to_save_asset" and amount >= defender["hp"]
                                                                  and amount < them["hp"])):
                victim = base
            damage_asset(game, victim, amount, fid)
        if mine["name"] == "Saboteurs" and defender:
            defender["blocked"] = fid
        if (info["special"] or not dice) and mine["name"] not in HANDLED:
            game.refer(fid, f"{mine['name']} {mine['id']} succeeded against {target} at {system}: apply its special effect. "
                            f"{info.get('text', '')}")
        if mine["name"] == "Zealots" and mine in game.state["assets"]:
            damage_asset(game, mine, game.roll("1d4", "Zealots' own loss"), fid)
    if total <= against and defender and d_info["counter"] and mine in game.state["assets"]:
        amount = game.roll(d_info["counter"], f"{defender['name']} counterattack")
        damage_asset(game, mine, amount, target)
        if defender["name"] == "Zealots" and defender in game.state["assets"]:
            damage_asset(game, defender, game.roll("1d4", "Zealots' own loss"), target)


def choose_defender(game, target, system, attacker):
    attr, defence_attr = game.info(attacker["name"])["attack"][:2]
    choices = []
    for a in game.assets(target, system, bases=False):
        if a["inactive"] or a["disabled"] or a["unpaid"]:
            continue
        if a["name"] == "Planetary Defenses" and game.info(attacker["name"])["type"] != "Starship":
            continue
        if a["name"] == "Integral Protocols" and defence_attr != "cunning":
            continue
        choices.append(a)
    preferred = game.faction(target)["standing_orders"].get("defence_order", [])
    for aid in preferred:
        for a in choices:
            if a["id"] == aid:
                return a
    return max(choices, key=lambda a: (not a["stealthed"], bool(game.info(a["name"])["counter"]), a["hp"]), default=None)


# ---- goals ----------------------------------------------------------------------
GOALS = {"Military Conquest", "Commercial Expansion", "Intelligence Coup", "Planetary Seizure", "Expand Influence",
         "Blood the Enemy", "Peaceable Kingdom", "Destroy the Foe", "Inside Enemy Territory", "Invincible Valor",
         "Wealth of Worlds"}
COUNTING = {"Military Conquest": "force", "Commercial Expansion": "wealth", "Intelligence Coup": "cunning"}


def adopt_goal(game, fid, name, target=None):
    faction = game.faction(fid)
    if name not in GOALS:
        raise RuleError(f"Not a listed goal: {name}. Choose from: {', '.join(sorted(GOALS))}.")
    if faction.get("goal"):
        raise RuleError("You already have a goal.")
    if name == "Destroy the Foe" and (target == fid or target not in game.living()):
        raise RuleError("Destroy the Foe needs a living rival as goal_target.")
    if name == "Wealth of Worlds" and faction.get("worlds_wealth", 0) >= faction["wealth"]:
        raise RuleError("Wealth must rise before choosing Wealth of Worlds again.")
    faction["goal"] = {"name": name, "target": target, "progress": 0,
                       "already_stealthed": [a["id"] for a in game.assets(fid) if a["stealthed"]]}


def complete_goal(game, fid, difficulty):
    faction = game.faction(fid)
    name = faction["goal"]["name"]
    faction["xp"] += difficulty
    faction["goal"] = None
    faction["goals_completed"].append({"turn": game.state["turn"], "goal": name, "xp": difficulty})
    game.event(fid, "goal", f"Goal achieved: {name}, worth {difficulty:g} XP.", [fid])


def record_goal(game, fid, kind, asset=None, amount=0):
    if not fid or fid not in game.state["factions"] or (asset and asset["owner"] == fid):
        return
    faction = game.state["factions"][fid]
    goal = faction.get("goal")
    if not goal or not faction["alive"]:
        return
    name = goal["name"]
    if kind == "damage" and name == "Blood the Enemy":
        goal["progress"] += amount
        if goal["progress"] >= sum(faction[a] for a in ATTRS):
            complete_goal(game, fid, 2)
    elif kind == "destroyed" and asset["name"] != "Base of Influence":
        info = game.info(asset["name"])
        if COUNTING.get(name) == info["attribute"]:
            goal["progress"] += 1
            if goal["progress"] >= faction[info["attribute"]]:
                complete_goal(game, fid, goal["progress"] / 2)
        elif name == "Invincible Valor" and info["attribute"] == "force" and info["rating"] > faction["force"]:
            complete_goal(game, fid, 2)


def end_of_turn_goals(game, fid):
    faction = game.faction(fid)
    goal = faction.get("goal")
    if not goal:
        return
    if goal["name"] == "Peaceable Kingdom":
        goal["progress"] = 0 if faction["attacked_this_turn"] else goal["progress"] + 1
        if goal["progress"] >= 4:
            complete_goal(game, fid, 1)
    elif goal["name"] == "Inside Enemy Territory":
        hidden = [a for a in game.assets(fid) if a["stealthed"] and a["id"] not in goal["already_stealthed"]
                  and game.system(a["system"])["government"] not in (None, fid)]
        if len(hidden) >= faction["cunning"]:
            complete_goal(game, fid, 2)
