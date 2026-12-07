# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


KEY_ENV = "BLENDER_SCENE_ASSISTANT_REQUEST_KEY"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAGPIE_CATALOG = "MAGPIE_CATALOG"
_MAGPIE_DEFAULT = "http://127.0.0.1:3425/v1"
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_URLS = {
    "CHAT": "https://api.openai.com/v1",
    "RESPONSES": "https://api.openai.com/v1",
    "ANTHROPIC": "https://api.anthropic.com/v1",
    "GEMINI": "https://generativelanguage.googleapis.com/v1beta",
    "SYSTEM_ONE": "https://api.typesafe.ai/v1",
}
_SUFFIXES = {
    "CHAT": "/chat/completions",
    "RESPONSES": "/responses",
    "ANTHROPIC": "/messages",
    "SYSTEM_ONE": "/systemone",
}
_GEMINI_ENDPOINT = re.compile(r"/models/[^/]+:(?:streamGenerateContent|generateContent)$", re.I)
_VERSION = re.compile(r"/v\d+(?:(?:alpha|beta)\d*)?$", re.I)
_DECISION_ID = "scene_check"
_CRITERIA = {
    "yes": "The provided state satisfies the condition.",
    "no": "The provided state contradicts the condition.",
    "unknown": "The provided state has insufficient information.",
}


class APIError(ValueError):
    def __init__(self, message, *, status=None, detail=""):
        super().__init__(message)
        self.status = status
        self.detail = detail

    def as_payload(self, key):
        detail = self.detail.replace(key, "[redacted]") if key else self.detail
        detail = re.sub(r"(?i)(?:\bsk-|\bBearer\s+)[\w.~+/-]{8,}", "[redacted]", detail)
        detail = " ".join("".join(char if char.isprintable() else " " for char in detail).split())
        return {"message": str(self), "status": self.status, "detail": detail[:360]}


@dataclass(frozen=True)
class APIRequest:
    url: str
    protocol: str
    body: dict
    bearer: bool


def endpoint_url(base_url, protocol, model):
    url = base_url.strip().rstrip("/")
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or "?" in url
            or "#" in url
            or parsed.port == 0
            or any(char.isspace() or not char.isprintable() for char in url)
        ):
            raise ValueError
    except ValueError as error:
        raise APIError("Enter a valid HTTP or HTTPS API Base URL") from error

    prefix = parsed.path
    contained_endpoint = None
    gemini_endpoint = _GEMINI_ENDPOINT.search(prefix)
    if gemini_endpoint:
        contained_endpoint = "GEMINI"
        prefix = prefix[:gemini_endpoint.start()]
    else:
        for wire_api, suffix in _SUFFIXES.items():
            if prefix.lower().endswith(suffix):
                contained_endpoint = wire_api
                prefix = prefix[:-len(suffix)]
                break

    if parsed.hostname == "openrouter.ai" and protocol in {"CHAT", "RESPONSES", "SYSTEM_ONE"} and prefix in {"", "/api", "/v1"}:
        prefix = "/api/v1"
    if contained_endpoint is None:
        if protocol == "GEMINI" and not _VERSION.search(prefix):
            prefix += "/v1beta"
        elif protocol == "ANTHROPIC" and not _VERSION.search(prefix):
            prefix += "/v1"
        elif not prefix and protocol != "CHAT":
            prefix = "/v1"
    elif contained_endpoint != protocol and not prefix:
        prefix = "/v1beta" if protocol == "GEMINI" else "/v1"

    if protocol == "GEMINI":
        model_id = model.removeprefix("models/")
        if not model_id:
            raise APIError("Enter a model name under Connection")
        endpoint = f"/models/{quote(model_id, safe='')}:generateContent"
    else:
        endpoint = _SUFFIXES[protocol]
    return urlunsplit((parsed.scheme, parsed.netloc, prefix + endpoint, "", ""))


def _request(protocol, base_url, model, body, bearer):
    if not model:
        raise APIError("Enter a model name under Connection")
    return APIRequest(endpoint_url(base_url, protocol, model), protocol, body, bearer)


def _responses_input(messages):
    items = []
    for message in messages:
        role = message["role"]
        content = {"type": "input_text", "text": message["content"]}
        if role == "assistant":
            content.update(type="output_text", annotations=[])
        items.append({"type": "message", "role": role, "content": [content]})
    return items


def text_request(protocol, base_url, model, messages, *, bearer=False, test=False):
    system = "\n".join(message["content"] for message in messages if message["role"] == "system")
    conversation = [message for message in messages if message["role"] != "system"]
    if protocol == "CHAT":
        body = {"model": model, "messages": messages, "stream": False}
    elif protocol == "RESPONSES":
        body = {
            "model": model, "instructions": system, "input": _responses_input(conversation),
            "store": False, "stream": True,
        }
    elif protocol == "ANTHROPIC":
        body = {"model": model, "system": system, "messages": conversation, "max_tokens": 256 if test else 4096}
    else:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {"role": "model" if msg["role"] == "assistant" else "user", "parts": [{"text": msg["content"]}]}
                for msg in conversation
            ],
        }
    return _request(protocol, base_url, model, body, bearer)


def decision_request(base_url, model, question, state):
    body = {
        "model": model,
        "state": state,
        "questions": {_DECISION_ID: {"type": "choice", "instructions": question, "criteria": _CRITERIA}},
    }
    return _request("SYSTEM_ONE", base_url, model, body, True)


def model_test_request(protocol, base_url, model, *, bearer=False):
    if protocol == "SYSTEM_ONE":
        return decision_request(base_url, model, "Is the lamp on?", {"lamp_on": True})
    messages = [
        {"role": "system", "content": "This is a short model availability check."},
        {"role": "user", "content": "Reply with OK only."},
    ]
    return text_request(protocol, base_url, model, messages, bearer=bearer, test=True)


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener(url):
    if urlsplit(url).hostname in _LOCAL_HOSTS:
        return build_opener(ProxyHandler({}), _NoRedirects())
    return build_opener(_NoRedirects())


def magpie_catalog_request():
    return APIRequest("", MAGPIE_CATALOG, {}, False)


def _magpie_base(address):
    if not isinstance(address, str) or not address or any(char.isspace() for char in address):
        return None
    if "://" not in address:
        address = "http://" + ("127.0.0.1" + address if address.startswith(":") else address)
    try:
        parsed = urlsplit(address)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme not in {"http", "https"} or parsed.username is not None
        or parsed.path.rstrip("/") not in {"", "/v1"} or parsed.query or parsed.fragment
        or port == 0
    ):
        return None
    if host == "0.0.0.0":
        host = "127.0.0.1"
    elif host == "::":
        host = "::1"
    if host not in _LOCAL_HOSTS:
        return None
    authority = f"[{host}]" if host == "::1" else host
    if port is not None:
        authority += f":{port}"
    return urlunsplit((parsed.scheme, authority, "/v1", "", ""))


def _magpie_status_url():
    command = shutil.which("magpie")
    if os.name == "nt":
        command = shutil.which("magpie.com") or command
        local_apps = os.environ.get("LOCALAPPDATA")
        if not command and local_apps:
            candidate = Path(local_apps) / "Programs" / "magpie" / "magpie.com"
            if candidate.is_file():
                command = str(candidate)
    if not command:
        return None
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        result = subprocess.run(
            [command, "status", "--json"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=5, check=True, creationflags=flags,
        )
        status = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if isinstance(status, dict) and status.get("running") is True:
        return _magpie_base(status.get("url")) or _magpie_base(status.get("addr"))
    return None


def _discover_magpie():
    url = _magpie_base(os.environ.get("MAGPIE_ADDR")) or _magpie_status_url()
    if url:
        return url
    roots = [Path.home() / ".config"]
    if os.environ.get("XDG_CONFIG_HOME"):
        roots.insert(0, Path(os.environ["XDG_CONFIG_HOME"]))
    for directory in roots:
        try:
            with (directory / "magpie" / "gateway.json").open("rb") as file:
                record = json.loads(file.read(16384))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            url = _magpie_base(record.get("url")) or _magpie_base(record.get("addr"))
            if url:
                return url
    return _MAGPIE_DEFAULT


def _magpie_model(entry):
    if not isinstance(entry, dict):
        return None
    identifier = entry.get("id")
    if not isinstance(identifier, str) or not identifier.strip() or not identifier.isprintable():
        return None

    endpoints = entry.get("native_endpoints")
    endpoints = endpoints if isinstance(endpoints, list) else []
    if "/v1/systemone" in endpoints or entry.get("type") in ("decision", "decision_model"):
        protocol = "SYSTEM_ONE"
    else:
        modalities = entry.get("modalities")
        if isinstance(modalities, dict):
            for direction in ("input", "output"):
                declared = modalities.get(direction)
                if isinstance(declared, list) and declared and "text" not in declared:
                    return None
        protocol = "RESPONSES" if "/v1/responses" in endpoints else "CHAT"

    label = entry.get("magpie_label") or entry.get("display_name")
    if not isinstance(label, str) or not label.strip() or not label.isprintable():
        label = identifier
    return {"id": identifier, "label": label, "protocol": protocol}


def _load_magpie_catalog():
    url = _discover_magpie()
    try:
        request = Request(f"{url}/models", headers={"Accept": "application/json"})
        with _opener(url).open(request, timeout=6) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        with error:
            failure = _http_failure(error)
            raise APIError("Magpie refused the model list request.", status=error.code, detail=failure.detail) from error
    except (URLError, OSError, HTTPException) as error:
        raise APIError("Could not reach local Magpie. Open Magpie and refresh its models.") from error
    if len(raw) > MAX_RESPONSE_BYTES:
        raise APIError("The model response exceeded the size limit.")
    data = _json(raw).get("data")
    if not isinstance(data, list):
        raise APIError("Magpie did not return a model list.")
    models = {}
    for entry in data:
        model = _magpie_model(entry)
        if model:
            models.setdefault(model["id"], model)
    return {"url": url, "models": sorted(models.values(), key=lambda model: model["id"].casefold())}


def _server_detail(payload):
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error") or payload
    if isinstance(error, str):
        return error
    if isinstance(error, dict):
        detail = error.get("message") or error.get("detail")
        if isinstance(detail, str):
            return detail
    return ""


def _http_failure(error):
    status = error.code
    messages = {
        400: "The API rejected the request. Check the selected protocol and model ID.",
        401: "Authentication failed. Check the API key and authentication method.",
        403: "Access denied. Check this key's access to the model.",
        404: "Endpoint or model not found. Check the protocol, Base URL and model ID.",
        429: "The API rate limit or quota was reached.",
    }
    if 300 <= status < 400:
        return APIError("The API redirected the request. Enter the final API Base URL.", status=status)
    try:
        raw = error.read(16 * 1024)
        detail = _server_detail(json.loads(raw))
    except (ValueError, OSError, HTTPException, RecursionError):
        detail = ""
    message = messages.get(status, "The model API returned an error. Check the provider settings.")
    if status in {401, 403} and (
        "unauthorized client detected" in detail.lower() or "unauthorized_client_error" in detail.lower()
    ):
        message = "The provider rejected this client's authorization. Check supported clients with the provider."
    return APIError(message, status=status, detail=detail)


def _json(raw):
    try:
        result = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise APIError("The API returned an unreadable response. Check the Base URL and protocol.") from error
    if not isinstance(result, dict):
        raise APIError("The API returned an unexpected response. Check the selected protocol.")
    if result.get("error") or result.get("type") == "error":
        raise APIError("The model API reported an error.", detail=_server_detail(result))
    return result


def _output_text(content):
    if not isinstance(content, str) or not content.strip():
        raise APIError("The model returned an empty reply.")
    return {"text": content}


def _text_blocks(blocks, block_type):
    return "".join(
        block["text"] for block in blocks
        if block.get("type") == block_type and isinstance(block.get("text"), str)
    )


def _responses_text(payload):
    if payload.get("status") == "incomplete":
        raise APIError("The model reply did not finish. Try a shorter request.")
    if payload.get("error") or payload.get("status") in {"failed", "cancelled"}:
        raise APIError("The model API reported an error.", detail=_server_detail(payload))
    if payload.get("status") in {"queued", "in_progress"}:
        raise APIError("The model reply did not finish. Try a shorter request.")
    if isinstance(payload.get("output_text"), str) and payload["output_text"].strip():
        return payload["output_text"]
    return "".join(
        _text_blocks(item.get("content", []), "output_text")
        for item in payload.get("output", []) if item.get("type") == "message"
    )


def _result(protocol, payload):
    if protocol == "SYSTEM_ONE":
        answer = payload["answers"][_DECISION_ID]
        if answer["choice"] not in _CRITERIA:
            raise APIError("The server returned an unexpected System One decision.")
        confidence = answer.get("confidence")
        if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
            confidence = None
        return {"choice": answer["choice"], "confidence": confidence}
    if protocol == "CHAT":
        choice = payload["choices"][0]
        if choice.get("finish_reason") == "length":
            raise APIError("The model reply did not finish. Try a shorter request.")
        text = choice["message"]["content"]
        if isinstance(text, list):
            text = _text_blocks(text, "text")
    elif protocol == "RESPONSES":
        if not payload.keys() & {"output", "output_text", "status"}:
            raise APIError("The API returned an unexpected response. Check the selected protocol.")
        text = _responses_text(payload)
    elif protocol == "ANTHROPIC":
        if payload.get("stop_reason") == "max_tokens":
            raise APIError("The model reply did not finish. Try a shorter request.")
        text = _text_blocks(payload["content"], "text")
    else:
        feedback = payload.get("promptFeedback", {}).get("blockReason")
        if feedback and feedback != "BLOCK_REASON_UNSPECIFIED":
            raise APIError("The provider blocked the prompt.", detail=feedback)
        candidate = payload["candidates"][0]
        if candidate.get("finishReason") == "MAX_TOKENS":
            raise APIError("The model reply did not finish. Try a shorter request.")
        text = "".join(
            part["text"] for part in candidate.get("content", {}).get("parts", [])
            if not part.get("thought") and isinstance(part.get("text"), str)
        )
    return _output_text(text)


def _events(response):
    remaining = MAX_RESPONSE_BYTES
    name = ""
    data = []
    while True:
        raw = response.readline(remaining + 1)
        remaining -= len(raw)
        if remaining < 0:
            raise APIError("The model response exceeded the size limit.")
        line = raw.rstrip(b"\r\n")
        if not line:
            if data:
                yield name, b"\n".join(data)
            if not raw:
                return
            name, data = "", []
        elif line.startswith(b"event:"):
            name = line[6:].strip().decode("ascii", errors="replace")
        elif line.startswith(b"data:"):
            data.append(line[5:].lstrip(b" "))


def _read_responses_stream(response):
    deltas = []
    parts = []
    for name, raw in _events(response):
        if raw == b"[DONE]":
            return _output_text("".join(parts or deltas))
        event = _json(raw)
        kind = event.get("type", name)
        if kind == "response.output_text.delta" and isinstance(event.get("delta"), str):
            deltas.append(event["delta"])
        elif kind == "response.output_text.done" and isinstance(event.get("text"), str):
            parts.append(event["text"])
        elif kind in {"response.failed", "response.incomplete", "response.cancelled"}:
            payload = {**(event.get("response") or {}), "status": kind.removeprefix("response.")}
            _responses_text(payload)
        elif kind == "response.completed":
            text = _responses_text(event.get("response") or event)
            return _output_text(text or "".join(parts or deltas))
        elif kind == "error":
            raise APIError("The model API reported an error.", detail=_server_detail(event))
    raise APIError("The reply stream ended before the model finished. Try again.")


def perform_request(call, key):
    protocol = call["protocol"]
    if protocol == MAGPIE_CATALOG:
        return _load_magpie_catalog()
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if protocol == "RESPONSES":
        headers["Accept"] = "text/event-stream, application/json"
    if protocol == "ANTHROPIC":
        headers["anthropic-version"] = "2023-06-01"
    if key:
        if not call["bearer"] and protocol in {"ANTHROPIC", "GEMINI"}:
            headers["x-api-key" if protocol == "ANTHROPIC" else "x-goog-api-key"] = key
        else:
            headers["Authorization"] = f"Bearer {key}"
    data = json.dumps(call["body"], ensure_ascii=False).encode("utf-8")
    request = Request(call["url"], data, headers)
    try:
        with _opener(call["url"]).open(request, timeout=60) as response:
            if response.headers.get_content_type() == "text/event-stream":
                if protocol != "RESPONSES":
                    raise APIError("The selected protocol returned an unexpected event stream.")
                return _read_responses_stream(response)
            body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise APIError("The model response exceeded the size limit.")
        return _result(protocol, _json(body))
    except HTTPError as error:
        with error:
            raise _http_failure(error) from error
    except APIError:
        raise
    except (URLError, OSError, HTTPException) as error:
        raise APIError("Could not reach the model API. Check the Base URL, connection and TLS settings.") from error
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:
        raise APIError("The API returned an unexpected response. Check the selected protocol.") from error


if __name__ == "__main__":
    key = os.environ.get(KEY_ENV, "")
    try:
        result = {"result": perform_request(json.load(sys.stdin.buffer), key)}
    except APIError as error:
        result = {"error": error.as_payload(key)}
    sys.stdout.buffer.write(json.dumps(result).encode("ascii"))
