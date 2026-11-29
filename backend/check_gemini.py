"""Find out why Gemini calls hang or fail.

Save this file in D:\testflow\backend and run:   python check_gemini.py
It never prints your key. It takes at most about 2 minutes.
"""
import asyncio
import os
import socket
import time

from google import genai

from app.config import Settings

settings = Settings()
HOST = "generativelanguage.googleapis.com"
PROMPT = "Reply with the single word: ok"


def tcp_check() -> str:
    try:
        socket.create_connection((HOST, 443), timeout=10).close()
        return "OK (this PC can reach Google's API)"
    except Exception as exc:
        return f"FAIL {type(exc).__name__}: {exc}"


async def timed(label: str, call, limit: int = 30) -> None:
    started = time.time()
    try:
        reply = await asyncio.wait_for(call, limit)
        print(f"OK    {label}: {(reply.text or '').strip()[:40]!r} in {time.time() - started:.1f}s")
    except asyncio.TimeoutError:
        print(f"HANG  {label}: no answer after {limit}s")
    except Exception as exc:  # we want to see every kind of failure
        print(f"FAIL  {label}: {str(exc)[:220]}")


async def main() -> None:
    print("main model:", settings.gemini_model, "| fallback:", settings.gemini_fallback_model or "(none)",
          "| key set:", bool(settings.gemini_api_key))
    print("Network check:", await asyncio.to_thread(tcp_check))
    client = genai.Client(api_key=settings.gemini_api_key)
    for model in [settings.gemini_model, settings.gemini_fallback_model]:
        if not model:
            continue
        await timed(f"{model} / sync client", asyncio.to_thread(
            client.models.generate_content, model=model, contents=PROMPT))
        await timed(f"{model} / async client (what TestFlow uses)", client.aio.models.generate_content(
            model=model, contents=PROMPT))


asyncio.run(main())
os._exit(0)  # a hung background thread must not keep the program open