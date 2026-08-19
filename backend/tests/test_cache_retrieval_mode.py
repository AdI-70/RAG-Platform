"""A baseline run must never receive a cached hybrid answer (or the inverse)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.cache import generate_cache_key


def test_cache_key_isolated_by_retrieval_mode():
    hybrid = generate_cache_key("tenant", ["viewer"], "What depends on Redis?", 5, "hybrid")
    baseline = generate_cache_key("tenant", ["viewer"], "What depends on Redis?", 5, "vector_only")
    assert hybrid != baseline
