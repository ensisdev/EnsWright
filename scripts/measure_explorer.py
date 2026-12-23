"""Measure the explorer on real plugin JARs: how often faults are found, how often harmless plugins are blamed.

    python scripts/measure_explorer.py --seeds 5 --jobs 2

The fixtures were written together with the rules, so good numbers here say little about unknown plugins.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from enswright.explorer import collect_hints, explore  # noqa: E402
from enswright.explorer.targets import MockTarget  # noqa: E402

FAULTY = {"BrokenAltar": {"growth"}, "RefundTrade": {"gain"}, "OpenBank": {"gain", "balance"}, "LeakyMenu": {"gain", "error"}, "HeavyScan": {"lag"}}
HARMLESS = ("MobInvasion", "FairMarket")


def measure(name: str, seed: int, steps: int = 400, seconds: float = 40) -> dict:
    jar, start = ROOT / "dist" / "explorer-fixtures" / f"{name}.jar", time.monotonic()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        report = explore(MockTarget([jar], root=folder, spares=1), collect_hints(plugins=[jar]), seed=seed,
                         max_steps=steps, max_seconds=seconds, verify_seconds=60, slow_seconds=5)
    bugs = {f["kind"] for f in report["findings"] if f["tier"] == "bug" and f["status"] == "confirmed"}
    good = bool(bugs & FAULTY[name]) if name in FAULTY else not report["findings"]
    return {"plugin": name, "seed": seed, "ok": good, "bugs": sorted(bugs), "seconds": round(time.monotonic() - start),
            "steps": [f["steps_text"] for f in report["findings"]]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seeds", type=int, default=3); parser.add_argument("--jobs", type=int, default=2); parser.add_argument("--only", nargs="*")
    args = parser.parse_args()
    names = [n for n in (*FAULTY, *HARMLESS) if not args.only or n in args.only]
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = []
        for row in pool.map(lambda job: measure(*job), [(n, s) for s in range(1, args.seeds + 1) for n in names]):
            rows.append(row)
            print(json.dumps(row), flush=True)
    for name in names:
        mine = [r for r in rows if r["plugin"] == name]
        print(f"{name:12} {'faulty' if name in FAULTY else 'harmless':9} {sum(r['ok'] for r in mine)}/{len(mine)} as expected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
