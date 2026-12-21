"""Gateway-side, reactive fix-ups for provider request rejections.

Codex-style clients resend the full conversation in ``input``/``messages`` every
turn, so two provider rejections recur. Both are handled reactively — only when
the specific 4xx comes back do we transform the request and retry ONCE, so working
requests are never touched:

1. Per-request IMAGE CAP. Azure rejects >N images across the whole conversation
   (``Exceeded maximum number of images (50) allowed in the request``). We drop the
   OLDEST images down to N (keep the most recent N), replacing each with a short
   text placeholder so the omission is visible (not silent).

2. Cross-model ENCRYPTED CONTENT. Responses-API reasoning/items carry encrypted
   content tied to the deployment/org that produced it (``invalid_encrypted_content``:
   "The encrypted content for item rs_… could not be verified"). When a member
   switches model mid-conversation and the new model is pinned to a DIFFERENT Azure
   resource, that resource can't decrypt the prior model's content and the whole
   turn 400s (a new conversation works — no prior encrypted items). Azure also rejects
   the INVERSE — a reasoning item that arrives WITHOUT its encrypted content
   (``missing_required_parameter`` on ``input[N].encrypted_content``), e.g. after an
   old ``openai``-provider conversation is continued through the gateway. Same cure:
   we drop reasoning items and strip every ``encrypted_content`` field, keeping the
   visible turns.

Image wire shapes:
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

# The cross-model encrypted-content rejection (code `invalid_encrypted_content`).
_ENCRYPTED_RE = re.compile(
    r"invalid_encrypted_content|encrypted content for item", re.IGNORECASE
)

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


def is_encrypted_content_error(exc: BaseException) -> bool:
    """True for a reasoning/encrypted-content 4xx that dropping the reasoning items cures.

    Two inverse shapes, same cure (``strip_encrypted_items_responses``):

    - ``invalid_encrypted_content`` — the encrypted content is PRESENT but tied to a
      different deployment/org ("encrypted content for item rs_… could not be verified").
    - ``missing_required_parameter`` on an ``encrypted_content`` field — a reasoning item
      arrived WITHOUT its encrypted content ("Missing required parameter:
      'input[42].encrypted_content'"), which Azure also rejects.
    """
    s = str(exc)
    if _ENCRYPTED_RE.search(s):
        return True
    sl = s.lower()
    return "encrypted_content" in sl and "missing" in sl and "required" in sl


def _strip_encrypted_content(obj: Any) -> int:
    """Recursively delete every ``encrypted_content`` key in place. Returns count."""
    removed = 0
    if isinstance(obj, dict):
        if "encrypted_content" in obj:
            del obj["encrypted_content"]
            removed += 1
        for v in obj.values():
            removed += _strip_encrypted_content(v)
    elif isinstance(obj, list):
        for v in obj:
            removed += _strip_encrypted_content(v)
    return removed


def strip_encrypted_items_responses(input_val: Any) -> tuple[Any, int]:
    """Make a Responses ``input`` safe to send to a different deployment/model.

    Drops standalone ``reasoning`` items (they only carry now-undecryptable
    encrypted content) and strips every remaining ``encrypted_content`` field,
    keeping the visible turns. Returns (possibly-new input, changes). On a no-op the
    original object is returned unchanged.
    """
    if not isinstance(input_val, list):
        return input_val, 0
    new = copy.deepcopy(input_val)
    kept = [
        item
        for item in new
        if not (isinstance(item, dict) and item.get("type") == "reasoning")
    ]
    dropped_reasoning = len(new) - len(kept)
    stripped = _strip_encrypted_content(kept)
    changes = dropped_reasoning + stripped
    return (kept, changes) if changes else (input_val, 0)
