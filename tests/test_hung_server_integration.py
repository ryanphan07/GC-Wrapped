"""The tagging run, the tag eval and the embedding run against a server that stops answering,
in gcw_test. The warehouses are the stand-ins of the tagging and retrieval tests."""

from collections.abc import Sequence

import pytest

from embedding_stub import StubEmbed
from gcwrapped.labeling.source import load_eligible
from gcwrapped.retrieval import commands as retrieval_commands
from gcwrapped.retrieval.client import EmbedTimeout, LlamaCppEmbedder
from gcwrapped.retrieval.embed import run_embed
from gcwrapped.tagging import commands, evaluation
from gcwrapped.tagging.llamacpp import LlamaCppProvider
from gcwrapped.tagging.model import MODEL_ID
from gcwrapped.tagging.provider import ServerNotResponding, Tag, TagFailure, TagTimeout
from gcwrapped.tagging.runner import run_tagging
from tagging_stub import StubLlm
from test_retrieval_integration import EMBED_ID, _client, _stored
from test_retrieval_integration import warehouse as embed_warehouse
from test_tagging_integration import ELIGIBLE, SENTINEL, _rows
from test_tagging_integration import warehouse as tag_warehouse

pytestmark = pytest.mark.integration

__all__ = ["embed_warehouse", "tag_warehouse"]  # fixtures, imported for pytest to find


class Scripted:
    """A TagProvider that follows a script, one step per call: "ok", "timeout" or "fail"."""

    model_id = "scripted"

    def __init__(self, *script: str) -> None:
        self.script = script
        self.calls = 0

    def tag(self, system: str, user: str) -> Tag:
        step = self.script[self.calls]
        self.calls += 1
        if step == "timeout":
            raise TagTimeout
        if step == "fail":
            raise TagFailure
        return Tag("food", "neutral")


def test_three_timeouts_in_a_row_stop_tagging_and_keep_the_batch(tag_warehouse: str) -> None:
    provider = Scripted("ok", "timeout", "timeout", "timeout", "ok")
    with pytest.raises(ServerNotResponding):
        run_tagging(tag_warehouse, provider, batch_size=100)
    assert provider.calls == 4  # nothing is sent after the third timeout
    assert len(_rows(tag_warehouse)) == 1


def test_the_count_carries_over_batches(tag_warehouse: str) -> None:
    provider = Scripted("timeout", "timeout", "timeout", "ok", "ok")
    with pytest.raises(ServerNotResponding):
        run_tagging(tag_warehouse, provider, batch_size=1)
    assert provider.calls == 3


@pytest.mark.parametrize("other", ["ok", "fail"])
def test_any_other_outcome_resets_the_count(tag_warehouse: str, other: str) -> None:
    provider = Scripted("timeout", "timeout", other, "timeout", "timeout")
    result = run_tagging(tag_warehouse, provider)
    assert provider.calls == ELIGIBLE
    assert result.tagged + result.failures == ELIGIBLE


def test_plain_failures_never_stop_tagging(tag_warehouse: str) -> None:
    result = run_tagging(tag_warehouse, Scripted(*["fail"] * ELIGIBLE))
    assert result.failures == ELIGIBLE


def test_the_tag_eval_stops_the_same_way_and_returns_no_rows(tag_warehouse: str) -> None:
    index = load_eligible(tag_warehouse)
    ids = [m for thread in index.ids_by_thread().values() for m in thread]
    provider = Scripted("ok", "timeout", "timeout", "timeout", "ok")
    with pytest.raises(ServerNotResponding):
        evaluation.run_model(provider, index, ids)
    assert provider.calls == 4
    reset = Scripted("timeout", "timeout", "ok", "timeout", "timeout")
    assert len(evaluation.run_model(reset, index, ids)) == ELIGIBLE


class Hung:
    """An Embedder that always times out."""

    model_id = EMBED_ID

    def __init__(self) -> None:
        self.sizes: list[int] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.sizes.append(len(texts))
        raise EmbedTimeout


def test_embedding_stops_after_three_requests_and_a_rerun_completes(embed_warehouse: str) -> None:
    with StubEmbed() as stub:
        client = _client(stub)

        class HangsLater(Hung):
            def embed(self, texts: Sequence[str]) -> list[list[float]]:
                if not self.sizes:
                    self.sizes.append(0)
                    return client.embed(texts)
                return super().embed(texts)

        hung = HangsLater()
        with pytest.raises(ServerNotResponding):
            run_embed(embed_warehouse, hung, batch_size=3)
        assert hung.sizes == [0, 3, 1, 1]  # the batch, then two of its windows alone
        assert len(_stored(embed_warehouse)) == 3
        finish = run_embed(embed_warehouse, client, batch_size=3)
    assert (finish.already_current, finish.embedded) == (3, 5)


def test_the_tag_command_prints_one_fixed_line(
    tag_warehouse: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with StubLlm(mode="slow") as stub:
        monkeypatch.setenv("GCW_LLM_URL", stub.url)
        monkeypatch.setattr(
            commands,
            "_provider",
            lambda model_id: LlamaCppProvider(stub.url, model_id=model_id, timeout=0.1),
        )
        assert commands.run_tag(model_id=MODEL_ID, start_db=None, start_llm=None) == 1
        assert len(stub.requests) == 6  # three messages, two attempts each
    out = capsys.readouterr()
    assert out.out == "tag: failed at tagging (ServerNotResponding)\n"
    assert SENTINEL not in out.out + out.err


def test_the_embed_command_prints_one_fixed_line(
    embed_warehouse: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with StubEmbed(mode="slow") as stub:
        monkeypatch.setenv("GCW_EMBED_URL", stub.url)
        monkeypatch.setattr(
            retrieval_commands,
            "local_embedder",
            lambda: LlamaCppEmbedder(stub.url, model_id=EMBED_ID, timeout=0.1),
        )
        assert retrieval_commands.run_embed(start_db=None, start_service=None) == 1
        assert len(stub.requests) == 3
    out = capsys.readouterr()
    assert out.out == "embed: failed at embedding (ServerNotResponding)\n"
    assert "SENDER" not in out.out + out.err and "alpha" not in out.out + out.err
