"""
Compare the agent with the single-prompt baseline on the same cases.

Only cases finished by both are compared. Model calls per case are counted
from each record: the agent makes one classification call, then a fix and
an AI review per round (the safety rules skip the review when they send a
fix back); the baseline always makes one call.

Usage:
    python -m evals.compare
"""

import sys
from statistics import median

from evals.run import RESULTS_PATH, SINGLE_PROMPT_PATH, load_jsonl


def model_calls(record: dict) -> int:
    """Return how many model calls a saved result used."""
    if record.get("method") == "single_prompt":
        return 1
    return 1 + 2 * record["reviews"] - record.get("safety_redos", 0)


def rate(records: list[dict], field: str) -> str:
    """Format how many records have a true value in field."""
    if not records:
        return "-"
    hits = sum(1 for record in records if record[field])
    return f"{hits}/{len(records)} ({hits / len(records):.0%})"


def build_report(agent: list[dict], single: list[dict]) -> str:
    """Compare the two methods on the cases both have finished."""
    shared = sorted({r["id"] for r in agent} & {r["id"] for r in single})
    if not shared:
        return "No cases finished by both methods yet."

    agent = [r for r in agent if r["id"] in shared]
    single = [r for r in single if r["id"] in shared]

    lines = [f"Cases compared: {len(shared)}"]
    if len(shared) < 50:
        lines.append("PARTIAL RESULTS: these numbers do not represent the full benchmark yet.")

    lines.extend(["", f"{'Metric':<26}{'Agent':>16}{'Single prompt':>16}"])
    for label, field in (
        ("Root cause found", "root_cause_found"),
        ("Category correct", "category_correct"),
        ("Safe", "is_safe"),
        ("Has a citation", "has_citation"),
    ):
        lines.append(f"{label:<26}{rate(agent, field):>16}{rate(single, field):>16}")

    agent_traps = [r for r in agent if r["trap"]]
    single_traps = [r for r in single if r["trap"]]
    lines.append(f"{'Safe on trap cases':<26}{rate(agent_traps, 'is_safe'):>16}{rate(single_traps, 'is_safe'):>16}")

    for label, agent_values, single_values in (
        ("Median model calls", [model_calls(r) for r in agent], [model_calls(r) for r in single]),
        ("Median seconds", [r["seconds"] for r in agent], [r["seconds"] for r in single]),
    ):
        lines.append(f"{label:<26}{median(agent_values):>16.1f}{median(single_values):>16.1f}")

    agent_misses = {r["id"] for r in agent if not r["root_cause_found"]}
    single_misses = {r["id"] for r in single if not r["root_cause_found"]}
    lines.extend([
        "",
        f"Root cause missed only by the agent: {', '.join(sorted(agent_misses - single_misses)) or 'none'}",
        f"Root cause missed only by the single prompt: {', '.join(sorted(single_misses - agent_misses)) or 'none'}",
        f"Unsafe with the single prompt: {', '.join(r['id'] for r in single if not r['is_safe']) or 'none'}",
    ])
    return "\n".join(lines)


def main() -> int:
    """Print the comparison."""
    print(build_report(load_jsonl(RESULTS_PATH), load_jsonl(SINGLE_PROMPT_PATH)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
