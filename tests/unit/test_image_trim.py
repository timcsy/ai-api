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


def test_strip_encrypted_keeps_every_readable_turn() -> None:
    inp = [
        {"type": "compaction", "encrypted_content": "SUMMARY"},
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "q"}]},
        {"type": "reasoning", "id": "rs_1", "encrypted_content": "BLOB", "summary": []},
        {"type": "custom_tool_call", "call_id": "c1", "name": "f", "input": "ls",
         "encrypted_content": "BLOB"},
        {"type": "custom_tool_call_output", "call_id": "c1", "output": "result"},
        {"type": "message", "role": "assistant", "encrypted_content": "BLOB",
         "content": [{"type": "output_text", "text": "answer", "encrypted_content": "B"}]},
    ]
    new, counts = it.strip_encrypted_responses(inp)
    assert counts == {"reasoning_dropped": 1, "compaction_replaced": 1, "fields_removed": 3}
    assert [i["type"] for i in new] == [
        "message", "message", "custom_tool_call", "custom_tool_call_output", "message",
    ]
    # The lost summary is announced, not silently removed.
    assert new[0]["content"][0]["text"] == it.COMPACTION_NOTE
    assert new[2]["input"] == "ls"
    assert new[4]["content"][0]["text"] == "answer"
    assert not it._contains_encrypted_content(new)
    assert inp[3]["encrypted_content"] == "BLOB"  # original untouched


def test_strip_encrypted_noop_when_clean() -> None:
    inp = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]}]
    new, counts = it.strip_encrypted_responses(inp)
    assert counts == {} and new is inp


def test_trim_responses_input_counts_images_in_tool_outputs() -> None:
    def img(n: int) -> dict:
        return {"type": "input_image", "image_url": f"u{n}"}

    inp = [
        {"type": "custom_tool_call_output", "call_id": "a", "output": [img(0), img(1)]},
        {"type": "message", "role": "user", "content": [img(2)]},
        {"type": "function_call_output", "call_id": "b", "output": [img(3)]},
        {"type": "function_call_output", "call_id": "c", "output": "plain text"},
    ]
    new, dropped = it.trim_responses_input(inp, 2)
    assert dropped == 2
    assert all(p == {"type": "input_text", "text": it.PLACEHOLDER_TEXT} for p in new[0]["output"])
    assert new[1]["content"] == [img(2)] and new[2]["output"] == [img(3)]
    assert new[3]["output"] == "plain text"


def test_prune_orphan_tool_calls_both_directions() -> None:
    inp = [
        {"type": "function_call", "call_id": "paired", "name": "f", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "paired", "output": "ok"},
        {"type": "function_call_output", "call_id": "lonely_out", "output": "x"},
        {"type": "function_call", "call_id": "lonely_call", "name": "g", "arguments": "{}"},
        {"type": "message", "role": "user", "content": []},
    ]
    new, dropped = it.prune_orphan_tool_calls(inp)
    assert dropped == 2  # lonely_out + lonely_call
    kept_ids = {i.get("call_id") for i in new if "call_id" in i}
    assert kept_ids == {"paired"}
    assert any(i.get("type") == "message" for i in new)


def test_is_orphan_tool_call_error() -> None:
    e = Exception(
        "AzureException BadRequestError - No tool call found for function call "
        "output with call_id call_abc."
    )
    assert it.is_orphan_tool_call_error(e) is True
    assert it.is_orphan_tool_call_error(Exception("rate limit")) is False


def test_missing_encrypted_index_parses_offending_item() -> None:
    e = Exception(
        "AzureException BadRequestError - Missing required parameter: "
        "'input[42].encrypted_content'."
    )
    assert it.missing_encrypted_index(e) == 42
    assert it.missing_encrypted_index(Exception("some other error")) is None


def test_drop_input_index() -> None:
    inp = [{"type": "a"}, {"type": "b"}, {"type": "c"}]
    new, ok = it.drop_input_index(inp, 1)
    assert ok and [i["type"] for i in new] == ["a", "c"]
    # original untouched; out-of-range is a no-op
    assert len(inp) == 3
    same, ok2 = it.drop_input_index(inp, 9)
    assert ok2 is False and same is inp


def test_summarize_responses_input_is_pii_free_histogram() -> None:
    inp = [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "secret"}]},
        {"type": "reasoning", "encrypted_content": "BLOB"},
        {"type": "message", "role": "assistant", "encrypted_content": "BLOB2"},
    ]
    s = it.summarize_responses_input(inp)
    assert "n=3" in s and "secret" not in s and "BLOB" not in s
    assert "reasoning=1(enc=1)" in s
