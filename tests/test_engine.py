import json, random, shutil, unittest

from kr import actions, combat, flow, views
from kr.store import Game, RuleError, distance, income, max_hp

from .fixtures import answer, declaration, make_game, play_turn


class Base(unittest.TestCase):
    def game(self, factions=("red", "blue")):
        g = make_game(factions)
        self.addCleanup(shutil.rmtree, g.root, True)
        return g

    def at_turn_one(self, factions=("red", "blue")):
        g = self.game(factions)
        play_turn(g)
        flow.open_turn(g)
        return g


class Numbers(Base):
    def test_hp_income_distance(self):
        self.assertEqual(max_hp({"force": 6, "cunning": 5, "wealth": 3}), 29)
        self.assertEqual(income({"force": 3, "cunning": 5, "wealth": 6}), 5)
        self.assertEqual(distance("A1", "A1"), 0)
        self.assertEqual(distance("A1", "A4"), 3)
        self.assertEqual(distance("A1", "B1"), 1)

    def test_dice_are_reproducible(self):
        g = self.at_turn_one()
        state = dict(g.state)
        first = g.roll("3d6")
        g.state["rolls"] -= 1
        self.assertEqual(g.roll("3d6"), first)


class Contest(Base):
    def test_notice_is_public_tests_are_private_and_strategy_changes_once(self):
        g = self.at_turn_one()
        (g.records / "endgame.json").write_text(json.dumps({
            "notice": "PRIZE NOTICE", "rethink_turn": 1,
            "tests": {"red": "RED TEST " * 10, "blue": "BLUE TEST " * 10}}), encoding="utf-8")
        text = views.briefing(g, "red", "action")
        self.assertIn("PRIZE NOTICE", text)
        self.assertIn("RED TEST", text)
        self.assertNotIn("BLUE TEST", text)
        self.assertNotIn("Turn 120", text.split("## Your position")[1].split("## Rules")[0])
        flow.remember(g, "red", {"strategy": "Seize the prize."})
        flow.remember(g, "red", {"strategy": "Second thoughts."})
        self.assertEqual(g.faction("red")["strategy"], "Seize the prize.")


class Order(Base):
    def test_xp_is_spent_before_a_new_goal_is_checked(self):
        g = self.at_turn_one()
        red = g.faction("red")
        red.update(goal=None, xp=4, worlds_wealth=red["wealth"])
        actions.start_of_turn(g, "red", {"spend_xp": ["wealth"], "new_goal": "Wealth of Worlds"})
        self.assertEqual(red["goal"]["name"], "Wealth of Worlds")


class NewBase(Base):
    def test_rival_with_its_own_base_can_still_attack_a_new_one(self):
        g = self.at_turn_one()
        red, blue = g.faction("red"), g.faction("blue")
        red.update(faccreds=20, goal=None)
        blue["cunning"] = 30  # always wins the contest roll
        blue["standing_orders"]["attack_new_bases"] = True
        for a in g.assets("red") + g.assets("blue"):
            if a["name"] != "Base of Influence":
                a["system"] = "A2"
        actions.new_base(g, "blue", "A2", 3)["inactive"] = False
        actions.expand(g, "red", {"system": "A2", "hp": 3})
        self.assertIn("Free attack", json.dumps(g.state))


class Turns(Base):
    def test_turn_zero_commits_declarations_without_actions(self):
        g = self.game()
        self.assertEqual(play_turn(g), "Turn 0 committed.")
        state = g.committed()
        self.assertEqual(state["factions"]["red"]["faccreds"], 0)
        self.assertEqual(state["factions"]["red"]["goal"]["name"], "Peaceable Kingdom")
        self.assertEqual(state["factions"]["red"]["hp"], max_hp(state["factions"]["red"]))
        self.assertTrue((g.project / "04 - Turn Reports" / "T000 - Report.md").exists())

    def test_income_is_paid_each_turn(self):
        g = self.game()
        play_turn(g)
        play_turn(g)
        self.assertEqual(g.committed()["factions"]["red"]["faccreds"], 2)

    def test_tampered_record_is_refused(self):
        g = self.game()
        play_turn(g)
        path = g.records / "turns" / "T000" / "state.json"
        path.write_text(path.read_text(encoding="utf-8").replace('"faccreds": 0', '"faccreds": 99'), encoding="utf-8")
        with self.assertRaises(RuleError):
            g.committed()

    def test_out_of_order_and_missing_reply_are_refused(self):
        g = self.at_turn_one()
        first = flow.step(g)[1]
        other = "blue" if first == "red" else "red"
        with self.assertRaises(RuleError):
            flow.apply(g, other, "open")
        with self.assertRaises(RuleError):
            flow.apply(g, first, "open")

    def test_bad_reply_changes_nothing_and_stops_after_three(self):
        g = self.at_turn_one()
        while flow.step(g)[2] != "action":
            answer(g, flow.step(g)[1], flow.step(g)[2], {})
        fid = flow.step(g)[1]
        bad = {"action": {"type": "buy", "asset": "Spies", "system": "C3"}, "memory": "changed"}
        for _ in range(2):
            self.assertIn("Rejected", answer(g, fid, "action", bad))
            self.assertEqual(g.faction(fid)["faccreds"], 0)
            self.assertNotEqual(g.faction(fid)["memory"], "changed")
        self.assertEqual(answer(g, fid, "action", bad), "Applied.")
        self.assertEqual(g.faction(fid)["faccreds"], 2)
        self.assertIn(fid, g.state["done"])

    def test_message_that_wants_a_reply_gets_one(self):
        g = self.at_turn_one()
        a = flow.step(g)[1]
        b = "blue" if a == "red" else "red"
        answer(g, a, "open", {"messages": [{"to": [b], "type": "offer", "text": "Truce?", "reply_wanted": True}]})
        answer(g, b, "open", {})
        self.assertEqual(flow.step(g), ("faction", b, "reply"))
        answer(g, b, "reply", {"messages": [{"to": [a], "type": "acceptance", "text": "Yes."}]})
        self.assertEqual(flow.step(g)[2], "action")


    def test_public_is_accepted_alone_or_in_a_list(self):
        g = self.at_turn_one(("red", "blue", "green"))
        flow.send(g, "red", [{"to": "public", "text": "a"}, {"to": ["public"], "text": "b"}])
        self.assertEqual([m["to"] for m in g.state["messages"]], [["blue", "green"]] * 2)


    def test_action_briefing_shows_money_and_usable_assets_as_they_will_be(self):
        g = self.at_turn_one()
        g.new_asset("red", "Harvesters", "A1")
        text = views.briefing(g, "red", "action")
        self.assertIn("you can plan to spend 2 less upkeep", text)
        self.assertNotIn("[inactive]", text)
        self.assertIn("[inactive]", views.briefing(g, "red", "open"))


class Boundaries(Base):
    def test_briefings_hold_only_the_factions_own_secrets(self):
        g = self.game(("red", "blue", "green"))
        play_turn(g)
        flow.open_turn(g)
        g.faction("blue")["faccreds"] = 7777
        flow.send(g, "blue", [{"to": ["green"], "text": "BLUE-TO-GREEN-ONLY"}])
        flow.intel(g, "blue", "BLUE-INTEL", "test", "certain")
        g.new_asset("blue", "Spies", "C3", stealthed=True)
        text = views.briefing(g, "red", "action")
        for secret in ("SECRET-BLUE", "SECRET-GREEN", "Private memory of blue", "blue will quietly", "blue wants to be",
                       "BLUE-TO-GREEN-ONLY", "BLUE-INTEL", "7777", "at C3 (World C3)"):
            self.assertNotIn(secret, text)
        self.assertIn("SECRET-RED", text)
        views.check_briefing(g, "red", text)
        self.assertIn("BLUE-TO-GREEN-ONLY", views.briefing(g, "green", "action"))


class Actions(Base):
    def test_buy_needs_base_money_and_permission(self):
        g = self.at_turn_one()
        f = g.faction("red")
        f["faccreds"] = 20
        with self.assertRaises(RuleError):
            actions.buy(g, "red", {"asset": "Spies", "system": "C3"})
        actions.buy(g, "red", {"asset": "Spies", "system": "A1"})
        self.assertEqual(f["faccreds"], 18)
        g.system("A1")["government"] = "blue"
        with self.assertRaises(RuleError):
            actions.buy(g, "red", {"asset": "Spears", "system": "A1"})
        g.faction("blue")["standing_orders"]["grant_permission_to"] = ["red"]
        actions.buy(g, "red", {"asset": "Spears", "system": "A1"})
        self.assertEqual(f["faccreds"], 14)

    def test_attack_damages_and_base_passes_damage_to_faction(self):
        g = self.at_turn_one()
        spears = next(a for a in g.assets("red") if a["name"] == "Spears")
        g.faction("blue")["standing_orders"]["base_absorbs"] = "always"
        full = g.faction("blue")["hp"]
        g.faction("red")["force"] = 20  # beats any defence roll, so the dice cannot decide the test
        combat.attack(g, "red", "A1", "blue", [spears["id"]])
        self.assertLess(g.faction("blue")["hp"], full)
        self.assertEqual(g.base("blue", "A1")["hp"], g.faction("blue")["hp"])

    def test_faction_at_zero_is_removed(self):
        g = self.at_turn_one()
        combat.damage_asset(g, g.base("blue", "A1"), 999, "red")
        self.assertFalse(g.faction("blue")["alive"])
        self.assertEqual(g.assets("blue"), [])
        self.assertEqual(g.living(), ["red"])

    def test_expand_move_repair_sell_refit(self):
        g = self.at_turn_one()
        f = g.faction("red")
        f["faccreds"] = 100
        spies = next(a for a in g.assets("red") if a["name"] == "Spies")
        spies["system"] = "B1"
        actions.expand(g, "red", {"system": "B1", "hp": 3})
        self.assertEqual(g.base("red", "B1")["hp"], 3)
        drop = g.new_asset("red", "Heavy Drop Assets", "A1", inactive=False)
        spears = next(a for a in g.assets("red") if a["name"] == "Spears")
        actions.use(g, "red", {"abilities": [{"asset": drop["id"], "kind": "move", "targets": [spears["id"]], "to": "B1"}]})
        self.assertEqual(spears["system"], "B1")
        spears["hp"] = 1
        before = f["faccreds"]
        actions.repair(g, "red", {"assets": [{"asset": spears["id"], "times": 2}]})
        self.assertEqual((spears["hp"], before - f["faccreds"]), (4, 3))
        actions.sell(g, "red", {"assets": [spears["id"]]})
        actions.refit(g, "red", {"asset": drop["id"], "to": "Harvesters"})
        self.assertEqual(drop["name"], "Harvesters")

    def test_unpaid_assets_are_lost_after_two_turns(self):
        g = self.at_turn_one()
        guns = g.new_asset("red", "Hired Guns", "A1", inactive=False)
        g.faction("red")["faccreds"] = 0
        actions.maintenance(g, "red")
        self.assertEqual(guns["unpaid"], 1)
        actions.maintenance(g, "red")
        self.assertNotIn(guns, g.state["assets"])

    def test_homeworld_move_and_seizure(self):
        g = self.at_turn_one()
        g.faction("red")["faccreds"] = 20
        next(a for a in g.assets("red") if a["name"] == "Spies")["system"] = "B1"
        actions.expand(g, "red", {"system": "B1", "hp": 4})
        actions.seize(g, "red", {"system": "B1"})
        for _ in range(3):
            actions.check_seizure(g, "red")
        self.assertEqual(g.system("B1")["government"], "red")
        actions.change_homeworld(g, "red", {"system": "B1"})
        for _ in range(g.faction("red")["moving"]["turns_left"]):
            actions.progress_move(g, "red")
        self.assertEqual(g.faction("red")["homeworld"], "B1")
        self.assertEqual(g.base("red", "B1")["max_hp"], max_hp(g.faction("red")))

    def test_referee_change_is_all_or_nothing(self):
        g = self.at_turn_one()
        path = g.runtime / "work" / "changes.json"
        path.write_text(json.dumps([{"op": "faccreds", "faction": "red", "amount": 5}, {"op": "nonsense"}]), encoding="utf-8")
        with self.assertRaises(RuleError):
            flow.rule(g, 0, "x", "y", path)
        self.assertEqual(g.faction("red")["faccreds"], 0)


class Soak(Base):
    """Many turns of random (often illegal) orders must never break the records."""

    def test_random_play(self):
        rng = random.Random(7)
        g = self.game(("red", "blue", "green", "gold", "grey"))
        play_turn(g)
        for turn in range(1, 41):
            flow.open_turn(g)
            while True:
                kind, fid, phase = flow.step(g)
                if kind == "faction":
                    answer(g, fid, phase, self.random_reply(rng, g, fid) if phase == "action" else {})
                elif kind == "queue":
                    flow.rule(g, g.state["referee_queue"][0]["id"], "No effect.", "Test.")
                elif kind == "referee":
                    flow.done(g)
                else:
                    break
            flow.commit(g)
            g = Game(g.root)
        self.assertEqual(g.committed()["turn"], 40)

    def random_reply(self, rng, g, fid):
        system = lambda: rng.choice(list(g.state["systems"]))
        mine = [a["id"] for a in g.assets(fid)] or ["none"]
        rival = rng.choice([f for f in g.state["factions"] if f != fid])
        here = g.assets(fid)
        spot = rng.choice(here)["system"] if here else "A1"
        action = rng.choice([
            {"type": "pass"},
            {"type": "buy", "asset": rng.choice(list(g.catalogue)), "system": rng.choice(["A1", spot])},
            {"type": "expand", "system": spot, "hp": rng.randint(1, 4)},
            {"type": "attack", "attacks": [{"system": spot, "target": rival, "attackers": [rng.choice(mine)]}]},
            {"type": "repair", "assets": [{"asset": rng.choice(mine), "times": 1}]},
            {"type": "sell", "assets": [rng.choice(mine)]},
            {"type": "seize", "system": spot},
            {"type": "change_homeworld", "system": spot},
            {"type": "use", "abilities": [{"asset": rng.choice(mine), "kind": "earn"}]},
            {"type": "use", "abilities": [{"asset": rng.choice(mine), "kind": "move", "to": system()}]},
        ])
        return {"action": action, "abandon_seizure": True, "standing_orders": {"attack_new_bases": True, "oppose_seizure": rng.random() < 0.5}}


if __name__ == "__main__":
    unittest.main()
