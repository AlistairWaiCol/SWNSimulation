"""A small invented sector for tests. Nothing here comes from the real game."""
import json, pathlib, tempfile

from kr import flow
from kr.store import Game


def asset(attribute, rating, hp, cost, tl=0, kind="Military Unit", attack=None, counter=None, **more):
    return dict(attribute=attribute, rating=rating, hp=hp, cost=cost, tl=tl, type=kind, attack=attack, counter=counter,
                permission=False, ability=False, special=False, upkeep=0, text="") | more


CATALOGUE = {
    "Spears": asset("force", 1, 4, 4, attack=["force", "force", "1d6"], counter="1d4", permission=True),
    "Spies": asset("cunning", 1, 3, 2, kind="Special Forces", attack=["cunning", "cunning", "1d4"]),
    "Harvesters": asset("wealth", 1, 4, 2, kind="Facility", ability=True),
    "Heavy Drop Assets": asset("force", 2, 6, 4, tl=4, kind="Facility", ability=True),
    "Hired Guns": asset("wealth", 1, 6, 8, upkeep=1),
}
NAMES = {"red": "Red", "blue": "Blue", "green": "Green", "gold": "Gold", "grey": "Grey"}


def make_game(factions=("red", "blue")):
    root = pathlib.Path(tempfile.mkdtemp())
    project = root / "project"
    (project / "07 - Records").mkdir(parents=True)
    (root / "runtime").mkdir()
    (root / "runtime" / "config.json").write_text(json.dumps({"project": str(project)}), encoding="utf-8")
    systems = {c: {"name": f"World {c}", "tags": [], "tl": 4, "inhabited": True, "large": True, "attitude": "neutral",
                   "government": None} for c in ("A1", "A2", "B1", "C3", "E5")}
    setup = {"systems": systems, "factions": {}}
    for n, fid in enumerate(factions):
        (project / f"{fid}.md").write_text(f"Dossier of {fid}. SECRET-{fid.upper()}", encoding="utf-8")
        setup["factions"][fid] = {"slot": f"faction-{'abcde'[n]}", "name": NAMES[fid], "homeworld": "A1", "force": 3, "cunning": 2,
                                  "wealth": 2, "tags": [], "assets": ["Spears", "Spies"], "dossier": f"{fid}.md"}
    (project / "07 - Records" / "setup.json").write_text(json.dumps(setup), encoding="utf-8")
    (project / "07 - Records" / "catalogue.json").write_text(json.dumps(CATALOGUE), encoding="utf-8")
    return Game(root)


def answer(game, fid, phase, data):
    path = flow.reply_path(game, fid, phase)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("```json\n" + json.dumps(data) + "\n```", encoding="utf-8")
    return flow.apply(game, fid, phase)


def declaration(fid):
    return {"success_criteria": f"{fid} wants to be the richest and most secure power by the end of it all.",
            "goal": "Peaceable Kingdom", "strategy": f"{fid} will quietly gather strength and watch every rival closely all year.",
            "posture": "watchful", "memory": f"Private memory of {fid}: never reveal this long sentence to anyone else at all."}


def play_turn(game, replies=None):
    """Run one turn to commit. replies maps (faction, phase) to reply data."""
    replies = replies or {}
    flow.open_turn(game)
    while True:
        kind, fid, phase = flow.step(game)
        if kind == "faction":
            data = replies.get((fid, phase), declaration(fid) if phase == "declare" else {})
            answer(game, fid, phase, data)
        elif kind == "queue":
            flow.rule(game, game.state["referee_queue"][0]["id"], "No effect.", "Test.")
        elif kind == "referee":
            flow.done(game)
        else:
            return flow.commit(game)
