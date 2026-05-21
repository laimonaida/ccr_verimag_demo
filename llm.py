"""
LLM layer — OpenRouter chat client for the CCR pipeline.

The only model the pipeline uses is the Qwen chat LLM. Stance
classification (and predicate-form conversion) happen via chat calls
to this model. There is no local NLI model and no embedding model.

Set OPENROUTER_API_KEY in a .env file at the repository root.
"""

import os
import threading
import time

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()


LLM_MODEL = "qwen/qwen-2.5-72b-instruct"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# Novita advertises qwen-2.5-72b-instruct but rejects the chat/completions
# endpoint shape we use, so exclude it from OpenRouter's provider pool.
LLM_EXTRA_BODY = {"provider": {"ignore": ["Novita"]}}

_API_KEY = os.getenv("OPENROUTER_API_KEY")
if not _API_KEY:
    raise RuntimeError(
        "OPENROUTER_API_KEY not set. Copy .env.example to .env at the "
        "repository root and put your OpenRouter API key in it."
    )


def _is_429(exc: Exception) -> bool:
    """Detect upstream rate-limit errors (OpenRouter forwards the
    provider's 429 with the SDK's status_code set)."""
    if getattr(exc, "status_code", None) == 429:
        return True
    msg = str(exc)
    return "Error code: 429" in msg or "429 Too Many Requests" in msg


_client = None
_client_lock = threading.Lock()


def get_llm() -> OpenAI:
    """Lazily build the OpenRouter-backed OpenAI client."""
    global _client
    if _client is not None:
        return _client
    with _client_lock:
        if _client is None:
            _client = OpenAI(api_key=_API_KEY, base_url=OPENROUTER_BASE_URL)
        return _client


def chat_with_retry(client, *, max_retries: int = 3,
                    base_delay: float = 1.0, **kwargs):
    """client.chat.completions.create with exponential-backoff retry on
    429s. Injects the provider-routing config. Backoff: 1s, 2s, 4s."""
    kwargs.setdefault("extra_body", LLM_EXTRA_BODY)
    for attempt in range(max_retries + 1):
        try:
            return client.chat.completions.create(**kwargs)
        except Exception as exc:
            if attempt == max_retries or not _is_429(exc):
                raise
            time.sleep(base_delay * (2 ** attempt))
