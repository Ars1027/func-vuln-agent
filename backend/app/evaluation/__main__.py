"""Grade a complete prediction file with the instructor-provided Python evaluator."""

import argparse
import json
import runpy
from pathlib import Path


def grade(correct: int, reversed_pairs: int) -> str:
    levels = "ABCD"
    rank = sum(correct < threshold for threshold in (30, 25, 20))
    return levels[min(3, rank + int(2 * reversed_pairs > correct))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluator", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    evaluate = runpy.run_path(str(args.evaluator))["evaluate"]
    samples, unique_ids, counts = evaluate(args.dataset, args.result)
    if samples != 300 or unique_ids != 300 or sum(counts.values()) != 150:
        parser.exit(2, "Final grading requires 300 unique samples and 150 complete pairs.\n")
    print(
        json.dumps(
            {
                **counts,
                "grade": grade(counts["P-C"], counts["P-R"]),
                "false_positives": counts["P-V"] + counts["P-R"],
                "false_negatives": counts["P-B"] + counts["P-R"],
            }
        )
    )


if __name__ == "__main__":
    main()
