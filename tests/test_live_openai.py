"""Live OpenAI check with diagnostics. Makes a few tiny real requests (explanation, extraction)."""
import asyncio
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from openai import APIStatusError, AsyncOpenAI
from actions import ai, extract  # also loads .env


def mask(key):
    return f"{key[:7]}...{key[-4:]} (length {len(key)})" if len(key) > 12 else ("MISSING" if not key else "too short")


async def main():
    key = os.getenv("OPENAI_API_KEY", "")
    model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    print(f"key:      {mask(key)}")
    print(f"model:    {model}")
    print(f"base url: {os.getenv('OPENAI_BASE_URL') or 'default (api.openai.com)'}")
    print(f"org/proj: {os.getenv('OPENAI_ORG_ID') or '-'} / {os.getenv('OPENAI_PROJECT_ID') or '-'}  (set in your shell? these override the key's own project)")

    # 1. Can this key reach the API and see the model at all?
    try:
        async with AsyncOpenAI(timeout=15.0, max_retries=0) as client:
            ids = {m.id async for m in client.models.list()}
        print(f"models.list: OK ({len(ids)} models); {model} visible: {model in ids}")
        print("available:", ", ".join(sorted(ids)))
    except APIStatusError as error:
        print(f"models.list: HTTP {error.status_code} code={error.code!r} message={error.message!r}")
    except Exception as error:
        print(f"models.list: {type(error).__name__}: {ai.error_reason(error)}")

    # 2. The actual call the bot makes
    text, reason = await ai.ask('arc_tradeoff', {
        'current': {'height': 90, 'apex_time': 0.429, 'horizontal_reach': 514.3},
        'calculated': {'jump_velocity': 600, 'gravity_scale': 2.041,
                       'height': 90, 'apex_time': 0.30, 'horizontal_reach': 360},
        'constraint': 'Preserve height and explain the timing/reach tradeoff without changing values.',
    }, verbose=True)
    if text is None:
        raise SystemExit(f"FAIL chat completion: {reason}")
    print(f"reply: {text}")
    print("PASS: live OpenAI explanation received")

    # 3. Structured extraction: messy wording the regexes cannot read, validated against the text
    messy = {
        "settings": ("my jump z is 420 and gravity is default, I run at 600", extract.settings, (420, 1, 600)),
        "observation": ("apex took about 310 milliseconds and rose 88 units", extract.observation, (0.31, 88)),
        "symptom": ("it's not floaty at all, it feels way too snappy", extract.symptom, "too_sharp"),
    }
    for name, (message, function, expected) in messy.items():
        got = await function(message)
        print(f"extract {name}: {message!r} -> {got!r}")
        if got != expected:
            raise SystemExit(f"FAIL extraction {name}: expected {expected!r}")
    print("PASS: live structured extraction")


if __name__ == '__main__':
    asyncio.run(main())
