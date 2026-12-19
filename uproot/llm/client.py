"""OpenAI-compatible chat client: SSE streaming, tool_call delta accumulation,
reasoning deltas, tolerant stream termination, retry/backoff, /v1 retry on 404."""
import json
import time
import requests

from .providers import fetch_models, FetchError


class LLMError(Exception):
    def __init__(self, msg, status=None, body=""):
        super().__init__(msg)
        self.status = status
        self.body = body


class ChatResult:
    def __init__(self):
        self.content = ""
        self.reasoning = ""
        self.tool_calls = []
        self.finish_reason = None


class OpenAICompatClient:
    def __init__(self, profile):
        self.p = profile
        self._url_override = None
        self._tried_alt = False

    def _url(self):
        if self._url_override:
            return self._url_override
        return self.p.base_url.rstrip("/") + "/chat/completions"

    def _headers(self, stream):
        key = self.p.resolved_key()
        if not key:
            raise LLMError(f"API key unresolved ({self.p.api_key}). "
                           f"Export the env var or set a literal key in the picker.")
        return {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
        }

    def list_models(self):
        try:
            return fetch_models(self.p.base_url, self.p.api_key)
        except FetchError as e:
            raise LLMError(str(e))

    def chat(self, messages, tools=None, tool_choice=None, on_delta=None, abort=None):
        payload = {
            "model": self.p.model,
            "messages": messages,
            "max_tokens": self.p.max_tokens,
            "temperature": self.p.temperature,
            "top_p": self.p.top_p,
            "stream": self.p.stream,
        }
        payload.update(self.p.extra_body or {})
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"
        last_err = None
        for attempt in range(3):
            try:
                if self.p.stream:
                    return self._stream(payload, on_delta, abort)
                return self._blocking(payload)
            except LLMError as e:
                last_err = e
                if e.status == 404 and not self._tried_alt:
                    self._tried_alt = True
                    base = self.p.base_url.rstrip("/")
                    if not base.endswith("/v1"):
                        self._url_override = base + "/v1/chat/completions"
                        continue
                if e.status == 429:
                    time.sleep(15)
                elif e.status and 500 <= e.status < 600:
                    time.sleep(2 * (2 ** attempt))
                else:
                    raise
            except (requests.ConnectionError, requests.Timeout,
                    requests.exceptions.ChunkedEncodingError) as e:
                last_err = LLMError(f"transport: {e}")
                time.sleep(2 * (2 ** attempt))
        raise last_err

    def _blocking(self, payload):
        r = requests.post(self._url(), headers=self._headers(False),
                          json=payload, timeout=(15, self.p.read_timeout))
        if r.status_code != 200:
            raise LLMError(f"HTTP {r.status_code} at {self._url()}",
                           r.status_code, r.text[:600])
        msg = r.json()["choices"][0].get("message", {})
        out = ChatResult()
        out.content = msg.get("content") or ""
        out.reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
        out.tool_calls = msg.get("tool_calls") or []
        out.finish_reason = r.json()["choices"][0].get("finish_reason")
        return out

    def _stream(self, payload, on_delta, abort):
        out = ChatResult()
        slots = {}
        with requests.post(self._url(), headers=self._headers(True), json=payload,
                           stream=True, timeout=(15, self.p.read_timeout)) as r:
            if r.status_code != 200:
                body = r.text[:600]
                raise LLMError(f"HTTP {r.status_code} at {self._url()}",
                               r.status_code, body)
            for line in r.iter_lines(decode_unicode=True):
                if abort is not None and abort.is_set():
                    out.finish_reason = "abort"
                    break
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if "error" in chunk:
                    raise LLMError(str(chunk["error"]), body=str(chunk)[:600])
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                ch = choices[0]
                if ch.get("finish_reason"):
                    out.finish_reason = ch["finish_reason"]
                d = ch.get("delta") or {}
                rc = d.get("reasoning_content") or d.get("reasoning")
                if rc:
                    out.reasoning += rc
                    if on_delta:
                        on_delta("reasoning", rc)
                if d.get("content"):
                    out.content += d["content"]
                    if on_delta:
                        on_delta("content", d["content"])
                for tc in d.get("tool_calls") or []:
                    i = tc.get("index", 0)
                    slot = slots.setdefault(i, {
                        "id": "", "type": "function",
                        "function": {"name": "", "arguments": ""}})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["function"]["name"] += fn["name"]
                        if on_delta:
                            on_delta("tool", fn["name"])
                    if fn.get("arguments"):
                        slot["function"]["arguments"] += fn["arguments"]
        for i in sorted(slots):
            s = slots[i]
            if not s["id"]:
                s["id"] = f"call_{i}_{int(time.time() * 1000)}"
            if s["function"]["name"]:
                out.tool_calls.append(s)
        return out
