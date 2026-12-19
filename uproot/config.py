"""Persistent config: model profiles + operator settings under ~/.uproot."""
import json
import os
from dataclasses import dataclass, field, asdict, fields
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("UPROOT_HOME", str(Path.home() / ".uproot")))
CONFIG_PATH = CONFIG_DIR / "config.json"
SESSIONS_DIR = CONFIG_DIR / "sessions"


def ensure_dirs():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class ModelProfile:
    base_url: str = "https://integrate.api.nvidia.com/v1"
    api_key: str = "$NVIDIA_API_KEY"
    model: str = "qwen/qwen4-35b-a3b"
    provider: str = "nvidia"
    stream: bool = True
    temperature: float = 0.5
    top_p: float = 1.0
    max_tokens: int = 4096
    tool_mode: str = "auto"
    read_timeout: int = 320
    extra_body: dict = field(default_factory=lambda: {
        "chat_template_kwargs": {"enable_thinking": True}
    })
    models_cache: list = field(default_factory=list)

    def resolved_key(self) -> str:
        if self.api_key.startswith("$"):
            return os.environ.get(self.api_key[1:], "")
        return self.api_key


@dataclass
class Config:
    models: dict = field(default_factory=dict)
    active: str = "default"
    confirm_mode: str = "never"                  # never=autonomous (default) | smart=safe | always
    max_steps: int = 40
    output_limit: int = 12000
    show_thinking: bool = True
    auto_start: bool = True
    history_char_budget: int = 90000

    def profile(self) -> ModelProfile:
        raw = self.models.get(self.active) or {}
        valid = {f.name for f in fields(ModelProfile)}
        return ModelProfile(**{k: v for k, v in raw.items() if k in valid})

    def set_profile(self, name: str, p: ModelProfile):
        self.models[name] = asdict(p)
        self.active = name


def load_config() -> Config:
    ensure_dirs()
    if not CONFIG_PATH.exists():
        return Config()
    data = json.loads(CONFIG_PATH.read_text())
    valid = {f.name for f in fields(Config)}
    return Config(**{k: v for k, v in data.items() if k in valid})


def save_config(cfg: Config):
    ensure_dirs()
    CONFIG_PATH.write_text(json.dumps(asdict(cfg), indent=2))
    try:
        CONFIG_PATH.chmod(0o600)
    except OSError:
        pass
