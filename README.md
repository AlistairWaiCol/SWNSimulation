# Faction simulation engine

A coordinator and isolated faction agents playing the faction rules of *Stars Without Number* (Revised Edition),
run with Claude Code. This repository holds code only: no rulebook text, setting material or game records.

## Set up

1. Python 3.12+, Claude Code 2.1.295+ signed in, and `pdftotext`.
2. `runtime/config.json`: `{"project": "path to your private project folder"}`.
3. In that folder's `07 - Records`: `setup.json` (systems and factions) and `catalogue.json`, built from your own
   copy of the rulebook with `python tools/build_catalogue.py rulebook.pdf catalogue.json`.
4. Optional: open this folder once with `claude` and accept the workspace trust prompt, which also enables the
   second copy of the access hook in each agent file.

## Run

    python run.py --turn-zero     declarations only
    python run.py --turns 3       the next three turns

Create `runtime/PAUSE` to stop before the next turn. After a halt, read `runtime/HALT.txt`.

## Test

    python -m unittest
