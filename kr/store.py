"""Files, state, dice, distances and events.

No game material lives in this repository. It is all read from the project folder
named in runtime/config.json.
"""
import hashlib, json, math, os, pathlib, random, re, shutil, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
RATING_COST = {1: 1, 2: 2, 3: 4, 4: 6, 5: 9, 6: 12, 7: 16, 8: 20}
ATTRS = ("force", "cunning", "wealth")


class RuleError(Exception):
    """An order or command that the rules do not allow."""


class Game:
    def __init__(self, root=ROOT):
        self.root = pathlib.Path(root)
        self.runtime = self.root / "runtime"
        config = read_json(self.runtime / "config.json")
        self.project = pathlib.Path(config["project"])
        self.records = self.project / "07 - Records"
        self.work_file = self.runtime / "work" / "state.json"
        self.catalogue = read_json(self.records / "catalogue.json")
        self.state = read_json(self.work_file) if self.work_file.exists() else None

    # ---- saving -----------------------------------------------------------
    def save(self):
        write_json(self.work_file, self.state)

    def committed(self):
        pointer = self.records / "CURRENT.json"
        if not pointer.exists():
            return None
        current = read_json(pointer)
        path = self.records / "turns" / current["turn_dir"] / "state.json"
        if digest(path) != current["sha256"]:
            raise RuleError("The committed state does not match its fingerprint. Stop: a record was changed.")
        return read_json(path)

    def endgame(self):
        """The announced contest, if one is on: notice, private tests and rethink turn."""
        path = self.records / "endgame.json"
        return read_json(path) if path.exists() else None

    # ---- dice -------------------------------------------------------------
    def roll(self, spec, note=""):
        """Roll '2d6+1' and record it. Each roll is reproducible from the turn seed."""
        m = re.fullmatch(r"(\d+)d(\d+)([+-]\d+)?", spec)
        count, sides, extra = int(m[1]), int(m[2]), int(m[3] or 0)
        self.state["rolls"] += 1
        rng = random.Random(f"{self.state['seed']}:{self.state['rolls']}")
        dice = [rng.randint(1, sides) for _ in range(count)]
        total = sum(dice) + extra
        self.state["dice"].append({"n": self.state["rolls"], "spec": spec, "dice": dice, "total": total, "note": note})
        return total

    def event(self, actor, kind, text, to=()):
        """Record something that happened. `to` lists the factions who learn of it, or ['all']."""
        number = len(self.state["events"]) + 1
        self.state["events"].append({"id": f"T{self.state['turn']:03}-E{number:03}", "actor": actor, "type": kind,
                                     "text": text, "to": sorted(set(to)) or ["referee"]})

    def refer(self, faction, text):
        """Queue something the referee must decide."""
        self.state["queue_no"] += 1
        self.state["referee_queue"].append({"id": self.state["queue_no"], "faction": faction, "text": text})

    # ---- look-ups ---------------------------------------------------------
    def faction(self, fid):
        if fid not in self.state["factions"]:
            raise RuleError(f"Unknown faction: {fid}")
        return self.state["factions"][fid]

    def living(self):
        return [f for f, v in self.state["factions"].items() if v["alive"]]

    def system(self, code):
        if code not in self.state["systems"]:
            raise RuleError(f"Unknown system: {code}")
        return self.state["systems"][code]

    def asset(self, aid, owner=None):
        for a in self.state["assets"]:
            if a["id"] == aid:
                if owner and a["owner"] != owner:
                    raise RuleError(f"{aid} is not yours.")
                return a
        raise RuleError(f"No such asset: {aid}")

    def assets(self, owner=None, system=None, bases=True):
        return [a for a in self.state["assets"]
                if (owner is None or a["owner"] == owner) and (system is None or a["system"] == system)
                and (bases or a["name"] != "Base of Influence")]

    def base(self, owner, system):
        return next((a for a in self.assets(owner, system) if a["name"] == "Base of Influence"), None)

    def info(self, name):
        if name not in self.catalogue:
            raise RuleError(f"Unknown asset type: {name}")
        return self.catalogue[name]

    def new_asset(self, owner, name, system, hp=None, inactive=True, stealthed=False):
        self.state["asset_no"] += 1
        aid = f"{owner[:3]}-{self.state['asset_no']}"
        hp = hp if hp is not None else self.info(name)["hp"]
        a = {"id": aid, "owner": owner, "name": name, "system": system, "hp": hp,
             "max_hp": hp, "stealthed": stealthed, "inactive": inactive, "unpaid": 0, "disabled": False, "blocked": False}
        self.state["assets"].append(a)
        return a


def max_hp(faction):
    return 4 + sum(RATING_COST[faction[a]] for a in ATTRS)


def income(faction):
    return math.ceil(faction["wealth"] / 2) + (faction["force"] + faction["cunning"]) // 4


def distance(a, b):
    """Hex distance with columns A, C, E and G half a hex lower (approved layout 1)."""
    def cube(code):
        col, row = ord(code[0]) - ord("A"), int(code[1:])
        x, z = col, row - (col + (col & 1)) // 2
        return x, -x - z, z
    return max(abs(p - q) for p, q in zip(cube(a), cube(b)))


# ---- file helpers, with retries because OneDrive can hold a file briefly -------
def retry(action):
    for attempt in range(8):
        try:
            return action()
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.5 * (attempt + 1))


def read_json(path):
    return json.loads(retry(lambda: pathlib.Path(path).read_text(encoding="utf-8")))


def write_text(path, text):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(text, encoding="utf-8", newline="\n")
    retry(lambda: os.replace(partial, path))


def write_json(path, data):
    write_text(path, json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def digest(path):
    return hashlib.sha256(retry(lambda: pathlib.Path(path).read_bytes())).hexdigest()
