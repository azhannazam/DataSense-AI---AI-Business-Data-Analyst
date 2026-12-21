"""The summary: sentences written by code (`sentences.py`), chosen by the model."""

import json
import re
from typing import Any

from app import prompts
from app.clients.ollama import LLM
from app.narrative import sentences, templates

MOST = 3


def schema(names: list[str]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": ["sentences"], "properties": {
        "sentences": {"type": "array", "minItems": 1, "maxItems": MOST, "items": {"enum": names}}}}


def chosen(reply: str, offered: dict[str, str]) -> str | None:
    """The chosen sentences as one text, or None if the reply is unusable."""
    try:
        picked = json.loads(reply)["sentences"]
        names = list(dict.fromkeys(n for n in picked if isinstance(n, str) and n in offered)) if isinstance(picked, list) else []
    except (ValueError, KeyError, TypeError):
        return None
    return " ".join(offered[n] for n in names[:MOST]) or None


async def narrate(llm: LLM, model: str, conversation: list[dict[str, str]], facts: dict[str, Any],
                  filters: list[tuple[str, str, str]], enabled: bool = True) -> tuple[str, str, int]:
    """(text, source, milliseconds). Continues the SQL conversation, so the model need not read the schema again."""
    text, source, spent = templates.answer(facts, filters), "TEMPLATE", 0
    offered = sentences.write(facts) if enabled and facts["row_count"] else {}
    if len(offered) > 1:
        # Cell text must not be able to close the <facts> block.
        listed = "\n".join(f"{name}: {re.sub(r'[<>]+', ' ', s)}" for name, s in offered.items())
        reply = await llm.chat(model, [*conversation, {"role": "user", "content": f"{prompts.load(prompts.NARRATIVE)}\n\n<facts>\n{listed}\n</facts>"}],
                               schema(list(offered)), max_tokens=80)
        spent = reply.ms
        if summary := chosen(reply.text, offered):
            text, source = summary, "LLM_VERIFIED"
    if facts["truncated"]:
        text += f" Only the first {facts['row_count']:,} rows were read."
    return text, source, spent
