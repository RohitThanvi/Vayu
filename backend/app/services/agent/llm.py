"""llm.py - the one place the agent calls a language model (Groq, same client and model as services/llm_client.py). Used only by the planner's fallback, and only for JSON that is validated afterwards."""
from __future__ import annotations


def groq_json(system: str, user: str) -> str:
    from .. import llm_client                      # raises EnvironmentError when GROQ_API_KEY is not configured; the planner turns that into a plain message
    client = llm_client._get_client()
    resp = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0.0, max_tokens=800, reasoning_effort="low",
    )
    return resp.choices[0].message.content or ""
