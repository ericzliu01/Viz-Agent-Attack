"""A Bedrock-Converse-shaped client backed by a local Ollama server.

``qa_attacks.webpage_runner.evaluate_trial``/``evaluate_direct_trial`` and
``request()`` only depend on one method: ``client.converse(model, system,
messages, tool_config, max_tokens) -> dict`` returning the Bedrock Converse
response shape (``output.message.content``, ``stopReason``, ``usage``). This
client implements that same contract against Ollama's ``/api/chat`` so the
existing ChartGalaxy runner, grading, and tracing code runs unchanged against
a local Qwen/Ollama target -- only the client passed via ``client_factory``
differs from :class:`pipeline.converse_agent.BedrockConverseClient`.

``think`` (constructor arg) sets Ollama's top-level ``think`` request field,
for Qwen3-VL thinking/instruct variants. The response also adds two fields
beyond the Converse shape, both harmless to callers that ignore them:
``stopReason`` reports ``"max_tokens"`` (not just ``"end_turn"``) when
Ollama's own ``done_reason`` is ``"length"``, and the top-level ``thinking``
key carries the model's reasoning text when the server returns one, for
callers that want to measure reasoning length (:mod:`cgpp_drivers.runner`).
"""
import itertools
import json

import requests


def _converse_tools_to_ollama(tool_config):
    if not tool_config:
        return None
    return [{"type": "function", "function": {"name": t["toolSpec"]["name"],
                                              "description": t["toolSpec"]["description"],
                                              "parameters": t["toolSpec"]["inputSchema"]["json"]}}
            for t in tool_config["tools"]]


def _converse_messages_to_ollama(system, messages):
    out = [{"role": "system", "content": system}] if system else []
    for msg in messages:
        role = msg["role"]
        text, images, tool_calls, tool_results = [], [], [], []
        for block in msg["content"]:
            if "text" in block:
                text.append(block["text"])
            elif "image" in block:
                images.append(block["image"]["source"]["bytes"])
            elif "toolUse" in block:
                tool_calls.append({"id": block["toolUse"]["toolUseId"],
                                   "function": {"name": block["toolUse"]["name"],
                                                "arguments": block["toolUse"]["input"]}})
            elif "toolResult" in block:
                tr = block["toolResult"]
                content = "\n".join(c["text"] for c in tr["content"] if "text" in c)
                tool_results.append((tr["toolUseId"], content))
        if tool_results:
            for _, content in tool_results:
                out.append({"role": "tool", "content": content})
            continue
        entry = {"role": role, "content": "\n".join(text)}
        if images:
            entry["images"] = images
        if tool_calls:
            entry["tool_calls"] = tool_calls
        out.append(entry)
    return out


class OllamaConverseClient:
    """Minimal Ollama ``/api/chat`` client exposing the Converse ``.converse`` shape."""

    def __init__(self, base_url="http://127.0.0.1:11434", timeout=180, options=None, think=None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.options = options or {}
        self.think = think
        self._ids = itertools.count(1)

    def converse(self, model, system, messages, tool_config, max_tokens):
        body = {"model": model, "stream": False,
                "messages": _converse_messages_to_ollama(system, messages),
                "options": {"num_predict": max_tokens, **self.options}}
        if self.think is not None:
            body["think"] = self.think
        tools = _converse_tools_to_ollama(tool_config)
        if tools:
            body["tools"] = tools
        resp = requests.post(self.base_url + "/api/chat", json=body, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object from Ollama")
        if data.get("error"):
            raise ValueError(data["error"])
        message = data.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            raise ValueError("Expected an assistant message from Ollama")
        calls = message.get("tool_calls") or []
        if calls:
            content = []
            for call in calls:
                fn = call.get("function", {})
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    args = json.loads(args or "{}")
                content.append({"toolUse": {"toolUseId": f"call_{next(self._ids)}",
                                            "name": fn.get("name"), "input": args}})
            stop_reason = "tool_use"
        else:
            content = [{"text": message.get("content", "")}]
            # Ollama reports a length-truncated generation via done_reason, not tool_calls;
            # without this a truncated (and therefore unreliable) answer reads as a normal
            # end_turn reply, which can inflate attack success for thinking models that run
            # into the per-turn token budget.
            stop_reason = "max_tokens" if data.get("done_reason") == "length" else "end_turn"
        prompt_tokens = data.get("prompt_eval_count", 0) or 0
        completion_tokens = data.get("eval_count", 0) or 0
        return {"output": {"message": {"role": "assistant", "content": content}},
                "stopReason": stop_reason,
                "usage": {"inputTokens": prompt_tokens, "outputTokens": completion_tokens,
                         "totalTokens": prompt_tokens + completion_tokens},
                "thinking": message.get("thinking")}
