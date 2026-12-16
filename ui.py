"""LUMINA web interface."""

import json
import logging
import os
import threading
import time
from datetime import date
from pathlib import Path

import streamlit as st

from agent.config import DAILY_QUOTA_MARKER, MAX_REVIEWS, MODEL_NAME, ConfigError
from agent.graph import run_agent
from agent.redact import describe

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

STYLE_PATH = Path(__file__).parent / "assets" / "style.css"
EXAMPLES_PATH = Path(__file__).parent / "assets" / "examples.json"

MAX_INPUT_CHARS = 5000

STEPS = (
    ("classifier", "Classify", "Pick the error type"),
    ("researcher", "Research", "Search the web"),
    ("coder", "Draft", "Write the fix"),
    ("reviewer", "Review", "Safety rules and AI check"),
)

EXAMPLES = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))


def demo_limit() -> int:
    """Return the daily cap on live runs for a public demo, or 0 for none."""
    return int(os.getenv("LUMINA_DEMO_DAILY_LIMIT", "0"))


@st.cache_resource
def live_run_counter() -> dict:
    """Count live runs per day, shared by every visitor to this server."""
    return {"day": date.today(), "count": 0, "lock": threading.Lock()}


def live_runs_left(limit: int, use_one: bool = False) -> int:
    """Return how many live runs remain today, after using one if asked and one is left."""
    counter = live_run_counter()

    with counter["lock"]:
        if counter["day"] != date.today():
            counter["day"], counter["count"] = date.today(), 0

        left = max(0, limit - counter["count"])
        if use_one and left:
            counter["count"] += 1
        return left


def take_live_run(limit: int) -> bool:
    """Use one of today's live runs, or return False if none are left."""
    return not limit or live_runs_left(limit, use_one=True) > 0


def use_example(example: dict) -> None:
    """Put an example error in the input box, with its saved result if any."""
    st.session_state.error_input = example["input"]
    st.session_state.pop("outcome", None)

    if "result" in example:
        st.session_state.outcome = {
            "result": example["result"],
            "seconds": example["seconds"],
            "saved_on": example["saved_on"],
        }


def clear_page() -> None:
    """Empty the input box and remove the last result."""
    st.session_state.error_input = ""
    st.session_state.pop("outcome", None)


def steps_html(active: int, attempt: int) -> str:
    """Build the progress strip. Every step before active is finished."""
    cards = []

    for index, (_, title, detail) in enumerate(STEPS):
        state = "done" if index < active else "active" if index == active else ""
        cards.append(f'<div class="step {state}"><strong>{title}</strong><span>{detail}</span></div>')

    note = f'<p class="attempt">Review asked for changes: attempt {attempt} of {MAX_REVIEWS}</p>' if attempt > 1 else ""
    return f'<div class="steps">{"".join(cards)}</div>{note}'


def analyze(error: str, progress) -> dict:
    """Run the agent with live progress and return what to show."""
    names = [name for name, _, _ in STEPS]
    attempt = 1

    def on_step(node: str, update: dict) -> None:
        nonlocal attempt

        active = names.index(node) + 1
        if node == "reviewer":
            active = 1
            attempt += 1

        progress.markdown(steps_html(active, attempt), unsafe_allow_html=True)

    progress.markdown(steps_html(0, attempt), unsafe_allow_html=True)
    start_time = time.time()

    try:
        return {"result": run_agent(error, on_step), "seconds": time.time() - start_time}

    except Exception as e:
        logger.exception("Run failed")
        return {"failure": e}

    finally:
        progress.empty()


def fix_as_markdown(result: dict) -> str:
    """Build the downloadable copy of the fix and its sources."""
    lines = [result["generated_patch"]]

    if result["sources"]:
        lines.extend(["", "## Sources"])
        lines.extend(f"[{i}] {source['title']}: {source['url']}" for i, source in enumerate(result["sources"], 1))

    return "\n".join(lines)


def show_failure(failure: Exception) -> None:
    """Explain a failed run."""
    message = str(failure)

    if isinstance(failure, ConfigError):
        st.error("**Setup Needed**")
        st.markdown(message)
    elif DAILY_QUOTA_MARKER in message:
        st.error("**Daily Gemini Quota Used**")
        st.markdown("The quota resets daily. Try again after the reset, or upgrade your Gemini plan.")
    elif "RESOURCE_EXHAUSTED" in message or "429" in message:
        st.error("**Gemini Rate Limit Reached**")
        st.markdown("Wait a minute and try again.")
    elif any(code in message for code in ("503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED")):
        st.error("**Gemini Is Busy Right Now**")
        st.markdown("This is usually temporary. Please try again shortly.")
    elif "No module named" in message:
        st.error("**Missing Package**")
        st.markdown("```bash\npip install -r requirements.txt\n```")
    else:
        st.error("**Unexpected Error**")
        st.markdown("Check your API keys and internet connection.")
        with st.expander("Details"):
            st.code(message)


def show_result(result: dict, seconds: float, saved_on: str | None = None) -> None:
    """Show the verdict, the fix and the evidence behind it."""
    history = result["history"]
    sources = result["sources"]
    passed = result["passed_review"]

    if saved_on:
        st.info(f"**Saved result** from a real run on {saved_on}, shown instantly. Click **Analyze error** to run it live.")

    if fallbacks := [model for model in result.get("models_used", []) if model != MODEL_NAME]:
        st.info(f"**{MODEL_NAME} was busy**, so part of this answer came from the fallback model {fallbacks[0]}.")

    if result["redactions"]:
        st.info(f"**Masked before sending:** {describe(result['redactions'])}. Gemini and Tavily never saw them.")

    if result["injection_warnings"]:
        phrases = ", ".join(f'"{phrase[:60]}"' for phrase in result["injection_warnings"][:3])
        st.warning(
            f"**This error contains text that looks like instructions to the AI**, such as {phrases}. "
            "LUMINA was told to treat it as data, but check the fix carefully before using it."
        )

    if result["safety_issues"]:
        issues = "\n".join(f"- {issue}" for issue in result["safety_issues"])
        st.error(f"**Unsafe commands found.** LUMINA could not remove them. Do not run:\n{issues}")
    elif passed:
        st.success("**Passed AI review.** LUMINA has not run this fix, so test it somewhere safe first.")
    elif history:
        st.warning(f"**This fix did not pass AI review.** {history[-1]['feedback']}")

    if not sources:
        st.warning("**No web sources were found.** This fix relies on the model's own knowledge.")

    type_column, review_column, sources_column, time_column = st.columns(4)
    type_column.metric("Error Type", result["category"].replace("_", " ").title())
    review_column.metric(
        "AI Review",
        "Passed" if passed else "Not passed",
        help="A second AI check of the written fix. The fix has not been run.",
    )
    sources_column.metric("Web Sources", len(sources))
    time_column.metric("Time", f"{seconds:.1f}s")

    st.subheader("Proposed fix")

    with st.container(border=True):
        st.markdown(result["generated_patch"])

    st.download_button(
        "Download as Markdown",
        fix_as_markdown(result),
        file_name="lumina-fix.md",
        mime="text/markdown",
        on_click="ignore",
    )

    sources_tab, reviews_tab = st.tabs([f"Sources ({len(sources)})", f"Reviews ({len(history)})"])

    with sources_tab:
        if not sources:
            st.caption("No web sources")
        for i, source in enumerate(sources, 1):
            st.markdown(f"[{i}] [{source['title']}]({source['url']})")

    with reviews_tab:
        for i, review in enumerate(history, 1):
            verdict = "Passed" if review["verdict"] == "CLEAN" else "Changes requested"
            if review.get("checked_by") == "rules":
                verdict += " by safety rules"
            st.markdown(f"**Review {i}: {verdict}**")
            st.caption(review["feedback"])


st.set_page_config(page_title="LUMINA", page_icon="⚡", layout="wide", initial_sidebar_state="collapsed")
st.markdown(f"<style>{STYLE_PATH.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)

st.markdown('<p class="brand">LUMINA</p>', unsafe_allow_html=True)
st.markdown(
    '<p class="tagline">Paste an error. Get a researched, reviewed fix to try yourself.</p>',
    unsafe_allow_html=True,
)

error_input = st.text_area(
    "Your error",
    key="error_input",
    placeholder="Paste an error message, stack trace or logs...",
    height=180,
)

st.caption(
    "Sent to Gemini and Tavily. Common keys, tokens and passwords are masked first, "
    "but remove any other private data yourself."
)

example_columns = st.columns(len(EXAMPLES))
for column, example in zip(example_columns, EXAMPLES, strict=True):
    column.button(
        example["label"],
        key=f"example_{example['label']}",
        on_click=use_example,
        args=(example,),
        use_container_width=True,
    )

analyze_column, clear_column = st.columns([4, 1])
submitted = analyze_column.button("Analyze error", key="analyze_button", type="primary", use_container_width=True)
clear_column.button("Clear", key="clear_button", on_click=clear_page, use_container_width=True)

limit = demo_limit()

# Filled in after any run below, so the count includes the run just made
limit_note = st.empty()
progress = st.empty()

if submitted:
    st.session_state.pop("outcome", None)

    if not error_input.strip():
        st.warning("Paste an error first.")
    elif len(error_input) > MAX_INPUT_CHARS:
        st.warning(f"That error is {len(error_input):,} characters. Paste the most relevant {MAX_INPUT_CHARS:,} or fewer.")
    elif not take_live_run(limit):
        st.warning(
            "**Today's live runs for this demo are used up.** Try the examples above, which show saved "
            "results from real runs, or run LUMINA yourself from its GitHub repository."
        )
    else:
        st.session_state.outcome = analyze(error_input, progress)

if limit:
    limit_note.caption(
        f"Public demo: {live_runs_left(limit)} of {limit} live runs left today for all visitors. "
        "The examples above show saved results and use none."
    )

outcome = st.session_state.get("outcome")

if outcome:
    st.divider()
    if "failure" in outcome:
        show_failure(outcome["failure"])
    else:
        show_result(outcome["result"], outcome["seconds"], outcome.get("saved_on"))

st.caption(f"LUMINA proposes fixes and never runs them. Model: {MODEL_NAME}")
