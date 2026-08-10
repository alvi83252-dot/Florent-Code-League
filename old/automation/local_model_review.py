#!/usr/bin/env python3
"""Ask the currently loaded local llama.cpp model for replay-based hypotheses.

This is deliberately an advisory step in the bot-improvement loop.  It reads
only compact, local evidence and never edits bot code, queues matches, uploads
submissions, or sends data outside ``127.0.0.1``.  Deterministic local runs and
the 25-game Fcode gate remain the authority for accepting a change.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = os.environ.get("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8080/v1")
MAX_EVIDENCE_CHARS = 24_000


def request_json(url: str, payload: dict[str, object] | None, timeout: int) -> dict[str, object]:
    request = Request(url, method="POST" if payload is not None else "GET")
    request.add_header("Accept", "application/json")
    if payload is not None:
        request.add_header("Content-Type", "application/json")
        request.data = json.dumps(payload).encode("utf-8")
    with urlopen(request, timeout=timeout) as response:
        decoded = json.loads(response.read().decode("utf-8"))
    if not isinstance(decoded, dict):
        raise RuntimeError(f"unexpected JSON response from {url}")
    return decoded


def available_models(base_url: str, timeout: int) -> list[str]:
    response = request_json(f"{base_url.rstrip('/')}/models", None, timeout)
    records = response.get("data") or response.get("models") or []
    if not isinstance(records, list):
        return []
    result: list[str] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        candidate = record.get("id") or record.get("model") or record.get("name")
        if isinstance(candidate, str) and candidate:
            result.append(candidate)
    return result


def load_evidence(paths: list[Path]) -> str:
    chunks: list[str] = []
    remaining = MAX_EVIDENCE_CHARS
    for path in paths:
        if not path.is_file():
            chunks.append(f"\n--- {path} (missing) ---\n")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        excerpt = text[:remaining]
        chunks.append(f"\n--- {path} ---\n{excerpt}\n")
        remaining -= len(excerpt)
        if remaining <= 0:
            chunks.append("\n[evidence truncated]\n")
            break
    return "".join(chunks)


def prompt_for(evidence: str) -> str:
    return f"""You are an offline strategy reviewer for a two-player Fcode Relay Siege bot.

Hard constraints:
- Only local vision is available; terrain queries outside vision fail.
- Builders move cardinally and build only adjacent.  They cannot enter their core.
- The 16-slot shared store is delayed one turn, and concurrent increments are lossy.
- Do not propose map-specific hard-coding, website scraping, source copying, or persistent self-modifying code.
- The old baseline is a black-box benchmark.  Advice must be derived from replay metrics, not its source.

Read the evidence below.  Give exactly three ranked, falsifiable hypotheses in
at most 450 words total.
For each provide: (1) causal claim, (2) smallest safe code experiment, (3) local metrics/maps/seats that could reject it, and (4) the expected trade-off.
Prefer simple algorithms that work on unseen rectangular maps.  Do not write a full bot or claim an untested improvement is proven.

Evidence:
{evidence}
"""


def extract_text(response: dict[str, object]) -> str:
    choices = response.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        first = choices[0]
        message = first.get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str) and message["content"].strip():
            return message["content"]
        if isinstance(first.get("text"), str):
            return first["text"]
    for key in ("content", "response", "text"):
        if isinstance(response.get(key), str):
            return str(response[key])
    raise RuntimeError("model response contained no final text (increase --max-tokens or use a faster model)")


def without_thinking(text: str) -> str:
    """Remove llama.cpp/Qwen's optional visible ``<think>`` envelope."""

    if "</think>" in text:
        text = text.split("</think>", 1)[1]
    return text.strip()


def review(base_url: str, model: str, prompt: str, timeout: int, max_tokens: int) -> str:
    completion_payload: dict[str, object] = {
        "model": model,
        "prompt": prompt,
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    try:
        answer = extract_text(request_json(f"{base_url.rstrip('/')}/completions", completion_payload, timeout))
        return without_thinking(answer)
    except HTTPError as error:
        if error.code not in (404, 405):
            raise
    except RuntimeError:
        # Fall through for a server that exposes only chat completion.
        pass
    chat_payload: dict[str, object] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    return without_thinking(extract_text(request_json(f"{base_url.rstrip('/')}/chat/completions", chat_payload, timeout)))


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--max-tokens", type=int, default=700)
    parser.add_argument("--model", help="override the currently loaded model id")
    parser.add_argument("--health-only", action="store_true")
    parser.add_argument(
        "--evidence",
        type=Path,
        action="append",
        default=[],
        help="JSON/text evidence path; repeatable",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "analysis_data" / "local_model" / "latest_review.json",
    )
    args = parser.parse_args()
    if not 1 <= args.timeout <= 55:
        parser.error("--timeout must be from 1 through 55 seconds")
    if not 128 <= args.max_tokens <= 1_500:
        parser.error("--max-tokens must be from 128 through 1500")

    try:
        models = available_models(args.base_url, args.timeout)
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
        print(f"local model endpoint unavailable: {error}", file=sys.stderr)
        return 2
    selected = args.model or (models[0] if models else None)
    if not selected:
        print("local model endpoint reported no available model", file=sys.stderr)
        return 2
    status = {"base_url": args.base_url, "available_models": models, "selected_model": selected}
    if args.health_only:
        print(json.dumps(status, indent=2))
        return 0

    evidence = args.evidence or [
        root / "analysis_data" / "ranker_profile_latest.json",
        root / "analysis_data" / "version_gate_railguard_v2" / "summary.json",
        root / "analysis_data" / "top_ten_v26_check" / "summary.json",
    ]
    try:
        response = review(args.base_url, selected, prompt_for(load_evidence(evidence)), args.timeout, args.max_tokens)
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError, RuntimeError) as error:
        print(f"local model review failed: {error}", file=sys.stderr)
        return 2

    result = {
        **status,
        "generated_at": datetime.now(UTC).isoformat(),
        "evidence": [str(path) for path in evidence],
        "review": response,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
