"""Phase 23: adapter over LiteLLM's built-in model registry.

LiteLLM ships a registry (`litellm.model_cost`, ~2776 models) with context
windows, modality/capability flags and public list prices. This module is the
single place that reads it and maps it onto our catalog's fields, so a litellm
version bump only touches here.

Two sources:
- bundled (`litellm.model_cost`) — pinned to the installed package, read from
  memory, offline-safe. Used for create-time bring-in and search.
- live (`litellm.model_cost_map_url`, GitHub raw) — fetched only by the admin
  "check updates" action, with a timeout and fallback to bundled.

Price boundary: we only ever *suggest* prices here; the platform's versioned
`price_list` stays the billing source of truth (see services/pricing.py).
"""
from __future__ import annotations

import importlib.metadata
import logging
import re
from decimal import Decimal
from typing import Any

import httpx
import litellm

logger = logging.getLogger(__name__)

# Catalog fields we can sync from litellm (price is handled separately via PriceList).
SYNCABLE_FIELDS = ("context_window", "modality_input", "modality_output", "capabilities")


def current_version() -> str:
    """Installed litellm package version, used as price `source_note` provenance."""
    try:
        return importlib.metadata.version("litellm")
    except importlib.metadata.PackageNotFoundError:  # pragma: no cover
        return "unknown"


def _per_1k(cost_per_token: Any) -> str | None:
    """litellm prices are per-token; our catalog stores per-1k. Returns a string
    (Decimal-friendly) or None when the source is missing."""
    if cost_per_token is None:
        return None
    try:
        # normalize strips trailing zeros; :f avoids exponent notation (e.g. "0.0025").
        d = (Decimal(str(cost_per_token)) * 1000).normalize()
        return f"{d:f}"
    except (ValueError, ArithmeticError):
        return None


def _modality(entry: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Map litellm `mode` + flags to our (modality_input, modality_output)."""
    mode = entry.get("mode") or "chat"
    if mode == "image_generation":
        return ["text"], ["image"]
    if mode in ("audio_transcription", "audio_speech"):
        return (["audio"], ["text"]) if mode == "audio_transcription" else (["text"], ["audio"])
    # chat / completion / embedding / responses → text; add image input on vision.
    inp = ["text", "image"] if entry.get("supports_vision") else ["text"]
    return inp, ["text"]


def _capabilities(entry: dict[str, Any]) -> list[str]:
    """Map litellm flags to the decision-relevant capabilities (Phase 24: 2 → ~10).
    Only flags that answer 'can this model do X' — not internal protocol details.
    Vocabulary is hyphenated to match the existing catalog/facet labels.

    Phase 25: `responses` is axis ③ (gateway endpoint availability), decided by
    real test / admin override via `responses_support` — NOT derived here. litellm
    only governs axes ① (mode) and ② (capability flags); it MUST NOT touch responses
    state, otherwise a sync would silently wipe admin's setting (latent bug)."""
    caps: list[str] = []
    mode = entry.get("mode") or "chat"
    if mode in ("chat", "completion", "responses"):
        caps.append("chat")
    if entry.get("supports_function_calling"):
        caps.append("function-calling")
    if entry.get("supports_vision"):
        caps.append("vision")
    if entry.get("supports_reasoning"):
        caps.append("reasoning")
    if entry.get("supports_pdf_input"):
        caps.append("pdf")
    if entry.get("supports_prompt_caching"):
        caps.append("prompt-caching")
    if entry.get("supports_web_search"):
        caps.append("web-search")
    if entry.get("supports_audio_input") or entry.get("supports_audio_output"):
        caps.append("audio")
    if entry.get("supports_video_input"):
        caps.append("video")
    if entry.get("supports_native_structured_output"):
        caps.append("structured-output")
    if entry.get("supports_computer_use"):
        caps.append("computer-use")
    # Phase 29 ③: catalog honesty — do NOT bottom out to ["chat"]. chat-able modes
    # already appended "chat" above; non-chat models (ocr/embedding/image/audio/
    # rerank) with no chat-style flags get [] instead of a fake ["chat"], so the
    # admin "能力" column stops lying about their type (kind shows the real type).
    return caps


def metadata_from_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Map a litellm registry entry to our syncable catalog fields."""
    ctx = entry.get("max_input_tokens") or entry.get("max_tokens") or 0
    modality_input, modality_output = _modality(entry)
    return {
        "context_window": int(ctx),
        "modality_input": modality_input,
        "modality_output": modality_output,
        "capabilities": _capabilities(entry),
    }


# Phase 31: non-token unit cost keys litellm uses, mapped to our billing unit.
# Checked only when there's no token input cost (token billing takes precedence —
# e.g. Azure gpt-image is token-billed despite being an image model).
_UNIT_COST_KEYS: tuple[tuple[str, str], ...] = (
    ("page", "ocr_cost_per_page"),
    ("query", "input_cost_per_query"),
    ("character", "input_cost_per_character"),
    ("image", "output_cost_per_image"),
    ("second", "input_cost_per_second"),
)


def _money(raw: Any) -> str | None:
    """A litellm per-unit cost (already in USD, NOT per-token) → clean string."""
    if raw is None:
        return None
    try:
        return f"{Decimal(str(raw)).normalize():f}"
    except (ValueError, ArithmeticError):
        return None


def price_from_entry(entry: dict[str, Any]) -> dict[str, str | None] | None:
    """Suggested price from a litellm entry: token per-1k, or a non-token unit
    price (page/query/character/image/second). None if neither is present."""
    inp = _per_1k(entry.get("input_cost_per_token"))
    if inp is not None:
        return {
            "input_per_1k": inp,
            "output_per_1k": _per_1k(entry.get("output_cost_per_token")) or "0",
            "cached_input_per_1k": _per_1k(entry.get("cache_read_input_token_cost")),
        }
    # No token input cost → look for a non-token unit price (OCR/rerank/TTS/…).
    for unit, key in _UNIT_COST_KEYS:
        per_unit = _money(entry.get(key))
        if per_unit is not None:
            return {
                "input_per_1k": "0",
                "output_per_1k": "0",
                "cached_input_per_1k": None,
                "price_unit": unit,
                "price_per_unit": per_unit,
            }
    return None


_LONG_INPUT = re.compile(r"input_cost_per_token_above_(\d+)k_tokens")


def surcharge_from_entry(entry: dict[str, Any]) -> dict[str, Any] | None:
    """When a call costs more than the listed prices, as factors of them (see PriceList)."""

    def times(high: str, usual: str) -> str | None:
        if not entry.get(high) or not entry.get(usual):
            return None
        return f"{(Decimal(str(entry[high])) / Decimal(str(entry[usual]))).normalize():f}"

    found: dict[str, Any] = {}
    if write := times("cache_creation_input_token_cost", "input_cost_per_token"):
        found["cache_write"] = write
    over = sorted(int(m[1]) for m in map(_LONG_INPUT.fullmatch, entry) if m)
    if over:
        above = f"_above_{over[0]}k_tokens"
        more = times(f"input_cost_per_token{above}", "input_cost_per_token") or "1"
        found["long"] = {
            "over": over[0] * 1000,
            "input": more,
            "cached": times(f"cache_read_input_token_cost{above}", "cache_read_input_token_cost") or more,
            "output": times(f"output_cost_per_token{above}", "output_cost_per_token") or "1",
        }
    return found or None


def surcharge_for(key: str) -> dict[str, Any] | None:
    return surcharge_from_entry(litellm.model_cost.get(key) or {})


def lookup(key: str, registry: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Syncable metadata for a registry key, or None if litellm has no such model."""
    reg = registry if registry is not None else litellm.model_cost
    entry = reg.get(key)
    if entry is None:
        return None
    return metadata_from_entry(entry)


def suggest_price(key: str, registry: dict[str, Any] | None = None) -> dict[str, str | None] | None:
    reg = registry if registry is not None else litellm.model_cost
    entry = reg.get(key)
    return price_from_entry(entry) if entry is not None else None


def _relevance(key: str, q: str) -> tuple[int, int]:
    """Lower sorts first: exact < final-segment-exact < prefix < contains, then
    by key length (shorter = closer)."""
    kl = key.lower()
    last = kl.split("/", 1)[-1]
    if kl == q or last == q:
        rank = 0
    elif kl.startswith(q) or last.startswith(q):
        rank = 1
    else:
        rank = 2
    return (rank, len(key))


def search(q: str, limit: int = 20) -> list[dict[str, Any]]:
    """Search registry keys by substring, ranked by relevance (for the picker)."""
    q = (q or "").strip().lower()
    matches: list[str] = []
    for key, entry in litellm.model_cost.items():
        if key == "sample_spec" or not isinstance(entry, dict):
            continue
        if q and q not in key.lower():
            continue
        matches.append(key)
    matches.sort(key=lambda k: _relevance(k, q))
    out: list[dict[str, Any]] = []
    for key in matches[:limit]:
        entry = litellm.model_cost[key]
        meta = metadata_from_entry(entry)
        out.append(
            {
                "key": key,
                "provider": entry.get("litellm_provider"),
                "mode": entry.get("mode"),
                "context_window": meta["context_window"],
                "supports_vision": bool(entry.get("supports_vision")),
                "suggested_price": price_from_entry(entry),
            }
        )
    return out


def bundled() -> dict[str, Any]:
    """The pinned, in-memory registry shipped with the installed litellm package."""
    return litellm.model_cost


async def fetch_latest(timeout: float = 5.0) -> dict[str, Any] | None:
    """Live-fetch the latest registry from GitHub (egress: raw.githubusercontent.com
    :443). Returns the map, or None on timeout/error so callers fall back to bundled."""
    url = getattr(litellm, "model_cost_map_url", None)
    if not url:  # pragma: no cover
        return None
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data
    except Exception as exc:
        logger.warning("litellm registry live fetch failed; falling back to bundled: %s", exc)
        return None
