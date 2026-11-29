import time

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

import asyncio

import pytest

from app.llm.base import LLMError
from app.llm.cassette import CassetteLLM, _key


def test_miss_error_names_key_and_saves_prompt(tmp_path, monkeypatch):
    monkeypatch.setenv("CASSETTE_MISS_DIR", str(tmp_path / "misses"))
    llm = CassetteLLM(None, tmp_path / "c.json", mode="replay")
    with pytest.raises(LLMError) as exc:
        asyncio.run(llm.complete("unknown prompt"))
    short = _key("unknown prompt", None)[:12]
    assert "Cassette miss" in str(exc.value)
    assert short in str(exc.value)
    assert (tmp_path / "misses" / f"{short}.txt").read_text(encoding="utf-8") == "unknown prompt"