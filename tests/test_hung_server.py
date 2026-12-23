"""A model server that accepts connections and never answers: what the two clients raise, and
how timeouts in a row are counted. No database."""

import pytest

from embedding_stub import StubEmbed
from gcwrapped.retrieval.client import EmbedFailure, EmbedTimeout, LlamaCppEmbedder
from gcwrapped.tagging.llamacpp import LlamaCppProvider
from gcwrapped.tagging.model import EMBED_MODEL_ID, MODEL_ID
from gcwrapped.tagging.provider import (
    MAX_CONSECUTIVE_TIMEOUTS,
    ProviderUnavailable,
    ServerNotResponding,
    TagFailure,
    TagTimeout,
    TimeoutStreak,
)
from tagging_stub import StubLlm

SENTINEL = "SENTINELTEXT"


def test_a_tag_that_times_out_is_a_tag_timeout_after_two_requests() -> None:
    with StubLlm(mode="slow") as stub:
        provider = LlamaCppProvider(stub.url, model_id=MODEL_ID, timeout=0.2)
        with pytest.raises(TagTimeout) as caught:
            provider.tag("S", SENTINEL)
        assert len(stub.requests) == 2
    assert SENTINEL not in repr(caught.value) and caught.value.__cause__ is None


@pytest.mark.parametrize("mode", ["invalid", "error500"])
def test_an_invalid_answer_or_an_http_error_is_a_plain_tag_failure(mode: str) -> None:
    with StubLlm(mode=mode) as stub, pytest.raises(TagFailure) as caught:
        LlamaCppProvider(stub.url, model_id=MODEL_ID).tag("S", "U")
    assert type(caught.value) is TagFailure


def test_a_slow_embed_server_is_an_embed_timeout_with_no_text() -> None:
    with StubEmbed(mode="slow") as stub:
        client = LlamaCppEmbedder(stub.url, model_id=EMBED_MODEL_ID, timeout=0.2)
        with pytest.raises(EmbedTimeout) as caught:
            client.embed([SENTINEL])
    assert SENTINEL not in repr(caught.value) and caught.value.__cause__ is None
    assert issubclass(EmbedTimeout, EmbedFailure)


def test_the_streak_stops_at_the_limit_and_a_reset_starts_over() -> None:
    assert MAX_CONSECUTIVE_TIMEOUTS == 3
    assert issubclass(ServerNotResponding, ProviderUnavailable)
    streak = TimeoutStreak()
    streak.timed_out()
    streak.timed_out()
    streak.reset()
    streak.timed_out()
    streak.timed_out()
    with pytest.raises(ServerNotResponding):
        streak.timed_out()
