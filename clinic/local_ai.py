"""Only the Mac's loopback Ollama service may receive clinical text."""
import ipaddress
import json
import os
import socket
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import config  # loads project .env


class ModelUnavailable(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(path, payload):
    url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    parts = urlsplit(url)
    try:
        local = parts.hostname == "localhost" or ipaddress.ip_address(parts.hostname or "").is_loopback
    except ValueError:
        local = False
    if not local or parts.scheme not in {"http", "https"} or parts.path or parts.username or parts.password or parts.query or parts.fragment:
        raise ModelUnavailable("Укажите локальный адрес Ollama на этом компьютере.")
    # Use the numeric loopback for localhost, bypassing DNS and system proxies.
    if parts.hostname == "localhost":
        url = f"{parts.scheme}://127.0.0.1" + (f":{parts.port}" if parts.port else "")
    req = Request(url + path, data=json.dumps(payload, ensure_ascii=False).encode(),
                  headers={"Content-Type": "application/json"}, method="POST")
    try:
        with build_opener(ProxyHandler({}), _NoRedirect()).open(req, timeout=80) as result:
            return json.load(result)
    except (URLError, OSError, socket.timeout, ValueError) as exc:
        raise ModelUnavailable("Локальная модель Ollama недоступна. Проверьте сервис и установленный тег модели.") from exc


def _model(name):
    if not name or "cloud" in name.lower() or "/" in name and "." in name.split("/")[0]:
        raise ModelUnavailable("Выберите установленную локальную модель.")
    # Locally registered aliases can also point to a remote model.
    details = _post("/api/show", {"model": name})
    if details.get("remote_model") or details.get("remote_host") or details.get("capabilities") == ["cloud"]:
        raise ModelUnavailable("Оберните запрос только локальной моделью на этом Mac.")
    return name


def chat(system, user, schema=None):
    payload = {"model": _model(os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct-q4_K_M")),
               "stream": False, "options": {"temperature": 0, "num_ctx": 4096},
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if schema is not None:
        payload["format"] = schema
    try:
        return _post("/api/chat", payload)["message"]["content"]
    except (KeyError, TypeError) as exc:
        raise ModelUnavailable("Локальная модель вернула неполный ответ.") from exc


def embed(texts):
    payload = {"model": _model(os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")), "input": texts}
    try:
        vectors = _post("/api/embed", payload)["embeddings"]
        if len(vectors) != len(texts) or any(not vec for vec in vectors):
            raise ValueError
        return vectors
    except (KeyError, TypeError, ValueError) as exc:
        raise ModelUnavailable("Модель эмбеддингов вернула неполный ответ.") from exc
