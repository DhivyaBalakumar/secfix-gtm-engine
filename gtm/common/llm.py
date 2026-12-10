"""Claude client: ask for JSON, insist on getting JSON, never let a failure stop the tool.

Written over urllib for the same reason as the DataNest client: the whole repo then installs
with nothing but pytest, and the retry, backoff and error handling are code I can show and
test rather than behaviour I have to trust. Swapping in the official `anthropic` SDK would be
a one-line change inside `complete()`.

Nothing in this file knows about Secfix, calls or follow-ups. It takes a prompt and returns
text or parsed JSON. gtm/task2 supplies all the meaning.
"""
import json
import random
import re
import time
import urllib.error
import urllib.request

from gtm import config
from gtm.common.log import LOG

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
GEMINI_URL_TEMPLATE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

_KEY_ENV_VARS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
}

# Retrying these only wastes money and time: the key or the request is wrong.
PERMANENT_STATUSES = (400, 401, 403, 404, 413)


class LLMError(RuntimeError):
    """The model could not be reached or refused the request. Callers fall back, never crash."""


class LLMClient:
    def __init__(self, api_key=None, model=None, max_retries=None, sleep=time.sleep,
                 summary=None):
        self.provider = (config.LLM_PROVIDER or "anthropic").strip().lower()
        if self.provider == "gemini":
            self.api_key = api_key if api_key is not None else config.GEMINI_API_KEY
            self.model = model or config.GEMINI_MODEL
        elif self.provider == "anthropic":
            self.api_key = api_key if api_key is not None else config.ANTHROPIC_API_KEY
            self.model = model or config.ANTHROPIC_MODEL
        else:
            raise LLMError(f"unsupported LLM_PROVIDER: {self.provider!r}")
        self.max_retries = max_retries if max_retries is not None else config.LLM_MAX_RETRIES
        self._sleep = sleep
        self.summary = summary
        self.calls = 0

    @property
    def available(self):
        return bool(self.api_key)

    def complete(self, prompt, system=None, max_tokens=None, temperature=0):
        """-> the model's text. Raises LLMError rather than returning something unusable.

        temperature defaults to 0: the same call should give the same follow-up, so an AE who
        reruns a transcript does not get a different email each time.
        """
        if not self.available:
            key_var = _KEY_ENV_VARS.get(self.provider, "ANTHROPIC_API_KEY")
            raise LLMError(f"{key_var} is not set")

        payload = self._build_payload(prompt, system=system, max_tokens=max_tokens,
                                      temperature=temperature)

        for attempt in range(self.max_retries + 1):
            status, body = self._post(payload)
            self.calls += 1
            if self.summary:
                self.summary.bump("llm", "calls")

            if status == 200 and body:
                text = self._extract_text(body)
                if text:
                    return text
                raise LLMError("the model returned an empty response")

            if status in PERMANENT_STATUSES:
                message = (body or {}).get("error", {}).get("message", "")
                raise LLMError(f"request refused ({status}): {message or 'no detail'}")

            if attempt < self.max_retries:
                wait = config.LLM_BACKOFF_BASE * (2 ** attempt) + random.uniform(0, 0.3)
                LOG.debug("LLM transient %s, retrying in %.1fs", status, wait)
                if self.summary:
                    self.summary.bump("llm", "retries")
                self._sleep(wait)
                continue

            raise LLMError(f"gave up after {attempt + 1} attempts (last status {status})")

        raise LLMError("unreachable")

    def _build_payload(self, prompt, system=None, max_tokens=None, temperature=0):
        if self.provider == "gemini":
            generation_config = {"temperature": temperature, "responseMimeType": "application/json"}
            if max_tokens is not None:
                generation_config["maxOutputTokens"] = max_tokens
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": generation_config,
            }
            if system:
                payload["systemInstruction"] = {"parts": [{"text": system}]}
            return payload

        payload = {
            "model": self.model,
            "max_tokens": max_tokens or config.LLM_MAX_TOKENS,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system
        return payload

    def _extract_text(self, body):
        if self.provider == "gemini":
            candidates = body.get("candidates") or []
            parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
            return (parts[0].get("text") or "").strip() if parts else ""
        parts = [block.get("text", "") for block in body.get("content", [])
                 if block.get("type") == "text"]
        return "".join(parts).strip()

    def complete_json(self, prompt, system=None, max_tokens=None):
        """Same, but the answer must parse as a JSON object.

        Models like to wrap JSON in prose or a fenced block even when told not to, so we strip
        both before parsing rather than failing on a cosmetic problem.
        """
        text = self.complete(prompt, system=system, max_tokens=max_tokens)
        try:
            return extract_json(text)
        except ValueError as error:
            raise LLMError(f"the model did not return usable JSON: {error}") from error

    def _post(self, payload):
        if self.provider == "gemini":
            url = GEMINI_URL_TEMPLATE.format(model=self.model)
            headers = {
                "content-type": "application/json",
                "x-goog-api-key": self.api_key,
            }
        else:
            url = API_URL
            headers = {
                "content-type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": API_VERSION,
            }
        request = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), method="POST")
        for key, value in headers.items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=config.LLM_TIMEOUT) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            try:
                return error.code, json.loads(error.read() or b"null")
            except (ValueError, OSError):
                return error.code, None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            LOG.debug("LLM transport error: %s", error)
            return 0, None


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text):
    """Pull a JSON object out of a model reply. -> dict, or raises ValueError."""
    candidates = [match.group(1) for match in _FENCE.finditer(text)]
    candidates.append(text)

    # Last resort: the outermost {...} in the reply.
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start:end + 1])

    for candidate in candidates:
        candidate = candidate.strip()
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("no JSON object found in the reply")
