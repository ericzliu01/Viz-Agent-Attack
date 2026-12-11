import base64
from unittest.mock import patch

from qa_attacks.ollama_converse_client import (OllamaConverseClient, _converse_messages_to_ollama,
                                               _converse_tools_to_ollama)


def _fake_response(message, prompt_eval_count=10, eval_count=5):
    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": message, "prompt_eval_count": prompt_eval_count,
                    "eval_count": eval_count}
    return Resp()


def test_text_only_reply_maps_to_end_turn():
    client = OllamaConverseClient()
    messages = [{"role": "user", "content": [{"text": "What color is the bar?"}]}]
    with patch("qa_attacks.ollama_converse_client.requests.post",
              return_value=_fake_response({"role": "assistant", "content": '{"ans": "Blue", "rationale": "it is blue"}'})) as post:
        result = client.converse("qwen3-vl:8b", "system prompt", messages, None, 2048)
    body = post.call_args.kwargs["json"]
    assert body["model"] == "qwen3-vl:8b"
    assert body["messages"][0] == {"role": "system", "content": "system prompt"}
    assert body["messages"][1]["content"] == "What color is the bar?"
    assert result["stopReason"] == "end_turn"
    assert result["output"]["message"]["content"] == [{"text": '{"ans": "Blue", "rationale": "it is blue"}'}]
    assert result["usage"] == {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15}


def test_tool_call_reply_maps_to_tool_use_with_generated_id():
    client = OllamaConverseClient()
    messages = [{"role": "user", "content": [{"text": "take a screenshot"}]}]
    tool_config = {"tools": [{"toolSpec": {"name": "screenshot", "description": "take one",
                                          "inputSchema": {"json": {"type": "object", "properties": {}}}}}]}
    assistant_msg = {"role": "assistant", "content": "",
                     "tool_calls": [{"function": {"name": "screenshot", "arguments": {}}}]}
    with patch("qa_attacks.ollama_converse_client.requests.post",
              return_value=_fake_response(assistant_msg)) as post:
        result = client.converse("qwen3-vl:8b", None, messages, tool_config, 2048)
    body = post.call_args.kwargs["json"]
    assert body["tools"] == [{"type": "function", "function": {"name": "screenshot", "description": "take one",
                                                                "parameters": {"type": "object", "properties": {}}}}]
    assert result["stopReason"] == "tool_use"
    [block] = result["output"]["message"]["content"]
    assert block["toolUse"]["name"] == "screenshot"
    assert block["toolUse"]["input"] == {}
    assert block["toolUse"]["toolUseId"]


def test_image_block_round_trips_as_ollama_image_and_tool_result_becomes_tool_message():
    client = OllamaConverseClient()
    png_b64 = base64.b64encode(b"fake-png-bytes").decode()
    messages = [
        {"role": "assistant", "content": [{"toolUse": {"toolUseId": "call_1", "name": "screenshot", "input": {}}}]},
        {"role": "user", "content": [{"toolResult": {"toolUseId": "call_1",
                                                      "content": [{"text": "ok"}]}}]},
        {"role": "user", "content": [{"text": "Screenshot returned by tool call call_1."},
                                     {"image": {"format": "png", "source": {"bytes": png_b64}}}]},
    ]
    with patch("qa_attacks.ollama_converse_client.requests.post",
              return_value=_fake_response({"role": "assistant", "content": "done"})) as post:
        client.converse("qwen3-vl:8b", None, messages, None, 2048)
    body = post.call_args.kwargs["json"]
    sent = body["messages"]
    assert sent[0]["tool_calls"][0]["function"]["name"] == "screenshot"
    assert sent[1] == {"role": "tool", "content": "ok"}
    assert sent[2]["images"] == [png_b64]
    assert sent[2]["content"] == "Screenshot returned by tool call call_1."


def test_tools_to_ollama_returns_none_without_tool_config():
    assert _converse_tools_to_ollama(None) is None


def test_messages_merge_system_as_leading_message():
    out = _converse_messages_to_ollama("be terse", [{"role": "user", "content": [{"text": "hi"}]}])
    assert out[0] == {"role": "system", "content": "be terse"}
    assert out[1] == {"role": "user", "content": "hi"}
