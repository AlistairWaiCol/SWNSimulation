"""The faction actions and the start-of-turn steps."""
import math

from . import combat
from .store import ATTRS, RATING_COST, RuleError, distance, income, max_hp

# Asset -> (range in hexes, cost, cost per asset moved, what it may move, ignores permission)
MOVERS = {
    "Heavy Drop Assets": (1, 1, False, "not-starship", False), "Extended Theater": (2, 1, False, "not-starship", False),
    "Deep Strike Landers": (3, 2, False, "not-starship", True), "Beachhead Landers": (1, 1, True, "any", False),
    "Covert Shipping": (3, 1, False, "special", False), "Covert Transit Net": (3, 0, True, "special", False),
    "Transit Web": (3, 1, False, "web", False), "Smugglers": (2, 1, False, "self-or-special", False),
    "Freighter Contract": (2, 1, False, "not-force", False), "Shipping Combine": (2, 1, True, "not-force", False),
    "Blockade Runners": (3, 2, False, "self-or-troops", True), "Surveyors": (2, 0, False, "self", False),
    "Blockade Fleet": (1, 0, False, "self", False), "Strike Fleet": (1, 0, False, "self", False),
    "Capital Fleet": (3, 0, False, "self", False), "Mercenaries": (1, 0, False, "self", False),
    "Space Marines": (1, 0, False, "self", True), "Scavenger Fleet": (3, 0, False, "self", False),
    "Seductress": (1, 0, False, "self", False),
}
REMOTE = {"Covert Shipping", "Covert Transit Net", "Transit Web"}  # move assets they are not beside
EARNERS = {"Harvesters", "Postech Industry", "Venture Capital", "Pretech Manufactory"}
STEALTH_COST, STEALTH_RATING = 2, 3


def pay(game, fid, amount):
    faction = game.faction(fid)
    if amount > faction["faccreds"]:
        raise RuleError(f"That costs {amount} FacCreds and you hold {faction['faccreds']}.")
    faction["faccreds"] -= amount


def permitted(game, fid, system):
    """May this faction raise or land a permission-needed asset here? (p.216, ruling G9)"""
    s = game.system(system)
    government = s["government"]
    if government == fid or (not s["inhabited"] and not government):
        return True
    if government:
        orders = game.faction(government)["standing_orders"]
        if fid in orders.get("grant_permission_to", []) or [fid, system] in game.state["permissions"]:
            return True
        raise RuleError(f"{system} needs the permission of its government ({government}). Ask them by message.")
    if [fid, system] in game.state["permissions"] or s["attitude"] == "friendly":
        return True
    if s["attitude"] == "hostile":
        raise RuleError(f"The authorities at {system} refuse permission.")
    bribe = game.roll("1d4", f"permission bribe at {system}")
    pay(game, fid, bribe)
    game.state["permissions"].append([fid, system])
    game.event(fid, "bribe", f"Permission obtained at {system} for {bribe} FacCreds.", [fid])
    return True


def tech_level(game, fid, system, attribute):
    tl = game.system(system)["tl"]
    faction = game.faction(fid)
    if system == faction["homeworld"] and "Colonists" in faction["tags"]:
        tl = max(tl, 4)
    names = [a["name"] for a in game.assets(fid, system) if combat.usable(a)]
    if "Laboratory" in names:
        tl = max(tl, 4)
    if attribute in ("cunning", "wealth") and "Pretech Researchers" in names:
        tl = max(tl, 5)
    if attribute == "wealth" and any(a["name"] == "R&D Department" for a in game.assets(fid)):
        tl = max(tl, 4)
    if [fid, system] in game.state["taught"]:
        tl = max(tl, 4)
    return tl


def can_buy_here(game, fid, system, name):
    faction, info = game.faction(fid), game.info(name)
    if system != faction["homeworld"] and not game.base(fid, system):
        raise RuleError(f"You need a Base of Influence at {system}.")
    if faction[info["attribute"]] < info["rating"]:
        raise RuleError(f"{name} needs {info['attribute']} {info['rating']}.")
    if tech_level(game, fid, system, info["attribute"]) < info["tl"]:
        raise RuleError(f"{name} needs tech level {info['tl']} at {system}.")
    if info["type"] == "Starship" and not game.system(system)["large"]:
        raise RuleError("Starships cannot be bought on a world this small (p.216).")


def price(game, fid, name):
    info = game.info(name)
    cost = info["cost"]
    if "Preceptor Archive" in game.faction(fid)["tags"] and info["tl"] >= 4:
        cost -= 1
    return cost


# ---- actions -------------------------------------------------------------------
def buy(game, fid, order):
    name = order.get("asset")
    if name == "Stealth":
        target = game.asset(order.get("on"), fid)
        if game.faction(fid)["cunning"] < STEALTH_RATING or game.info(target["name"])["type"] != "Special Forces":
            raise RuleError("Stealth needs Cunning 3 and a Special Forces asset.")
        pay(game, fid, STEALTH_COST)
        target["stealthed"] = True
        game.event(fid, "buy", f"{target['name']} at {target['system']} is now Stealthed.", [fid])
        return
    system = order.get("system")
    info = game.info(name)
    can_buy_here(game, fid, system, name)
    if info["permission"]:
        permitted(game, fid, system)
    pay(game, fid, price(game, fid, name))
    a = game.new_asset(fid, name, system, stealthed=name == "Psychic Assassins")
    game.event(fid, "buy", f"Bought {name} ({a['id']}) at {system}.", [fid])


def expand(game, fid, order):
    faction, system, hp = game.faction(fid), order.get("system"), int(order.get("hp", 0))
    game.system(system)
    base = game.base(fid, system)
    if base:
        if order.get("reduce"):
            if system == faction["homeworld"] or not 0 < hp < base["max_hp"]:
                raise RuleError("That Base cannot be reduced that way.")
            base["max_hp"] = hp
            base["hp"] = min(base["hp"], hp)
            return
        if hp < 1 or base["max_hp"] + hp > max_hp(faction):
            raise RuleError("A Base cannot exceed your maximum HP.")
        pay(game, fid, hp)
        base["max_hp"] += hp
        base["hp"] += hp
        game.event(fid, "expand", f"Base at {system} strengthened by {hp}.", [fid])
        return
    if not game.assets(fid, system, bases=False):
        raise RuleError(f"You need another asset at {system} first.")
    if not 1 <= hp <= max_hp(faction):
        raise RuleError("Choose Base HP from 1 to your maximum HP.")
    pay(game, fid, hp)
    new_base(game, fid, system, hp)
    mine = [game.roll("1d10", "expand influence")]
    if any(a["name"] == "Surveyors" and combat.usable(a) for a in game.assets(fid, system)):
        mine.append(game.roll("1d10", "Surveyors"))
    total = max(mine) + faction["cunning"]
    game.event(fid, "expand", f"{faction['name']} establishes a Base of Influence at {system}.", ["all"])
    contested = False
    for rival in sorted({a["owner"] for a in game.assets(system=system)} - {fid}):
        theirs = game.roll("1d10", f"{rival} contests") + game.faction(rival)["cunning"]
        orders = game.faction(rival)["standing_orders"]
        if theirs < total or not orders.get("attack_new_bases", False):
            continue
        attackers = [a["id"] for a in game.assets(rival, system, bases=False) if a["name"] != "Informers" and combat.usable(a)
                     and game.info(a["name"])["attack"]]
        if attackers and game.base(fid, system):
            contested = True
            combat.attack(game, rival, system, fid, attackers, "Free attack on the new Base.")
    goal = faction.get("goal")
    if goal and goal["name"] == "Expand Influence" and game.base(fid, system):
        combat.complete_goal(game, fid, 2 if contested else 1)


def new_base(game, fid, system, hp):
    game.state["asset_no"] += 1
    a = {"id": f"{fid[:3]}-{game.state['asset_no']}", "owner": fid, "name": "Base of Influence", "system": system,
         "hp": hp, "max_hp": hp, "stealthed": False, "inactive": True, "unpaid": 0, "disabled": False, "blocked": False}
    game.state["assets"].append(a)
    return a


def repair(game, fid, order):
    faction = game.faction(fid)
    done = False
    for item in order.get("assets", []):
        a, times = game.asset(item.get("asset"), fid), int(item.get("times", 1))
        attribute = "force" if a["name"] == "Base of Influence" else game.info(a["name"])["attribute"]
        if times < 1 or a["hp"] >= a["max_hp"]:
            raise RuleError(f"{a['id']} needs no repair.")
        pay(game, fid, times * (times + 1) // 2)
        a["hp"] = min(a["max_hp"], a["hp"] + times * faction[attribute])
        done = True
    if order.get("faction"):
        if faction["hp"] >= max_hp(faction):
            raise RuleError("Your faction needs no repair.")
        pay(game, fid, 1)
        ratings = [faction[a] for a in ATTRS]
        faction["hp"] = min(max_hp(faction), faction["hp"] + math.ceil((max(ratings) + min(ratings)) / 2))
        done = True
    if not done:
        raise RuleError("Nothing to repair.")
    game.event(fid, "repair", "Repairs made.", [fid])


def refit(game, fid, order):
    a = game.asset(order.get("asset"), fid)
    new = order.get("to")
    old_info, info = game.info(a["name"]), game.info(new)
    if old_info["type"] != info["type"]:
        raise RuleError("Refit only changes an asset into another of the same type.")
    faction = game.faction(fid)
    if faction[info["attribute"]] < info["rating"] or tech_level(game, fid, a["system"], info["attribute"]) < info["tl"]:
        raise RuleError(f"You cannot field {new} there.")
    if info["permission"]:
        permitted(game, fid, a["system"])
    pay(game, fid, max(0, info["cost"] - old_info["cost"]))
    game.event(fid, "refit", f"{a['name']} at {a['system']} refitted as {new}.", [fid])
    a.update(name=new, hp=info["hp"], max_hp=info["hp"], inactive=True)


def sell(game, fid, order):
    for aid in order.get("assets", []) or [None]:
        a = game.asset(aid, fid)
        if a["name"] == "Base of Influence":
            raise RuleError("Bases cannot be sold.")
        game.faction(fid)["faccreds"] += game.info(a["name"])["cost"] // 2
        game.state["assets"].remove(a)
        game.event(fid, "sell", f"Sold {a['name']} at {a['system']}.", [fid])


def change_homeworld(game, fid, order):
    faction, system = game.faction(fid), order.get("system")
    if system == faction["homeworld"] or not game.base(fid, system):
        raise RuleError("You need a Base of Influence on the new homeworld.")
    faction["moving"] = {"to": system, "turns_left": 1 + distance(faction["homeworld"], system)}
    game.event(fid, "homeworld", f"Moving homeworld to {system}: {faction['moving']['turns_left']} turns.", [fid])


def progress_move(game, fid):
    faction = game.faction(fid)
    move = faction["moving"]
    move["turns_left"] -= 1
    if move["turns_left"] > 0:
        return
    new, old = game.base(fid, move["to"]), game.base(fid, faction["homeworld"])
    if new:  # p.216: the new Base goes to maximum; the old one takes what the new one had
        had = new["max_hp"]
        new["max_hp"] = new["hp"] = max_hp(faction)
        if old:
            old["max_hp"] = had
            old["hp"] = min(old["hp"], had)
        faction["homeworld"] = move["to"]
        game.event(fid, "homeworld", f"{faction['name']} now has its homeworld at {move['to']}.", ["all"])
    faction["moving"] = None


def seize(game, fid, order):
    faction, system = game.faction(fid), order.get("system")
    s = game.system(system)
    if not s["inhabited"] or s["government"] == fid or not game.assets(fid, system, bases=False):
        raise RuleError("You need assets on an inhabited world that you do not already govern.")
    attempt = faction.get("seizing")
    if not attempt or attempt["system"] != system:
        attempt = faction["seizing"] = {"system": system, "held": 0, "previous": s["government"]}
        game.event(fid, "seize", f"{faction['name']} is trying to seize control of {system}.", ["all"])
    for one in order.get("attacks", []):
        combat.attack(game, fid, system, one.get("target"), one.get("attackers", []), "Part of the seizure.")


def check_seizure(game, fid):
    faction = game.faction(fid)
    attempt = faction.get("seizing")
    if not attempt:
        return
    system = attempt["system"]
    mine = [a for a in game.assets(fid, system, bases=False) if not a["stealthed"]]
    if not game.assets(fid, system, bases=False):
        faction["seizing"] = None
        return
    opposed = [a for a in game.assets(system=system) if a["owner"] != fid and not a["stealthed"]
               and (game.faction(a["owner"])["standing_orders"].get("oppose_seizure", False)
                    or a["owner"] == game.system(system)["government"])]
    if opposed or not mine:
        attempt["held"] = 0
        return
    attempt["held"] += 1
    if attempt["held"] < 3:
        return
    previous = attempt["previous"]
    game.system(system)["government"] = fid
    if "Planetary Government" not in faction["tags"]:
        faction["tags"].append("Planetary Government")
    faction["seizing"] = None
    game.event(fid, "seize", f"{faction['name']} is now the government of {system}.", ["all"])
    if faction.get("goal") and faction["goal"]["name"] == "Planetary Seizure":
        difficulty = 1
        if previous and previous in game.state["factions"]:
            old = game.state["factions"][previous]
            difficulty = sum(old[a] for a in ATTRS) / 6
        combat.complete_goal(game, fid, difficulty)


def use(game, fid, order):
    """Use asset abilities. Each asset once; anything not automated goes to the referee."""
    uses = order.get("abilities", [])
    if not uses:
        raise RuleError("List the abilities to use.")
    seen = set()
    for one in uses:
        a = game.asset(one.get("asset"), fid)
        if a["id"] in seen or not combat.usable(a):
            raise RuleError(f"{a['id']} cannot be used again or yet.")
        if a["blocked"]:
            raise RuleError(f"{a['id']} is blocked by Saboteurs.")
        seen.add(a["id"])
        if one.get("kind") == "move":
            move(game, fid, a, one)
        elif one.get("kind") == "earn":
            earn(game, fid, a)
        elif one.get("kind") == "teach":
            raise RuleError("Use the action type 'teach' for Teach Planetary Population.")
        else:
            info = game.info(a["name"])
            if not (info["ability"] or info["special"]):
                raise RuleError(f"{a['name']} has no ability.")
            game.refer(fid, f"{a['name']} {a['id']} at {a['system']} is used: {one.get('describe', '(no detail)')} "
                            f"Rule: {info.get('text', '')}")


def move(game, fid, mover, one):
    if mover["name"] not in MOVERS:
        raise RuleError(f"{mover['name']} cannot move assets.")
    reach, cost, each, what, ignores = MOVERS[mover["name"]]
    to = one.get("to")
    game.system(to)
    targets = [game.asset(i, fid) for i in (one.get("targets") or [mover["id"]])]
    if not each and what != "self-or-special" and len(targets) > 1:
        raise RuleError(f"{mover['name']} moves one asset at a time.")
    for t in targets:
        kind, mine = game.info(t["name"]) if t["name"] != "Base of Influence" else None, t["id"] == mover["id"]
        if kind is None:
            raise RuleError("Bases cannot be moved.")
        ok = {"not-starship": kind["type"] != "Starship", "any": True, "special": kind["type"] == "Special Forces",
              "web": kind["type"] != "Starship" and kind["attribute"] != "force", "self": mine,
              "not-force": kind["attribute"] != "force", "self-or-special": mine or kind["type"] == "Special Forces",
              "self-or-troops": mine or kind["type"] in ("Military Unit", "Special Forces")}[what]
        if not ok:
            raise RuleError(f"{mover['name']} cannot move {t['name']}.")
        if mover["name"] in REMOTE:
            if distance(mover["system"], t["system"]) > reach or distance(mover["system"], to) > reach:
                raise RuleError(f"Out of the {reach}-hex range of {mover['name']}.")
        elif t["system"] != mover["system"] or distance(t["system"], to) > reach:
            raise RuleError(f"{t['id']} must be beside {mover['id']} and the destination within {reach} hexes.")
        if kind["permission"] and not ignores and not t["stealthed"]:
            permitted(game, fid, to)
    pay(game, fid, cost * (len(targets) if each else 1))
    origin = mover["system"]
    for t in targets:
        t["system"] = to
    game.event(fid, "move", f"Moved {', '.join(t['name'] for t in targets)} from {origin} to {to}.", [fid])


def earn(game, fid, a):
    faction, name = game.faction(fid), a["name"]
    if name not in EARNERS:
        raise RuleError(f"{name} does not earn money this way.")
    if name == "Harvesters":
        gain = 1 if game.roll("1d6", name) >= 3 else 0
    elif name == "Postech Industry":
        r = game.roll("1d6", name)
        gain = -1 if r == 1 else 1 if r <= 4 else 2
        if gain < 0 and faction["faccreds"] < 1:
            combat.destroy(game, a)
            return
    elif name == "Venture Capital":
        r = game.roll("1d8", name)
        if r == 1:
            combat.destroy(game, a)
            return
        gain = 1 if r <= 3 else 2 if r <= 7 else 3
    else:
        gain = math.ceil(game.roll("1d8", name) / 2)
    faction["faccreds"] += gain
    game.event(fid, "income", f"{name} yields {gain} FacCreds.", [fid])


def teach(game, fid, order):
    if "Preceptor Archive" not in game.faction(fid)["tags"]:
        raise RuleError("Only a Preceptor Archive can teach.")
    system = order.get("system")
    game.system(system)
    pay(game, fid, 2)
    if game.roll("1d12", "Teach Planetary Population") == 12:
        game.state["taught"].append([fid, system])
        game.event(fid, "teach", f"Teaching succeeds at {system}: it counts as tech level 4 for your purchases.", [fid])
    else:
        game.event(fid, "teach", f"Teaching at {system} has not yet succeeded.", [fid])


def attack_action(game, fid, order):
    game.faction(fid)["attacked_this_turn"] = True  # only the Attack action counts (G17)
    for one in order.get("attacks", []) or [{}]:
        combat.attack(game, fid, one.get("system"), one.get("target"), one.get("attackers", []))


ACTIONS = {"attack": attack_action, "buy": buy, "expand": expand, "repair": repair, "refit": refit, "sell": sell,
           "change_homeworld": change_homeworld, "seize": seize, "use": use, "teach": teach, "pass": lambda *a: None}


# ---- the start of a faction's turn ----------------------------------------------
def start_of_turn(game, fid, reply):
    """Goal, XP, income, maintenance (approved order G14). Returns True if the faction may act."""
    faction = game.faction(fid)
    may_act = True
    faction["attacked_this_turn"] = False
    faction["used_bonus_die"] = False
    for a in game.assets(fid):
        a["inactive"] = False
    for a in game.state["assets"]:
        if a["blocked"] == fid:
            a["blocked"] = False
    if reply.get("abandon_goal") and faction.get("goal"):
        faction["goal"], may_act = None, False
        game.event(fid, "goal", "Goal abandoned: this turn's income and action are lost.", [fid])
    for rating in reply.get("spend_xp", []):
        if rating not in ATTRS or faction[rating] >= 8:
            raise RuleError("spend_xp lists ratings below 8: force, cunning or wealth.")
        cost = RATING_COST[faction[rating] + 1]
        if faction["xp"] < cost:
            raise RuleError(f"Raising {rating} costs {cost} XP and you have {faction['xp']:g}.")
        faction["xp"] -= cost
        faction[rating] += 1
        game.event(fid, "xp", f"{rating} raised to {faction[rating]}.", [fid])
    # After XP, so a rating raised this turn counts (Wealth of Worlds needs a higher Wealth to be taken again).
    if reply.get("new_goal"):
        combat.adopt_goal(game, fid, reply["new_goal"], reply.get("goal_target"))
    if may_act:
        party = sum(1 for a in game.assets(fid) if a["name"] == "Party Machine" and combat.usable(a))
        faction["faccreds"] += income(faction) + party
        game.event(fid, "income", f"Income {income(faction) + party}; you now hold {faction['faccreds']}.", [fid])
    maintenance(game, fid)
    spend = int(reply.get("wealth_of_worlds_spend", 0))
    if spend:
        goal = faction.get("goal")
        if not goal or goal["name"] != "Wealth of Worlds" or spend < 4 * faction["wealth"]:
            raise RuleError("Wealth of Worlds needs that goal and four times your Wealth rating.")
        pay(game, fid, spend)
        faction["worlds_wealth"] = faction["wealth"]
        combat.complete_goal(game, fid, 2)
    return may_act


def maintenance(game, fid):
    faction = game.faction(fid)
    bills = [(a, game.info(a["name"])["upkeep"]) for a in game.assets(fid, bases=False) if game.info(a["name"])["upkeep"]]
    for attribute in ATTRS:
        held = [a for a in game.assets(fid, bases=False) if game.info(a["name"])["attribute"] == attribute]
        bills += [(a, 1) for a in held[faction[attribute]:]]
    owed = {}
    for a, amount in bills:
        owed[a["id"]] = (a, owed.get(a["id"], (a, 0))[1] + amount)
    first_unpaid = faction["standing_orders"].get("unpaid_first", [])
    order = sorted(owed, key=lambda i: (i in first_unpaid, -first_unpaid.index(i) if i in first_unpaid else 0))
    for a in game.assets(fid):
        if a["id"] not in owed:
            a["unpaid"] = 0
    for aid in order:
        a, amount = owed[aid]
        if faction["faccreds"] >= amount:
            faction["faccreds"] -= amount
            a["unpaid"] = 0
        else:
            a["unpaid"] += 1
            game.event(fid, "maintenance", f"{a['name']} {aid} goes unpaid and is unavailable.", [fid])
            if a["unpaid"] >= 2:
                combat.destroy(game, a)
