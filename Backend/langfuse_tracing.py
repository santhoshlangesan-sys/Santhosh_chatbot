import logging
import os

from langfuse import get_client
from openinference.instrumentation.openai_agents import OpenAIAgentsInstrumentor


logger = logging.getLogger(__name__)
_langfuse = None
_instrumentor: OpenAIAgentsInstrumentor | None = None


def setup_langfuse_tracing() -> None:
    global _instrumentor, _langfuse

    missing = [
        name
        for name in (
            "LANGFUSE_PUBLIC_KEY",
            "LANGFUSE_SECRET_KEY",
            "LANGFUSE_BASE_URL",
        )
        if not os.getenv(name)
    ]
    if missing:
        logger.warning(
            "Langfuse tracing is disabled because these environment variables "
            "are not set: %s",
            ", ".join(missing),
        )
        return

    if _langfuse is not None:
        return

    _instrumentor = OpenAIAgentsInstrumentor()
    _instrumentor.instrument()
    _langfuse = get_client()


def flush_langfuse_traces() -> None:
    if _langfuse is not None:
        _langfuse.flush()
