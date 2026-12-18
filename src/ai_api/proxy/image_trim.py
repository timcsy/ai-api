"""Gateway-side mitigation for a provider's per-request image cap.

Some providers (Azure OpenAI) reject a request that carries more than N images
across the WHOLE conversation, e.g. ``Exceeded maximum number of images (50)
allowed in the request``. Codex-style clients resend the full conversation in
``input``/``messages`` every turn, so a long multimodal thread accumulates images
and then every turn fails (~hundreds/day here).

This module is used reactively: only when that specific 4xx comes back do we drop
the OLDEST images down to the cap (keep the most recent N), replacing each dropped
image part with a short text placeholder so the omission is visible to the model
(and in logs), never silent. Requests under the cap are never touched, so nothing
is lost in the common case.

Two wire shapes are supported:
- Responses API ``input``: a list of items whose ``content`` is a list of parts;
  image parts are ``{"type": "input_image", ...}`` → placeholder ``input_text``.
- Chat Completions ``messages``: each message ``content`` may be a list of parts;
  image parts are ``{"type": "image_url", ...}`` → placeholder ``text``.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Callable
from typing import Any

# Matches the Azure/OpenAI phrasing and captures the cap, e.g. "... images (50) ...".
_IMAGE_CAP_RE = re.compile(r"maximum number of images \((\d+)\)", re.IGNORECASE)

PLACEHOLDER_TEXT = (
    "[earlier image omitted by the gateway to fit the provider's "
    "per-request image limit]"
)


def image_cap_from_error(exc: BaseException) -> int | None:
    """Return the cap N if ``exc`` is the provider 'too many images (N)' error.

    Returns None for any other error, so callers trim ONLY on this specific 4xx.
    """
    m = _IMAGE_CAP_RE.search(str(exc))
    if not m:
        return None
    try:
        n = int(m.group(1))
    except ValueError:
        return None
    return n if n >= 0 else None


def _trim_content_lists(
    content_lists: list[list[Any]],
    is_image: Callable[[dict[str, Any]], bool],
    make_placeholder: Callable[[], dict[str, Any]],
    cap: int,
) -> int:
    """Replace the oldest (total-cap) image parts with placeholders, in place.

    ``content_lists`` are the mutable content lists in document order. Returns the
    number of images dropped (0 if already within the cap).
    """
    positions: list[tuple[list[Any], int]] = []
    for lst in content_lists:
        for i, part in enumerate(lst):
            if isinstance(part, dict) and is_image(part):
                positions.append((lst, i))
    total = len(positions)
    if total <= cap:
        return 0
    drop = total - cap
    for lst, i in positions[:drop]:  # oldest first
        lst[i] = make_placeholder()
    return drop


def trim_responses_input(input_val: Any, cap: int) -> tuple[Any, int]:
    """Keep the most recent ``cap`` images in a Responses-API ``input``.

    Returns (possibly-new input, images_dropped). The original object is never
    mutated; on a no-op the original is returned unchanged.
    """
    if cap < 0 or not isinstance(input_val, list):
        return input_val, 0
    new = copy.deepcopy(input_val)
    content_lists = [
        item["content"]
        for item in new
        if isinstance(item, dict) and isinstance(item.get("content"), list)
    ]
    dropped = _trim_content_lists(
        content_lists,
        lambda p: p.get("type") == "input_image",
        lambda: {"type": "input_text", "text": PLACEHOLDER_TEXT},
        cap,
    )
    return (new, dropped) if dropped else (input_val, 0)


def trim_chat_messages(messages: Any, cap: int) -> tuple[Any, int]:
    """Keep the most recent ``cap`` images in Chat-Completions ``messages``.

    Returns (possibly-new messages, images_dropped). The original is never mutated.
    """
    if cap < 0 or not isinstance(messages, list):
        return messages, 0
    new = copy.deepcopy(messages)
    content_lists = [
        m["content"]
        for m in new
        if isinstance(m, dict) and isinstance(m.get("content"), list)
    ]
    dropped = _trim_content_lists(
        content_lists,
        lambda p: p.get("type") == "image_url",
        lambda: {"type": "text", "text": PLACEHOLDER_TEXT},
        cap,
    )
    return (new, dropped) if dropped else (messages, 0)
