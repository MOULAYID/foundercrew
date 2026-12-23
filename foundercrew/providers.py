"""Model providers: demo (offline), OpenAI-compatible, and Anthropic.

Every provider implements::

    complete(system: str, user: str) -> {
        "text": str, "input_tokens": int, "output_tokens": int,
        "cost_usd": float, "provider": str, "model": str,
    }

Keys come from the environment only — never hardcode them:

- ``FOUNDERCREW_PROVIDER``: ``demo`` | ``openai`` | ``anthropic``
- ``FOUNDERCREW_API_KEY`` / ``FOUNDERCREW_BASE_URL`` / ``FOUNDERCREW_MODEL``
  for the OpenAI-compatible provider (works with OpenAI, OpenRouter,
  Together, local servers, ...).
- ``ANTHROPIC_API_KEY`` (and ``FOUNDERCREW_MODEL``) for Anthropic.

Default selection: Anthropic if ``ANTHROPIC_API_KEY`` is set, else
OpenAI-compatible if ``FOUNDERCREW_API_KEY`` is set, else demo mode.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request

from .structured import FIELDS_PREFIX

DEMO_LABEL = "[demo mode — connect a model for real work]"

# Rough public list prices, USD per 1M tokens (input, output).
# Used only for cost *estimates*; unknown models use the fallback rate.
_RATES: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-sonnet-4": (3.00, 15.00),
    "claude-opus-4": (15.00, 75.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-3-5-haiku": (0.80, 4.00),
}
_FALLBACK_RATE = (1.00, 3.00)


class ProviderError(RuntimeError):
    """A provider call failed (network, HTTP status, bad response...)."""

    def __init__(self, message: str = "", *, usage: dict[str, int] | None = None):
        super().__init__(message)
        self.usage = usage or {}


class TransientProviderError(ProviderError):
    """A provider call failed temporarily and can be retried."""


def estimate_tokens(text: str) -> int:
    """Crude token estimate: ~4 characters per token."""
    return max(1, len(text) // 4) if text else 0


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate USD cost from the small built-in rate table."""
    rate_in, rate_out = _FALLBACK_RATE
    lowered = (model or "").lower()
    for known, rates in _RATES.items():
        if lowered.startswith(known):
            rate_in, rate_out = rates
            break
    return round((input_tokens * rate_in + output_tokens * rate_out) / 1_000_000, 6)


class Provider:
    """Base class. Subclasses set ``name``/``model`` and implement complete()."""

    name = "base"
    model = ""

    @property
    def is_demo(self) -> bool:
        return self.name == "demo"

    def complete(self, system: str, user: str) -> dict:  # pragma: no cover
        raise NotImplementedError

    def _result(self, text: str, system: str, user: str,
                input_tokens: int | None = None,
                output_tokens: int | None = None) -> dict:
        tokens_estimated = input_tokens is None or output_tokens is None
        if input_tokens is None:
            input_tokens = estimate_tokens(system) + estimate_tokens(user)
        if output_tokens is None:
            output_tokens = estimate_tokens(text)
        cost = 0.0 if self.is_demo else estimate_cost(
            self.model, input_tokens, output_tokens)
        return {
            "text": text,
            "input_tokens": int(input_tokens),
            "output_tokens": int(output_tokens),
            "tokens_estimated": tokens_estimated,
            "cost_usd": float(cost),
            "provider": self.name,
            "model": self.model,
        }


# --------------------------------------------------------------------------
# Demo provider — deterministic, offline, clearly labelled.
# --------------------------------------------------------------------------

def _extract(pattern: str, text: str) -> str:
    match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE | re.DOTALL)
    return match.group(1).strip() if match else ""


def _first_sentence(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut + "…"


class DemoProvider(Provider):
    """Deterministic stand-in so the whole crew flow works with no API key.

    The output references the goal, the step instruction, and any handoff
    inputs found in the user prompt, and is structured with headings and
    bullets so deliverables look like real work product — while being
    clearly labelled as demo output.
    """

    name = "demo"
    model = "demo"

    def complete(self, system: str, user: str) -> dict:
        if system.startswith(FIELDS_PREFIX):
            fields_line = system.partition("\n")[0]
            fields = json.loads(fields_line.removeprefix(FIELDS_PREFIX))
            text = json.dumps({field: f"{DEMO_LABEL} Example {field}" for field in fields})
            return self._result(text, system, user)
        goal = _extract(r"^Goal:\s*(.+?)(?:\n\n|\nYour task|\Z)", user)
        instruction = _extract(
            r"^Your task(?:\s*\([^)]*\))?:\s*(.+?)(?:\n\nHandoffs|\n\nProduce|\Z)",
            user,
        )
        title = _extract(r"^Your task\s*\(([^)]*)\)\s*:", user)
        handoffs = re.findall(
            r"^Handoff from (@[\w-]+)(?:\s*\(([^)]*)\))?:\s*\n(.*?)(?=^Handoff from |\nProduce |\Z)",
            user, re.IGNORECASE | re.MULTILINE | re.DOTALL,
        )

        # Deterministic variation seeded by the prompt content.
        seed = int(hashlib.sha256((system + user).encode("utf-8")).hexdigest(), 16)
        angles = [
            "start with the sharpest, most specific version of the idea",
            "lead with the outcome the founder actually cares about",
            "make it concrete enough to act on today, not someday",
            "keep it tight: one clear angle, executed well",
        ]
        angle = angles[seed % len(angles)]

        heading = title or "Step output"
        lines = [
            f"## {heading}",
            "",
            DEMO_LABEL,
            "",
        ]
        if goal:
            lines += [f"**Goal:** {_first_sentence(goal)}", ""]
        if instruction:
            lines += [
                "### What I did",
                f"- Took on this assignment: {_first_sentence(instruction, 300)}",
                f"- Approach: {angle}.",
                "- Drafted the work below so the next teammate can build on it "
                "without asking me questions.",
                "",
            ]

        if handoffs:
            lines += ["### Inputs I built on"]
            for handle, handoff_title, body in handoffs:
                label = f"{handle} ({handoff_title})" if handoff_title else handle
                # Quote the first meaningful (non-label) line of the handoff.
                excerpt = ""
                for raw in body.splitlines():
                    cleaned = raw.strip().lstrip("#-* ").strip()
                    if cleaned and DEMO_LABEL not in cleaned and \
                            not cleaned.lower().startswith("goal:"):
                        excerpt = cleaned
                        break
                lines.append(
                    f"- Handoff from {label}: {_first_sentence(excerpt, 180)}"
                    if excerpt else f"- Handoff from {label} (received and used)."
                )
            lines.append("")

        lines += [
            "### Deliverable",
            f"- Core result for “{_first_sentence(goal or heading, 120)}”: "
            "a first working version, structured and ready to review.",
            "- Key points are stated plainly, in priority order, with no filler.",
            "- Anything uncertain is flagged explicitly rather than guessed.",
            "- Ready for the next teammate: context, decisions, and open "
            "questions are all in this note.",
            "",
            "### Notes for the next handoff",
            "- If a real model were connected, this section would contain the "
            "full, finished work instead of a structured placeholder.",
            f"- {DEMO_LABEL}",
        ]
        text = "\n".join(lines)
        return self._result(text, system, user)


# --------------------------------------------------------------------------
# HTTP providers (urllib only — zero dependencies).
# --------------------------------------------------------------------------

def _reported_usage(data: dict) -> dict[str, int]:
    """Extract usage reported by either HTTP provider, preserving missing counts."""
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return {}
    counts = {
        "input_tokens": usage.get("input_tokens", usage.get("prompt_tokens")),
        "output_tokens": usage.get("output_tokens", usage.get("completion_tokens")),
    }
    return {key: value for key, value in counts.items()
            if type(value) is int and value >= 0}


def _post_json(url: str, payload: dict, headers: dict[str, str],
               provider_name: str, timeout: float = 120.0) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = ""
        usage = {}
        try:
            with exc:
                body = exc.read().decode("utf-8", "replace")
            detail = body[:500]
            data = json.loads(body)
            if isinstance(data, dict):
                usage = _reported_usage(data)
        except Exception:
            pass
        error_type = (TransientProviderError if exc.code in (408, 429, 500, 502, 503, 504)
                      else ProviderError)
        raise error_type(
            f"{provider_name} API error: HTTP {exc.code} {exc.reason}"
            + (f" — {detail}" if detail else ""), usage=usage
        ) from exc
    except urllib.error.URLError as exc:
        error_type = (TransientProviderError if isinstance(exc.reason, TimeoutError)
                      else ProviderError)
        raise error_type(
            f"{provider_name} API unreachable ({url}): {exc.reason}"
        ) from exc
    except TimeoutError as exc:
        raise TransientProviderError(f"{provider_name} API timed out ({url})") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProviderError(
            f"{provider_name} API returned non-JSON response: {raw[:200]!r}"
        ) from exc
    if not isinstance(data, dict):
        raise ProviderError(f"{provider_name} API returned unexpected payload")
    return data


class OpenAICompatProvider(Provider):
    """Any OpenAI-compatible chat-completions endpoint."""

    name = "openai"

    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None, timeout: float = 120.0):
        self.api_key = api_key if api_key is not None else os.environ.get(
            "FOUNDERCREW_API_KEY", "")
        self.base_url = (base_url or os.environ.get("FOUNDERCREW_BASE_URL")
                         or "https://api.openai.com/v1").rstrip("/")
        self.model = model or os.environ.get("FOUNDERCREW_MODEL") or "gpt-4o-mini"
        self.timeout = timeout

    def complete(self, system: str, user: str) -> dict:
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = _post_json(
            f"{self.base_url}/chat/completions",
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            headers, "OpenAI-compatible", self.timeout,
        )
        usage = _reported_usage(data)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                f"OpenAI-compatible API response missing choices: "
                f"{json.dumps(data)[:300]}", usage=usage
            ) from exc
        if isinstance(content, list):  # some providers return content parts
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict))
        return self._result(str(content), system, user, **usage)


class AnthropicProvider(Provider):
    """Anthropic Messages API."""

    name = "anthropic"

    def __init__(self, api_key: str | None = None, model: str | None = None,
                 timeout: float = 120.0):
        self.api_key = api_key if api_key is not None else os.environ.get(
            "ANTHROPIC_API_KEY", "")
        self.model = model or os.environ.get("FOUNDERCREW_MODEL") \
            or "claude-sonnet-4-5"
        self.timeout = timeout

    def complete(self, system: str, user: str) -> dict:
        if not self.api_key:
            raise ProviderError(
                "ANTHROPIC_API_KEY is not set — set it, or use "
                "FOUNDERCREW_PROVIDER=demo to run offline.")
        try:
            max_tokens = int(os.environ.get("FOUNDERCREW_MAX_TOKENS", "4096"))
        except ValueError:
            max_tokens = 4096
        data = _post_json(
            "https://api.anthropic.com/v1/messages",
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            {
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            },
            "Anthropic", self.timeout,
        )
        usage = _reported_usage(data)
        blocks = data.get("content")
        if not isinstance(blocks, list):
            raise ProviderError(
                f"Anthropic API response missing content: {json.dumps(data)[:300]}",
                usage=usage)
        text = "".join(
            block.get("text", "") for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )
        return self._result(text, system, user, **usage)


def get_provider(name: str | None = None) -> Provider:
    """Pick a provider by name, env var, or available API keys.

    ``name`` (or ``FOUNDERCREW_PROVIDER``) must be one of ``demo``,
    ``openai``, ``anthropic``. With neither set: Anthropic if
    ``ANTHROPIC_API_KEY`` exists, else OpenAI-compatible if
    ``FOUNDERCREW_API_KEY`` exists, else demo.
    """
    chosen = (name or os.environ.get("FOUNDERCREW_PROVIDER") or "").strip().lower()
    if not chosen:
        if os.environ.get("ANTHROPIC_API_KEY"):
            chosen = "anthropic"
        elif os.environ.get("FOUNDERCREW_API_KEY"):
            chosen = "openai"
        else:
            chosen = "demo"
    if chosen == "demo":
        return DemoProvider()
    if chosen in ("openai", "openai-compat", "openai_compat"):
        return OpenAICompatProvider()
    if chosen == "anthropic":
        return AnthropicProvider()
    raise ProviderError(
        f"unknown provider {chosen!r} — expected 'demo', 'openai', or 'anthropic' "
        "(set FOUNDERCREW_PROVIDER).")
