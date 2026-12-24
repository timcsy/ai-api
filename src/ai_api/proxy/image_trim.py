"""Gateway-side, reactive fix-ups for provider request rejections.

Codex-style clients resend the full conversation in ``input``/``messages`` every
turn, so two provider rejections recur. Both are handled reactively — only when
the specific 4xx comes back do we transform the request and retry ONCE, so working
requests are never touched:

1. Per-request IMAGE CAP. Azure rejects >N images across the whole conversation
   (``Exceeded maximum number of images (50) allowed in the request``). We drop the
   OLDEST images down to N (keep the most recent N), replacing each with a short
   text placeholder so the omission is visible (not silent).

2. Cross-model ENCRYPTED CONTENT. Responses-API items carry encrypted content tied
   to the deployment/org that produced it (``invalid_encrypted_content``). When a
   conversation moves to a DIFFERENT resource (model switch, or an old
   ``openai``-provider chat continued here), that resource can't decrypt it and the
   whole turn 400s. The field means different things per item type, so the cure does
   too — remove as LITTLE as possible, because whatever we remove the model forgets:

   - ``reasoning``: nothing but the blob → drop the item.
   - ``compaction``: a summary of earlier turns, blob REQUIRED → replace with a visible
     note (blanking it is what yields "Missing required parameter:
     'input[N].encrypted_content'").
   - messages / tool calls: the blob is an optional extra beside readable content →
     delete the field, keep the item.

Image wire shapes:
- Responses API ``input``: ``{"type": "input_image", ...}`` parts, in a message's
  ``content`` list or — where Codex puts nearly all of them (screenshots, viewed
  files) — in a tool result's ``output`` list → placeholder ``input_text``.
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

COMPACTION_NOTE = (
    "[The summary of the earlier part of this conversation was encrypted for a "
    "different model deployment and could not be carried over. If you need earlier "
    "details that are not visible below, ask the user.]"
)
# Items whose encrypted_content IS the payload (required), not an optional extra.
_COMPACTION_TYPES = frozenset({"compaction", "compaction_summary", "context_compaction"})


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
        item[key]
        for item in new
        if isinstance(item, dict)
        for key in ("content", "output")
        if isinstance(item.get(key), list)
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
    """True for an encrypted-content 4xx curable by ``strip_encrypted_responses``.

    Either the content is present but undecryptable here (``invalid_encrypted_content``)
    or an item type that requires it arrived without it (``missing_required_parameter``
    on ``input[N].encrypted_content``).
    """
    s = str(exc)
    if _ENCRYPTED_RE.search(s):
        return True
    sl = s.lower()
    return "encrypted_content" in sl and "missing" in sl and "required" in sl


def _contains_encrypted_content(obj: Any) -> bool:
    """True if ``obj`` has an ``encrypted_content`` key anywhere within it."""
    if isinstance(obj, dict):
        if "encrypted_content" in obj:
            return True
        return any(_contains_encrypted_content(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_contains_encrypted_content(v) for v in obj)
    return False


def _tool_call_id(item: Any) -> tuple[str | None, str | None]:
    """For a tool item, return (role, call_id) where role is "call" | "output" | None.

    Covers any Responses tool family by suffix: ``*_call`` (e.g. function_call,
    custom_tool_call, local_shell_call) and ``*_output`` (function_call_output,
    tool_search_output).
    """
    if not isinstance(item, dict):
        return None, None
    t = item.get("type")
    cid = item.get("call_id")
    if not isinstance(t, str) or cid is None:
        return None, None
    if t.endswith("_output"):
        return "output", cid
    if t.endswith("_call"):
        return "call", cid
    return None, None


def prune_orphan_tool_calls(input_val: Any) -> tuple[Any, int]:
    """Drop tool items whose pair is missing: a ``*_call_output`` with no matching
    ``*_call`` (Azure: "No tool call found for function call output"), and a ``*_call``
    with no matching output (its answer is gone). Keeps a tool item only when BOTH
    halves of its ``call_id`` survive. Returns (new_or_same, dropped).
    """
    if not isinstance(input_val, list):
        return input_val, 0
    calls: set[str] = set()
    outputs: set[str] = set()
    for item in input_val:
        role, cid = _tool_call_id(item)
        if role == "call" and cid is not None:
            calls.add(cid)
        elif role == "output" and cid is not None:
            outputs.add(cid)
    valid = calls & outputs
    kept = []
    for item in input_val:
        role, cid = _tool_call_id(item)
        if role is not None and cid not in valid:
            continue
        kept.append(item)
    dropped = len(input_val) - len(kept)
    return (kept, dropped) if dropped else (input_val, 0)


def _delete_encrypted_fields(obj: Any) -> int:
    """Recursively delete every ``encrypted_content`` key in place. Returns count."""
    removed = 0
    if isinstance(obj, dict):
        if "encrypted_content" in obj:
            del obj["encrypted_content"]
            removed += 1
        for v in obj.values():
            removed += _delete_encrypted_fields(v)
    elif isinstance(obj, list):
        for v in obj:
            removed += _delete_encrypted_fields(v)
    return removed


def strip_encrypted_responses(input_val: Any) -> tuple[Any, dict[str, int]]:
    """Remove undecryptable content while keeping every readable turn.

    Drops ``reasoning`` items, replaces compaction items with a visible note, and
    deletes only the ``encrypted_content`` FIELD from everything else, so messages and
    tool call/result pairs survive. Returns (new input, counts); when nothing applies
    the original object and an empty dict are returned.
    """
    if not isinstance(input_val, list):
        return input_val, {}
    new: list[Any] = []
    counts = {"reasoning_dropped": 0, "compaction_replaced": 0, "fields_removed": 0}
    for item in copy.deepcopy(input_val):
        t = item.get("type") if isinstance(item, dict) else None
        if t == "reasoning":
            counts["reasoning_dropped"] += 1
        elif t in _COMPACTION_TYPES:
            counts["compaction_replaced"] += 1
            new.append(
                {
                    "type": "message",
                    "role": "developer",
                    "content": [{"type": "input_text", "text": COMPACTION_NOTE}],
                }
            )
        else:
            counts["fields_removed"] += _delete_encrypted_fields(item)
            new.append(item)
    return (new, counts) if any(counts.values()) else (input_val, {})


# Azure names the offending item: "Missing required parameter: 'input[42].encrypted_content'".
_MISSING_ENC_INDEX_RE = re.compile(r"input\[(\d+)\][.'\"]*\s*encrypted_content", re.IGNORECASE)


def missing_encrypted_index(exc: BaseException) -> int | None:
    """Return N from an ``input[N].encrypted_content`` missing/invalid complaint, else None."""
    m = _MISSING_ENC_INDEX_RE.search(str(exc))
    return int(m.group(1)) if m else None


_ORPHAN_TOOL_RE = re.compile(
    r"no tool call found|tool call output with call_id|"
    r"no (?:function|tool) call .*(?:output|call_id)",
    re.IGNORECASE,
)


def is_orphan_tool_call_error(exc: BaseException) -> bool:
    """True if ``exc`` is Azure's orphaned tool-pair rejection ("No tool call found
    for function call output with call_id …"), curable by ``prune_orphan_tool_calls``.
    """
    return bool(_ORPHAN_TOOL_RE.search(str(exc)))


def drop_input_index(input_val: Any, idx: int) -> tuple[Any, bool]:
    """Drop ``input_val[idx]`` (a Responses input list). Returns (new_or_same, dropped?)."""
    if not isinstance(input_val, list) or not (0 <= idx < len(input_val)):
        return input_val, False
    new = copy.deepcopy(input_val)
    del new[idx]
    return new, True


def _count_images(obj: Any, path: str, into: dict[str, int]) -> None:
    """Tally image-typed nodes by structural path (keys only, never values)."""
    if isinstance(obj, dict):
        t = obj.get("type")
        if isinstance(t, str) and ("image" in t or "screenshot" in t):
            into[path] = into.get(path, 0) + 1
        for k, v in obj.items():
            _count_images(v, f"{path}.{k}", into)
    elif isinstance(obj, list):
        for v in obj:
            _count_images(v, path, into)


def summarize_responses_input(input_val: Any) -> str:
    """A compact, PII-free histogram for diagnostics: per-type count and how many of each
    carry encrypted_content, plus images per location. No message text or ids.
    """
    if not isinstance(input_val, list):
        return f"input is {type(input_val).__name__} (not a list)"
    by_type: dict[str, int] = {}
    enc_by_type: dict[str, int] = {}
    images: dict[str, int] = {}
    for item in input_val:
        t = item.get("type", "?") if isinstance(item, dict) else type(item).__name__
        by_type[t] = by_type.get(t, 0) + 1
        if isinstance(item, dict) and _contains_encrypted_content(item):
            enc_by_type[t] = enc_by_type.get(t, 0) + 1
        _count_images(item, str(t), images)
    parts = [
        f"{t}={by_type[t]}(enc={enc_by_type.get(t, 0)})" for t in sorted(by_type)
    ]
    parts += [f"images@{loc}={n}" for loc, n in sorted(images.items())]
    return f"n={len(input_val)} " + " ".join(parts)
