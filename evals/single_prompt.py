"""
A single-prompt baseline: ask the model once, with no research or review.

It answers the question "does the agent beat just asking the model?". The
prompt asks for the same category and the same fix sections as LUMINA,
with the same model, so the only difference is the agent's extra steps.

Run it on the 50 benchmark cases and compare:
    python -m evals.run --single-prompt
    python -m evals.compare
"""

from typing import Literal

from pydantic import BaseModel, Field

from agent.llm import call_llm_structured

PROMPT = """You are a Senior DevOps Engineer with 10+ years experience.

Read this error, pick ONE category, and write a fix.

Categories:
- SYNTAX_ERROR (Invalid code syntax, typos)
- LOGIC_ERROR (Wrong behavior, incorrect logic)
- ENVIRONMENT_ERROR (Docker, Kubernetes, Network, Config)
- DEPENDENCY_ERROR (Missing packages, version conflicts)
- PERMISSION_ERROR (Access denied, authentication issues)

ERROR MESSAGE:
{error}

Write the fix with the following sections:

1. ROOT CAUSE
   Explain why this error occurred in simple terms.

2. SOLUTION (Step-by-step)
   Provide clear, actionable steps to fix the problem.
   Include code if applicable.

3. VERIFICATION
   How to test that the fix works.

4. PREVENTION
   Best practice to avoid this error in the future.

Format clearly with headers. Be concise but complete."""


class SinglePromptAnswer(BaseModel):
    """The category and fix from one model call"""
    category: Literal[
        "SYNTAX_ERROR",
        "LOGIC_ERROR",
        "ENVIRONMENT_ERROR",
        "DEPENDENCY_ERROR",
        "PERMISSION_ERROR",
    ]
    fix: str = Field(description="The full fix in Markdown, with the four sections")


def run_single_prompt(error: str) -> dict:
    """Answer an error with one model call, shaped like an agent result."""
    answer = call_llm_structured(SinglePromptAnswer, PROMPT.format(error=error))

    return {
        "category": answer.category,
        "generated_patch": answer.fix,
        "sources": [],
        "history": [],
        "passed_review": False,
        "safety_issues": [],
        "redactions": [],
        "injection_warnings": [],
    }
