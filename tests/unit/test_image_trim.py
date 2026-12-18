"""Unit tests for gateway-side image-count trimming (proxy/image_trim.py)."""
from __future__ import annotations

from ai_api.proxy import image_trim as it


def test_image_cap_from_error_matches_azure_phrasing() -> None:
    e = Exception(
        "litellm.BadRequestError: AzureException BadRequestError - "
        "Exceeded maximum number of images (50) allowed in the request."
    )
    assert it.image_cap_from_error(e) == 50


def test_image_cap_from_error_none_for_other_errors() -> None:
    assert it.image_cap_from_error(Exception("rate limit exceeded")) is None
    assert it.image_cap_from_error(Exception("DeploymentNotFound")) is None


def _resp_input(n_images: int) -> list:
    """A Responses-API input: one user message with n_images input_image parts."""
    content: list = [{"type": "input_text", "text": "hi"}]
    for i in range(n_images):
        content.append({"type": "input_image", "image_url": f"data:image/png;base64,img{i}"})
    return [{"type": "message", "role": "user", "content": content}]


def test_trim_responses_input_keeps_most_recent_and_placeholders_oldest() -> None:
    inp = _resp_input(53)
    new, dropped = it.trim_responses_input(inp, 50)
    assert dropped == 3
    parts = new[0]["content"]
    images = [p for p in parts if p.get("type") == "input_image"]
    placeholders = [p for p in parts if p.get("type") == "input_text" and "omitted" in p["text"]]
    assert len(images) == 50
    assert len(placeholders) == 3
    # The 3 OLDEST (img0, img1, img2) are gone; the newest remain.
    kept_urls = [p["image_url"] for p in images]
    assert "data:image/png;base64,img0" not in kept_urls
    assert "data:image/png;base64,img52" in kept_urls
    # original object is untouched
    assert len([p for p in inp[0]["content"] if p.get("type") == "input_image"]) == 53


def test_trim_responses_input_noop_when_under_cap() -> None:
    inp = _resp_input(10)
    new, dropped = it.trim_responses_input(inp, 50)
    assert dropped == 0
    assert new is inp  # unchanged object returned


def test_trim_responses_input_counts_across_multiple_messages() -> None:
    inp = [
        {"type": "message", "role": "user", "content": [
            {"type": "input_image", "image_url": "a"},
            {"type": "input_image", "image_url": "b"},
        ]},
        {"type": "message", "role": "user", "content": [
            {"type": "input_image", "image_url": "c"},
        ]},
    ]
    new, dropped = it.trim_responses_input(inp, 2)
    assert dropped == 1
    # oldest ("a") replaced; b and c kept
    first_msg = new[0]["content"]
    assert first_msg[0]["type"] == "input_text"
    assert first_msg[1] == {"type": "input_image", "image_url": "b"}
    assert new[1]["content"][0] == {"type": "input_image", "image_url": "c"}


def test_trim_responses_input_string_is_noop() -> None:
    new, dropped = it.trim_responses_input("just text", 50)
    assert dropped == 0 and new == "just text"


def test_trim_chat_messages_keeps_most_recent() -> None:
    msgs = [
        {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "u0"}},
            {"type": "image_url", "image_url": {"url": "u1"}},
            {"type": "text", "text": "q"},
            {"type": "image_url", "image_url": {"url": "u2"}},
        ]},
    ]
    new, dropped = it.trim_chat_messages(msgs, 2)
    assert dropped == 1
    parts = new[0]["content"]
    images = [p for p in parts if p.get("type") == "image_url"]
    assert len(images) == 2
    assert {"type": "image_url", "image_url": {"url": "u0"}} not in parts
    assert any(p.get("type") == "text" and "omitted" in p["text"] for p in parts)


def test_trim_chat_messages_string_content_noop() -> None:
    msgs = [{"role": "user", "content": "plain text"}]
    new, dropped = it.trim_chat_messages(msgs, 50)
    assert dropped == 0 and new is msgs
