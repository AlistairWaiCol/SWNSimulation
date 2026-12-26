"""PreToolUse on anything that changes files: refuse while halted or unverified."""
import pathlib, sys

RUNTIME = pathlib.Path(__file__).resolve().parent.parent / "runtime"
if (RUNTIME / "HALT.txt").exists() or (RUNTIME / "pending.json").exists():
    print("HALTED: a faction call failed or was never verified. Stop and tell the user.", file=sys.stderr)
    sys.exit(2)
