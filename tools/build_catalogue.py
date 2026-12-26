"""Build catalogue.json from your own copy of the rulebook PDF. Needs pdftotext.

Usage: python tools/build_catalogue.py rulebook.pdf path/to/catalogue.json
The output contains rulebook text: keep it out of the repository.
"""
import json, pathlib, re, subprocess, sys

ROW = re.compile(r"^(?P<name>[A-Z][A-Za-z&' ]+?) (?P<hp>\d+|\*) (?P<cost>\d+|\*) (?P<tl>\d) "
                 r"(?P<type>Military Unit|Special Forces|Facility|Starship|Spaceship|Tactic|Logistics Facility|Special) (?P<rest>.+)$")
DICE = r"(\d+d\d+(?:[+-]\d+)?)"
UPKEEP = {"Capital Fleet": 2, "Scavenger Fleet": 2, "Mercenaries": 1, "Pretech Researchers": 1}


def main(pdf, out):
    text = subprocess.run(["pdftotext", "-f", "222", "-l", "227", "-raw", pdf, "-"], capture_output=True, check=True)
    lines = text.stdout.decode("utf-8", "replace").replace("\f", "\n").split("\n")
    assets, attr, rating = {}, None, None
    for line in (l.strip() for l in lines):
        head = re.match(r"^(Cunning|Force|Wealth) (\d)$", line)
        if head:
            attr, rating = head[1].lower(), int(head[2])
            continue
        m = ROW.match(line)
        if not m or m["name"] == "Base of Influence" or not attr:
            continue
        rest = m["rest"]
        flags = re.search(r"((?:[APS](?:, )?)+)$", rest)
        flags = flags[1].replace(" ", "").split(",") if flags else []
        attack = re.match(r"(Cunning|Force|Wealth) vs\.? (Cunning|Force|Wealth),? (.*)", rest)
        attack_dice = counter = None
        tail = rest
        if attack:
            tail = attack[3]
            first = re.match(DICE + r"(?: damage)? ?|[Ss]pecial ?", tail)
            if first:
                attack_dice = first[1]
                tail = tail[first.end():]
        elif tail.startswith("None"):
            tail = tail[4:].strip()
        found = re.match(DICE, tail)
        if found:
            counter = found[1]
        assets[m["name"]] = {
            "attribute": attr, "rating": rating, "hp": int(m["hp"]), "cost": int(m["cost"]), "tl": int(m["tl"]),
            "type": "Starship" if m["type"] == "Spaceship" else m["type"],
            "attack": [attack[1].lower(), attack[2].lower(), attack_dice] if attack else None,
            "counter": counter, "permission": "P" in flags, "ability": "A" in flags, "special": "S" in flags,
            "upkeep": UPKEEP.get(m["name"], 0),
        }
    # Ability text, for the referee and for owners' briefings.
    body = "\n".join(lines)
    for name, a in assets.items():
        stem = {"Seductress": "Seductresse", "Bank": "Bank Asset", "Pretech Manufactory": "Pretech Manufactorie"}.get(name, name.rstrip("s"))
        m = re.search(r"^" + re.escape(stem) + r"(?:s|es)? ?: (.*?)(?=^[A-Z][A-Za-z&' ]{2,30} ?: |^Asset HP|^Eliminating |^\d{3}|\Z)", body, re.M | re.S)
        a["text"] = re.sub(r"-\n", "", m[1]).replace("\n", " ").strip() if m else ""
    pathlib.Path(out).write_text(json.dumps(assets, indent=1, sort_keys=True), encoding="utf-8")
    missing = [n for n, a in assets.items() if not a["text"]]
    print(f"{len(assets)} assets; without ability text: {missing}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
