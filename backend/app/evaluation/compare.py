"""Compare two offline prediction files using the course's original pair ordering."""

import argparse
import json
import runpy
from collections import Counter
from pathlib import Path


def compare(samples, old, new):
    ids = {s["idx"] for s in samples}
    if (old.keys() | new.keys()) - ids:
        raise ValueError("Unknown prediction ID")
    counts = [Counter(), Counter()]
    coverage = [0, 0]
    gained, lost = [], []
    categories = {(1, 0): "P-C", (1, 1): "P-V", (0, 0): "P-B", (0, 1): "P-R"}
    for offset in range(0, len(samples), 2):
        a, b = sorted(samples[offset : offset + 2], key=lambda s: -s["target"])
        pair = [a["idx"], b["idx"]]
        available = [all(i in predictions for i in pair) for predictions in (old, new)]
        for i, ok in enumerate(available):
            coverage[i] += int(ok)
        if not all(available):
            continue
        before, after = [categories[tuple(p[i] for i in pair)] for p in (old, new)]
        counts[0][before] += 1
        counts[1][after] += 1
        if before != after and "P-C" in (before, after):
            (gained if after == "P-C" else lost).append(pair)
    return {
        "total_pairs": len(samples) // 2,
        "old_complete": coverage[0],
        "new_complete": coverage[1],
        "common_pairs": sum(counts[0].values()),
        "old_common": counts[0],
        "new_common": counts[1],
        "gained": gained,
        "lost": lost,
        "net_gain": len(gained) - len(lost),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("evaluator", "dataset", "old", "new"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    course = runpy.run_path(str(args.evaluator))
    print(
        json.dumps(
            compare(
                course["load_dataset"](args.dataset),
                course["load_predictions"](args.old),
                course["load_predictions"](args.new),
            ),
            indent=2,
        )
    )
