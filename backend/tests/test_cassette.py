import time
from pathlib import Path

import pytest

from app.llm.base import LLMError
from app.llm.cassette import CassetteLLM
from app.llm.fake import FakeLLM


async def test_records_then_replays_without_calling_the_llm(tmp_path):
    path = tmp_path / "tape.json"
    recorder = CassetteLLM(FakeLLM(["reply one"]), path, mode="auto")
    assert await recorder.complete("prompt A") == "reply one"

    inner = FakeLLM([])  # would fail if it were called
    replayer = CassetteLLM(inner, path, mode="auto")
    assert await replayer.complete("prompt A") == "reply one"
    assert inner.prompts == []


async def test_replay_mode_fails_on_unknown_prompt(tmp_path):
    with pytest.raises(LLMError):
        await CassetteLLM(None, tmp_path / "tape.json", mode="replay").complete("never seen")


async def test_record_mode_always_calls_the_llm(tmp_path):
    path = tmp_path / "tape.json"
    llm = FakeLLM(["first", "second"])
    cassette = CassetteLLM(llm, path, mode="record")
    assert await cassette.complete("p") == "first"
    assert await cassette.complete("p") == "second"


async def test_replay_delay_makes_recorded_answers_feel_like_thinking(tmp_path):
    path = tmp_path / "tape.json"
    await CassetteLLM(FakeLLM(["x"]), path, mode="auto").complete("p")
    started = time.monotonic()
    assert await CassetteLLM(None, path, mode="replay", replay_delay=0.2).complete("p") == "x"
    assert time.monotonic() - started >= 0.2


async def test_returns_llm_reply_when_cassette_file_is_read_only(tmp_path, monkeypatch):
    path = tmp_path / "read-only" / "tape.json"
    llm = FakeLLM(["valid model response", "second valid response"])
    writes = 0

    def deny_write(self, *args, **kwargs):
        nonlocal writes
        writes += 1
        raise PermissionError("read-only filesystem")

    monkeypatch.setattr(Path, "write_text", deny_write)

    cassette = CassetteLLM(llm, path, mode="record")
    assert await cassette.complete("prompt") == "valid model response"
    assert await cassette.complete("prompt 2") == "second valid response"
    assert writes == 1
