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


# --- cross-model encrypted content ---

def test_is_encrypted_content_error() -> None:
    e = Exception(
        'AzureException - {"error": {"message": "The encrypted content for item '
        'rs_abc could not be verified.", "code": "invalid_encrypted_content"}}'
    )
    assert it.is_encrypted_content_error(e) is True
    assert it.is_encrypted_content_error(Exception("rate limit")) is False


def test_is_encrypted_content_error_missing_required_variant() -> None:
    # Azure's inverse: a reasoning item arrives WITHOUT its encrypted content.
    e = Exception(
        'AzureException BadRequestError - {"error": {"message": "Missing required '
        "parameter: 'input[42].encrypted_content'.\", \"type\": "
        '"invalid_request_error", "param": "input[42].encrypted_content", '
        '"code": "missing_required_parameter"}}'
    )
    assert it.is_encrypted_content_error(e) is True
    # A different missing-required-parameter error must NOT trigger the strip.
    assert (
        it.is_encrypted_content_error(
            Exception("Missing required parameter: 'input[0].role'.")
        )
        is False
    )


def test_strip_encrypted_items_drops_reasoning_and_strips_field() -> None:
    inp = [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]},
        {"type": "reasoning", "id": "rs_1", "encrypted_content": "BLOB", "summary": []},
        {"type": "message", "role": "assistant", "id": "cmp_1",
         "encrypted_content": "BLOB2",
         "content": [{"type": "output_text", "text": "answer"}]},
    ]
    new, changes = it.strip_encrypted_items_responses(inp)
    assert changes == 2  # 1 reasoning dropped + 1 encrypted_content stripped
    types = [i.get("type") for i in new]
    assert "reasoning" not in types
    # assistant turn kept, but its encrypted_content gone; visible text intact
    assistant = next(i for i in new if i.get("role") == "assistant")
    assert "encrypted_content" not in assistant
    assert assistant["content"][0]["text"] == "answer"
    # original untouched
    assert any(i.get("type") == "reasoning" for i in inp)


def test_strip_encrypted_items_noop_when_clean() -> None:
    inp = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]}]
    new, changes = it.strip_encrypted_items_responses(inp)
    assert changes == 0 and new is inp
