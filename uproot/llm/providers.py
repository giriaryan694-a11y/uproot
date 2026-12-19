"""Provider presets + model-list discovery (OpenAI /models, Ollama, LM Studio)."""
import os
import requests

PROVIDER_PRESETS = [
    ("nvidia",     "https://integrate.api.nvidia.com/v1", "$NVIDIA_API_KEY"),
    ("openai",     "https://api.openai.com/v1",           "$OPENAI_API_KEY"),
    ("openrouter", "https://openrouter.ai/api/v1",        "$OPENROUTER_API_KEY"),
    ("groq",       "https://api.groq.com/openai/v1",      "$GROQ_API_KEY"),
    ("ollama",     "http://127.0.0.1:11434/v1",           "ollama"),
    ("lmstudio",   "http://127.0.0.1:1234/v1",            "lm-studio"),
    ("llamacpp",   "http://127.0.0.1:8080/v1",            "none"),
    ("vllm",       "http://127.0.0.1:8000/v1",            "none"),
    ("custom",     "",                                    ""),
]


class FetchError(Exception):
    pass


def resolve_key(api_key: str) -> str:
    if api_key.startswith("$"):
        return os.environ.get(api_key[1:], "")
    return api_key


def fetch_models(base_url: str, api_key: str = "", timeout: int = 20):
    base = base_url.rstrip("/")
    if not base:
        raise FetchError("empty base URL")
    key = resolve_key(api_key)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    errors = []
    candidates = [base + "/models"]
    if not base.endswith("/v1"):
        candidates.append(base + "/v1/models")
    for url in candidates:
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
            if r.status_code == 200:
                data = r.json()
                rows = data.get("data", data if isinstance(data, list) else [])
                ids = [m.get("id") for m in rows if isinstance(m, dict) and m.get("id")]
                if ids:
                    return sorted(set(ids))
                errors.append(f"{url}: empty list")
            else:
                errors.append(f"{url}: HTTP {r.status_code}")
        except (requests.RequestException, ValueError) as e:
            errors.append(f"{url}: {type(e).__name__}")
    root = base[:-3] if base.endswith("/v1") else base
    try:
        r = requests.get(root + "/api/tags", timeout=timeout)
        if r.status_code == 200:
            ids = [m.get("name") for m in r.json().get("models", []) if m.get("name")]
            if ids:
                return sorted(set(ids))
    except (requests.RequestException, ValueError):
        pass
    try:
        r = requests.get(root + "/api/v0/models", timeout=timeout)
        if r.status_code == 200:
            body = r.json()
            rows = body.get("data", body if isinstance(body, list) else [])
            ids = [m.get("id") for m in rows if isinstance(m, dict) and m.get("id")]
            if ids:
                return sorted(set(ids))
    except (requests.RequestException, ValueError):
        pass
    raise FetchError("; ".join(errors) or "no model endpoint responded")
