from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from common import trace_event
from config import DEFAULT_MODEL, LLM_NUM_CTX


def make_llm() -> ChatOllama:
    return ChatOllama(
        model=DEFAULT_MODEL,
        temperature=0,
        num_ctx=LLM_NUM_CTX,
    )


def response_text(resp: Any) -> str:
    content = getattr(resp, "content", resp)

    if isinstance(content, list):
        return "\n".join(str(x) for x in content)

    return str(content)


def extract_json(text: str) -> Dict[str, Any]:
    text = text.strip()

    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]

    return json.loads(text)


def validate_llm_json_object(
    data: Dict[str, Any],
    *,
    required: Optional[Dict[str, type | tuple[type, ...]]] = None,
    enum_values: Optional[Dict[str, set[str]]] = None,
) -> Dict[str, Any]:
    errors = []
    required = required or {}
    enum_values = enum_values or {}

    for key, expected_type in required.items():
        if key not in data:
            errors.append(f"missing required key: {key}")
            continue
        if not isinstance(data[key], expected_type):
            if isinstance(expected_type, tuple):
                names = ", ".join(t.__name__ for t in expected_type)
            else:
                names = expected_type.__name__
            errors.append(f"{key} must be {names}")

    for key, allowed in enum_values.items():
        value = data.get(key)
        if value is not None and str(value) not in allowed:
            errors.append(f"{key} must be one of: {', '.join(sorted(allowed))}")

    if errors:
        return {**data, "schema_error": errors}
    return data


def llm_json(
    system: str,
    user: str,
    *,
    label: str = "llm_json",
    thread_id: Optional[str] = None,
    required: Optional[Dict[str, type | tuple[type, ...]]] = None,
    enum_values: Optional[Dict[str, set[str]]] = None,
) -> Dict[str, Any]:
    llm = make_llm()

    trace_event(
        thread_id,
        "llm_request",
        {
            "label": label,
            "system": system,
            "user": user,
        },
    )

    raw = response_text(
        llm.invoke(
            [
                SystemMessage(content=system),
                HumanMessage(content=user),
            ]
        )
    )

    trace_event(
        thread_id,
        "llm_response",
        {
            "label": label,
            "raw_response": raw,
        },
    )

    try:
        parsed = validate_llm_json_object(extract_json(raw), required=required, enum_values=enum_values)

        trace_event(
            thread_id,
            "llm_parsed_json",
            {
                "label": label,
                "parsed": parsed,
            },
        )

        return parsed
    except Exception as e:
        error = {
            "parse_error": str(e),
            "raw": raw[:6000],
        }

        trace_event(
            thread_id,
            "llm_parse_error",
            {
                "label": label,
                "error": error,
            },
        )

        return error
