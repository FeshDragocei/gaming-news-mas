"""Быстрая диагностика ответа модели Curator."""
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.getenv("OPENROUTER_API_KEY"),
    timeout=60.0,
    max_retries=0,
)
prompt = (ROOT / "harness" / "curator.md").read_text(encoding="utf-8")
payload = {
    "max_posts": 10,
    "candidates": [
        {
            "id": f"c{i}",
            "title": f"Test news {i}",
            "source": "IGN",
            "url": f"https://example.com/{i}",
            "published_at": "2026-11-25T10:00:00Z",
            "snippet": "Test snippet",
        }
        for i in range(10)
    ],
}
response = client.chat.completions.create(
    model="deepseek/deepseek-v4.1-flash-1017",
    messages=[
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ],
    temperature=0.2,
    max_tokens=2500,
    response_format={"type": "json_object"},
)
choice = response.choices[0]
print("finish_reason:", choice.finish_reason)
print("model:", response.model)
print("usage:", response.usage)
print("content:", repr(choice.message.content)[:3000])
print("reasoning:", repr(getattr(choice.message, "reasoning", None))[:3000])
