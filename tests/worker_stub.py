"""Offline stand-in for the polling process in the lifecycle test."""
import argparse
import json
from pathlib import Path
import signal
import sys
import time

parser = argparse.ArgumentParser()
parser.add_argument("--state-dir", type=Path, required=True)
parser.add_argument("--range-miles", type=int, required=True)
args, _ = parser.parse_known_args()
scenario = args.state_dir.name


def stop(_signal, _frame):
    if scenario == "slow-exit" and args.range_miles == 20:
        time.sleep(1.4)
    raise SystemExit(0)


signal.signal(signal.SIGTERM, stop)
tail = sys.stdin.readline().strip()
counter = args.state_dir / "starts"
starts = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(starts))

while True:
    state = "error" if scenario == "rapid-exits" and starts % 2 == 0 else "empty"
    print(json.dumps({
        "schema": 1, "state": state, "configured": True,
        "starts": starts, "rangeMiles": args.range_miles, "tail": tail,
    }), flush=True)
    if scenario == "rapid-exits" or (scenario == "healthy-run" and starts == 1):
        sys.exit(1)
    time.sleep(0.25)
