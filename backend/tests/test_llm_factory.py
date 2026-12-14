from app.config import Settings
from app.llm.cassette import CassetteLLM
from app.llm.factory import build_llm
from app.llm.fake import FakeLLM


async def test_replay_needs_no_api_key_and_answers_from_the_recording(tmp_path):
    path = tmp_path / "tape.json"
    await CassetteLLM(FakeLLM(["recorded answer"]), path, mode="auto").complete("a prompt")

    settings = Settings(_env_file=None, llm_cassette_path=str(path), llm_cassette_mode="replay", gemini_api_key="")
    llm = build_llm(settings)  # must not raise "GEMINI_API_KEY is not set"
    assert await llm.complete("a prompt") == "recorded answer"
