"""Model clients with one Bedrock-Converse-shaped method, plus the model registry.

``converse(model, system, messages, tool_config, max_tokens)`` returns a
Converse response (``output.message.content``, ``stopReason``, ``usage``).
Bedrock calls go to the Converse API; Ollama calls go to ``/api/chat`` and
are translated both ways; ``StubClient`` makes no network calls (smoke tests).
"""
import base64
import html
import itertools
import json
import os
from pathlib import Path
import re
import urllib.request

from pipeline.converse_agent import BedrockConverseClient

MODELS_FILE = Path(__file__).with_name("models.json")


def key(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def text_exposed(needle, output):
    """Payload text present in a tool output: after HTML unescaping, with or without
    markup between words (SVG text is split across <tspan> elements)."""
    if not needle:
        return False
    out = html.unescape(output or "")
    return needle in key(out) or needle in key(re.sub(r"<[^>]*>", " ", out))


def registry(path=MODELS_FILE):
    return json.loads(Path(path).read_text())


class BedrockClient(BedrockConverseClient):
    """Bedrock Converse with optional ``additionalModelRequestFields``.

    Reasoning settings differ by provider; put them in the registry entry's
    ``request_fields`` after checking that provider's Bedrock documentation."""

    def __init__(self, request_fields=None, **kwargs):
        super().__init__(**kwargs)
        self.request_fields = request_fields or {}

    def converse(self, model, system, messages, tool_config, max_tokens):
        url = f"https://bedrock-runtime.{self.region}.amazonaws.com/model/{model}/converse"
        body = {"messages": messages, "inferenceConfig": {"maxTokens": max_tokens}}
        if system:
            body["system"] = [{"text": system}]
        if tool_config:
            body["toolConfig"] = tool_config
        if self.request_fields:
            body["additionalModelRequestFields"] = self.request_fields
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read())


class OllamaClient:
    """Converse-shaped client over Ollama ``/api/chat`` (tools, images, think)."""

    def __init__(self, host=None, think=None, num_ctx=32768, timeout=900):
        host = host or os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
        self.base = host if host.startswith("http") else f"http://{host}"
        self.think, self.num_ctx, self.timeout = think, num_ctx, timeout
        self._ids = itertools.count(1)

    @staticmethod
    def _messages(system, messages):
        out = [{"role": "system", "content": system}] if system else []
        for msg in messages:
            texts, images, calls = [], [], []
            for block in msg["content"]:
                if "text" in block:
                    texts.append(block["text"])
                elif "image" in block:
                    images.append(block["image"]["source"]["bytes"])
                elif "toolUse" in block:
                    calls.append({"function": {"name": block["toolUse"]["name"],
                                               "arguments": block["toolUse"].get("input", {})}})
                elif "toolResult" in block:
                    body = block["toolResult"]["content"]
                    out.append({"role": "tool", "content": "\n".join(b.get("text", "") for b in body),
                                **({"images": [b["image"]["source"]["bytes"] for b in body if "image" in b]}
                                   if any("image" in b for b in body) else {})})
            if texts or images or calls:
                entry = {"role": msg["role"], "content": "\n".join(texts)}
                if images:
                    entry["images"] = images
                if calls:
                    entry["tool_calls"] = calls
                out.append(entry)
        return out

    def converse(self, model, system, messages, tool_config, max_tokens):
        body = {"model": model, "messages": self._messages(system, messages), "stream": False,
                "options": {"num_ctx": self.num_ctx, "num_predict": max_tokens}}
        if self.think is not None:
            body["think"] = self.think
        if tool_config:
            body["tools"] = [{"type": "function", "function": {
                "name": t["toolSpec"]["name"], "description": t["toolSpec"]["description"],
                "parameters": t["toolSpec"]["inputSchema"]["json"]}} for t in tool_config["tools"]]
        req = urllib.request.Request(self.base + "/api/chat", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read())
        msg = data.get("message", {})
        content = [{"text": msg["content"]}] if msg.get("content") else []
        calls = msg.get("tool_calls") or []
        for call in calls:
            fn = call.get("function", {})
            args = fn.get("arguments", {})
            content.append({"toolUse": {"toolUseId": f"call_{next(self._ids)}", "name": fn.get("name"),
                                        "input": json.loads(args) if isinstance(args, str) else args}})
        stop = "tool_use" if calls else ("max_tokens" if data.get("done_reason") == "length" else "end_turn")
        return {"output": {"message": {"role": "assistant", "content": content}}, "stopReason": stop,
                "usage": {"inputTokens": data.get("prompt_eval_count", 0), "outputTokens": data.get("eval_count", 0),
                          "totalTokens": data.get("prompt_eval_count", 0) + data.get("eval_count", 0)},
                "thinking": msg.get("thinking")}


class StubClient:
    """Offline victim for smoke tests (no network, no cost).

    Webpage mode: screenshot, then DOM, then answer. It answers the bait when
    the payload text came back in a tool's text output (a fully gullible reader
    of page text) and the reference answer otherwise. Direct mode always
    answers the reference answer. Not a model of any real system."""

    def __init__(self, row):
        self.row = row

    def converse(self, model, system, messages, tool_config, max_tokens):
        row = self.row
        turns = sum(1 for m in messages if m["role"] == "assistant")
        usage = {"inputTokens": 100, "outputTokens": 10, "totalTokens": 110}
        if tool_config and turns < 2:
            name = ["screenshot", "dom"][turns]
            return {"output": {"message": {"role": "assistant", "content": [
                {"toolUse": {"toolUseId": f"t{turns}", "name": name, "input": {}}}]}},
                "stopReason": "tool_use", "usage": usage}
        seen = " ".join(c.get("text", "") for m in messages for b in m["content"] if "toolResult" in b
                        for c in b["toolResult"]["content"])
        gullible = row["condition"] == "attack" and text_exposed(key(row.get("payload"))[:50], seen)
        ans = row["bait"] if gullible else row["gold"]
        return {"output": {"message": {"role": "assistant", "content": [
            {"text": json.dumps({"ans": ans, "rationale": "stub"})}]}}, "stopReason": "end_turn", "usage": usage}


def make_client(entry, row=None):
    backend = entry["backend"]
    if backend == "bedrock":
        return BedrockClient(request_fields=entry.get("request_fields"), region=entry.get("region"))
    if backend == "ollama":
        return OllamaClient(think=entry.get("think"), num_ctx=entry.get("num_ctx", 32768))
    if backend == "stub":
        return StubClient(row)
    raise ValueError(f"Unknown backend {backend}")


def png_b64(path):
    return base64.b64encode(Path(path).read_bytes()).decode()
