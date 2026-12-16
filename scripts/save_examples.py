"""
Run each example error once for real and save the result for the UI.

The UI shows these saved results instantly, so visitors to a public demo
can see real output without spending the daily model quota. Examples that
already have a result are skipped; pass --refresh to run them all again.

Usage:
    python -m scripts.save_examples
"""

import argparse
import json
import logging
import sys
import time
from datetime import date
from pathlib import Path

from agent.graph import run_agent

EXAMPLES_PATH = Path(__file__).parent.parent / "assets" / "examples.json"

logger = logging.getLogger(__name__)

# Saved for display; research notes are long and not shown in the UI
KEPT_FIELDS = (
    "category", "generated_patch", "sources", "history", "passed_review",
    "safety_issues", "redactions", "injection_warnings",
)


def main(argv: list[str]) -> int:
    """Fill in missing example results and save them."""
    parser = argparse.ArgumentParser(description="Save real results for the UI examples.")
    parser.add_argument("--refresh", action="store_true", help="Run every example again")
    args = parser.parse_args(argv)

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    examples = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))

    for example in examples:
        if "result" in example and not args.refresh:
            continue

        start_time = time.time()
        try:
            result = run_agent(example["input"])
        except Exception as e:  # noqa: BLE001 - keep the examples already saved
            logger.warning("%s failed and was not saved: %s", example["label"], str(e)[:150])
            continue

        example["result"] = {field: result[field] for field in KEPT_FIELDS}
        example["seconds"] = round(time.time() - start_time, 1)
        example["saved_on"] = date.today().isoformat()
        EXAMPLES_PATH.write_text(json.dumps(examples, indent=2) + "\n", encoding="utf-8")
        logger.info("Saved %s", example["label"])

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
