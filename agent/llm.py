"""Gemini access with retries, and a fallback model for provider outages."""

import logging
import os
import random
import time
from contextvars import ContextVar
from functools import lru_cache

from langchain_google_genai import ChatGoogleGenerativeAI

from agent.config import (
    DAILY_QUOTA_MARKER,
    FALLBACK_MODEL,
    LLM_TIMEOUT_SECONDS,
    MODEL_NAME,
    RETRYABLE_ERRORS,
    TEMPERATURE,
    ConfigError,
)

logger = logging.getLogger(__name__)


_models_used: ContextVar[list[str] | None] = ContextVar("models_used", default=None)


def start_tracking_models() -> None:
    """Start recording which models answer calls in this run."""
    _models_used.set([])


def models_used() -> list[str]:
    """Return each model that answered a call since tracking started, in order."""
    return list(dict.fromkeys(_models_used.get() or []))


def fallback_model() -> str:
    """Return the fallback model, or an empty string if it is turned off."""
    return os.getenv("LUMINA_FALLBACK_MODEL", FALLBACK_MODEL)


@lru_cache(maxsize=2)
def get_llm(model: str = MODEL_NAME) -> ChatGoogleGenerativeAI:
    """Create a Gemini client the first time each model is needed."""
    api_key = os.getenv("GOOGLE_API_KEY")

    if not api_key:
        raise ConfigError("GOOGLE_API_KEY is not set. Add it to your .env file.")

    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        temperature=TEMPERATURE,
        timeout=LLM_TIMEOUT_SECONDS,
        max_retries=1    # invoke_with_retry handles retries, so the SDK must not multiply them
    )


def invoke_with_retry(runnable, prompt: str, max_retries: int = 3):
    """
    Invoke a model with exponential backoff on temporary provider errors.

    Args:
        runnable: The model or structured-output model to call
        prompt: The prompt to send
        max_retries: Maximum number of attempts

    Returns:
        The model's response
    """
    for attempt in range(max_retries):
        try:
            return runnable.invoke(prompt)

        except Exception as e:
            error_msg = str(e)
            is_temporary = (
                any(code in error_msg for code in RETRYABLE_ERRORS)
                and DAILY_QUOTA_MARKER not in error_msg
            )

            if is_temporary and attempt < max_retries - 1:
                wait_time = 2 ** (attempt + 1) + random.uniform(0, 1)
                logger.warning("Temporary provider error. Retrying in %.1fs.", wait_time)
                time.sleep(wait_time)
                continue

            raise


def invoke_with_fallback(prepare, prompt: str):
    """
    Call the main model, and the fallback model if the main one is unavailable.

    prepare turns a model client into the runnable to call, such as adding
    structured output. Only provider errors switch models; anything else,
    such as a bad schema, is raised as it would be without a fallback.
    """
    try:
        result = invoke_with_retry(prepare(get_llm()), prompt)
        used = MODEL_NAME

    except Exception as e:
        fallback = fallback_model()
        if not fallback or not any(code in str(e) for code in RETRYABLE_ERRORS):
            raise

        logger.warning("%s is unavailable (%s). Using %s instead.", MODEL_NAME, str(e)[:80], fallback)
        result = invoke_with_retry(prepare(get_llm(fallback)), prompt)
        used = fallback

    if (tracked := _models_used.get()) is not None:
        tracked.append(used)
    return result


def call_llm(prompt: str) -> str:
    """Call Gemini and return plain text."""
    return invoke_with_fallback(lambda llm: llm, prompt).text


def call_llm_structured(schema, prompt: str):
    """Call Gemini and return a validated instance of schema."""
    result = invoke_with_fallback(lambda llm: llm.with_structured_output(schema), prompt)

    if result is None:
        raise ValueError(f"Model returned no valid {schema.__name__}.")

    return result
