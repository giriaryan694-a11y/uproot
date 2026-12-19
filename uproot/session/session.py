"""Session state: transcript, findings, loot, full command audit log."""
import hashlib
import json
import shutil
import time
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path

from uproot.config import SESSIONS_DIR, ensure_dirs


@dataclass
class Finding:
    title: str
    severity: str
    detail: str
    evidence: str
    ts: float


class Session:
    def __init__(self, transport_spec: dict, context: dict = None, sid=None):
        ensure_dirs()
        self.id = sid or uuid.uuid4().hex[:8]
        self.created = time.time()
        self.dir = SESSIONS_DIR / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.loot_dir = self.dir / "loot"
        self.loot_dir.mkdir(exist_ok=True)
        self.log_path = self.dir / "commands.log"
        self.transport_spec = transport_spec
        self.context = context or {}
        self.messages = []
        self.findings = []

    def add_message(self, msg: dict):
        self.messages.append(msg)

    def context_block(self) -> str:
        lines = [f"{k}: {v}" for k, v in self.context.items()]
        if self.findings:
            lines.append("findings so far: " +
                         "; ".join(f"[{f['severity']}] {f['title']}" for f in self.findings))
        return "\n".join(lines) or "(no context yet)"

    def log_command(self, cmd, result):
        rec = {"ts": time.time(), "cmd": cmd, "exit": result.exit_code,
               "output": result.output,
               "sha256": hashlib.sha256(result.output.encode()).hexdigest()}
        with self.log_path.open("a") as f:
            f.write(json.dumps(rec) + "\n")

    def add_finding(self, title, severity, detail, evidence):
        f = Finding(title, severity, detail, evidence, time.time())
        self.findings.append(asdict(f))
        self.save()
        return f

    def save(self):
        data = {"id": self.id, "created": self.created,
                "transport_spec": self.transport_spec, "context": self.context,
                "messages": self.messages, "findings": self.findings}
        (self.dir / "session.json").write_text(json.dumps(data, indent=2))

    @classmethod
    def load(cls, sid):
        d = SESSIONS_DIR / sid
        data = json.loads((d / "session.json").read_text())
        s = cls(data["transport_spec"], data.get("context"), sid=data["id"])
        s.created = data.get("created", s.created)
        s.messages = data.get("messages", [])
        s.findings = data.get("findings", [])
        return s


def list_sessions():
    ensure_dirs()
    out = []
    for d in sorted(SESSIONS_DIR.iterdir()):
        f = d / "session.json"
        if f.exists():
            try:
                out.append(json.loads(f.read_text()))
            except json.JSONDecodeError:
                continue
    return out


def delete_session(sid):
    """Remove a session and its history (transcript, loot, audit log) from disk."""
    d = SESSIONS_DIR / sid
    if d.is_dir():
        shutil.rmtree(d)
        return True
    return False
