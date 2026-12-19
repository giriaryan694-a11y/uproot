"""Agent loop: native tool calling + JSON fallback + manual mode; abort-safe;
operator steering via inject()/stop()."""
import json
import queue
import re
import threading

from uproot.llm import OpenAICompatClient, LLMError
from uproot.llm import prompts
from uproot.agent.tools import ToolBox, tool_schemas
from uproot.ui import console as ui

JSON_BLOCK = re.compile(chr(96) * 3 + r"json\s*(\{.*?\})\s*" + chr(96) * 3, re.DOTALL)


class Agent:
    def __init__(self, cfg, session, transport):
        self.cfg, self.session, self.t = cfg, session, transport
        self.toolbox = ToolBox(cfg, session, transport)
        self.manual = False
        self.json_mode = cfg.profile().tool_mode == "json"
        self.running = False
        self._injected = queue.Queue()
        self._stop = threading.Event()
        self.reload_client()

    def reload_client(self):
        self.client = OpenAICompatClient(self.cfg.profile())

    def inject(self, text):
        self._injected.put(text)

    def drain_injected(self):
        out = []
        while True:
            try:
                out.append(self._injected.get_nowait())
            except queue.Empty:
                return out

    def stop(self):
        self._stop.set()

    @property
    def stop_requested(self):
        return self._stop.is_set()

    def _system(self):
        note = (prompts.MANUAL_NOTE if self.manual
                else prompts.JSON_NOTE if self.json_mode
                else prompts.NATIVE_NOTE)
        return (prompts.SYSTEM
                .replace("<<CONTEXT>>", self.session.context_block())
                .replace("<<MODE_NOTE>>", note))

    def build_messages(self):
        msgs = list(self.session.messages)
        budget = self.cfg.history_char_budget
        size = sum(len(json.dumps(m)) for m in msgs)
        if size > budget:
            for i, m in enumerate(msgs):
                if m["role"] == "user" and size <= budget:
                    msgs = [{"role": "user",
                             "content": "[Earlier transcript trimmed for context budget. "
                                        "Findings ledger is in the system context.]"}] + msgs[i:]
                    break
                size -= len(json.dumps(m))
        return [{"role": "system", "content": self._system()}] + msgs

    def turn(self, user_text, on_delta=None):
        self._stop.clear()
        self.session.add_message({"role": "user", "content": user_text})
        use_native = (not self.manual) and (not self.json_mode)
        tools = tool_schemas() if use_native else None

        for _ in range(self.cfg.max_steps):
            for note in self.drain_injected():
                self.session.add_message(
                    {"role": "user", "content": f"[operator interjection] {note}"})
            if self._stop.is_set():
                self.abort_cleanup()
                ui.warn("agent stopped by operator")
                return
            try:
                resp = self.client.chat(self.build_messages(), tools=tools,
                                        on_delta=on_delta, abort=self._stop)
            except LLMError as e:
                if use_native and e.status == 400 and "tool" in (e.body or "").lower():
                    ui.warn("endpoint rejected native tools - switching to JSON protocol")
                    self.json_mode = True
                    tools = None
                    continue
                raise
            if self._stop.is_set():
                self.abort_cleanup()
                ui.warn("agent stopped by operator")
                return

            if resp.tool_calls and use_native:
                self.session.add_message({"role": "assistant",
                                          "content": resp.content or "",
                                          "tool_calls": resp.tool_calls})
                done = False
                for tc in resp.tool_calls:
                    name = tc["function"]["name"]
                    try:
                        args = json.loads(tc["function"]["arguments"] or "{}")
                    except json.JSONDecodeError as e:
                        result = f"ArgumentParseError: {e}. Re-emit valid JSON arguments."
                        args = {}
                    else:
                        ui.tool_panel(name, args)
                        result = self.toolbox.dispatch(name, args)
                    self.session.add_message({"role": "tool",
                                              "tool_call_id": tc["id"],
                                              "content": result})
                    if name == "finish":
                        self.session.add_message({"role": "assistant", "content": result})
                        ui.ok("agent finished turn")
                        done = True
                        break
                if done:
                    return
                continue

            content = resp.content or ""
            self.session.add_message({"role": "assistant", "content": content})
            action = None if self.manual else self._parse_json_action(content)
            if action:
                if use_native:
                    ui.warn("model emitted JSON protocol without native calls - "
                            "switching to JSON mode")
                    self.json_mode = True
                    tools = None
                name, args = action
                ui.tool_panel(name, args)
                result = self.toolbox.dispatch(name, args)
                if name == "finish":
                    ui.ok("agent finished turn")
                    return
                self.session.add_message(
                    {"role": "user", "content": f"[tool_result {name}]\n{result}"})
                continue
            if self._injected.empty():
                return
            # operator interjected during the final answer - loop drains it next

        ui.warn(f"step budget ({self.cfg.max_steps}) reached - turn parked. "
                f"Send another message to continue.")

    @staticmethod
    def _parse_json_action(content):
        m = JSON_BLOCK.search(content)
        raw = m.group(1) if m else (
            content.strip() if content.strip().startswith("{") else None)
        if not raw:
            return None
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if isinstance(obj, dict) and "tool" in obj:
            return obj["tool"], obj.get("arguments", {})
        return None

    def abort_cleanup(self):
        msgs = self.session.messages
        for i in range(len(msgs) - 1, -1, -1):
            m = msgs[i]
            if m["role"] == "assistant" and m.get("tool_calls"):
                answered = {x.get("tool_call_id") for x in msgs[i + 1:]
                            if x["role"] == "tool"}
                for tc in m["tool_calls"]:
                    if tc["id"] not in answered:
                        msgs.append({"role": "tool", "tool_call_id": tc["id"],
                                     "content": "[execution aborted by operator]"})
                break
            if m["role"] == "user":
                break
        msgs.append({"role": "user",
                     "content": "[operator interrupted the previous turn]"})
