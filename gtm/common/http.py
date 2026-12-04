"""DataNest API client. Standard library only (urllib), so the pipeline needs no HTTP package.

This file is where five of the six pipeline patterns live, and it is deliberately the only
place that talks to the network:

  retry + backoff   503 / timeout -> 0.5s, 1s, 2s, 4s (+ jitter), then give up on THAT call
  rate limiting     the vendor allows 5 requests/second, so we never send a 6th
  429 handling      rate_limited -> wait Retry-After and retry; quota_exceeded -> stop entirely
  caching           every answer, including permanent failures, so a second run calls nothing
  per-record errors a failure returns a status to the caller instead of crashing the run

Pagination and batching are the caller's job (see enrich.py / contacts.py), because only the
caller knows when it has seen enough people.

Reusability: nothing here mentions companies, the ICP or Secfix. It is "a client for a
rate-limited JSON API with a cache", and Task 2 reuses it unchanged.
"""
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request

from gtm import config
from gtm.common.log import LOG


class QuotaExceeded(RuntimeError):
    """The vendor's daily quota is gone. Enrichment stops; the pipeline still finishes."""


# Statuses that will never succeed on retry. Retrying them only burns quota.
PERMANENT_STATUSES = (400, 401, 403, 404)


class DataNestClient:
    def __init__(self, base_url=None, api_key=None, store=None, summary=None,
                 rate_per_second=None, max_retries=None, sleep=time.sleep):
        self.base_url = (base_url or config.API_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else config.API_KEY
        self.store = store
        self.summary = summary
        self.rate_per_second = rate_per_second or config.API_RATE_PER_SECOND
        self.max_retries = max_retries if max_retries is not None else config.API_MAX_RETRIES
        self._sleep = sleep                 # injected so tests run instantly
        self._last_call_at = None           # for the rate limiter (smooth pacing)
        self.quota_remaining = None
        self.quota_exhausted = False
        self.calls = 0
        self.cache_hits = 0

    # ---------------- public API ----------------
    def lookup_company(self, domain):
        """GET /v1/companies/lookup?domain=<bare domain>  ->  (status, body)."""
        return self._get("/v1/companies/lookup", {"domain": domain})

    def get_people(self, company_id, page=1):
        """GET /v1/companies/{id}/people?page=N  ->  (status, body with data/page/total_pages)."""
        return self._get(f"/v1/companies/{company_id}/people", {"page": page})

    def get_logo_bytes(self, company_id):
        """The logo is a PNG, not JSON. Used by Task 2 only, and it costs quota like any call."""
        return self._request_raw(f"/v1/companies/{company_id}/logo")

    # ---------------- caching layer ----------------
    def _cache_key(self, path, params):
        query = urllib.parse.urlencode(sorted((params or {}).items()))
        return f"{path}?{query}" if query else path

    def _get(self, path, params=None):
        key = self._cache_key(path, params)

        if self.store is not None:
            cached = self.store.cache_get(key)
            if cached is not None:
                self.cache_hits += 1
                if self.summary:
                    self.summary.bump("enrich", "cache_hits")
                return cached

        status, body = self._get_with_retries(path, params)

        # Cache successes AND permanent failures: a 404 is a fact about the vendor's data, and
        # re-asking next week would waste quota to learn the same thing.
        if self.store is not None and (status == 200 or status in PERMANENT_STATUSES):
            self.store.cache_put(key, status, body)
        return status, body

    # ---------------- retry / rate limiting ----------------
    def _respect_rate_limit(self):
        """Pace calls evenly instead of bursting.

        Sending 5 calls instantly and then waiting is within "5 per second" on average, but it
        collides with the vendor's own window at the boundary and earns a 429 -- and a 429 costs
        a full second of Retry-After. Spacing calls 1/rate apart (plus a small safety margin)
        measurably finishes a 2,500-company run faster than bursting does.
        """
        min_gap = 1.0 / self.rate_per_second * 1.08
        if self._last_call_at is not None:
            wait = min_gap - (time.monotonic() - self._last_call_at)
            if wait > 0:
                self._sleep(wait)
        self._last_call_at = time.monotonic()

    def _get_with_retries(self, path, params):
        if self.quota_exhausted:
            raise QuotaExceeded("daily quota already exhausted earlier in this run")

        for attempt in range(self.max_retries + 1):
            self._respect_rate_limit()
            status, body, retry_after = self._request_json(path, params)
            self.calls += 1
            if self.summary:
                self.summary.bump("enrich", "api_calls")

            if status == 200:
                return status, body

            if status in PERMANENT_STATUSES:
                LOG.debug("permanent %s for %s", status, path)
                if self.summary:
                    self.summary.bump("enrich", f"http_{status}")
                return status, body

            if status == 429:
                error = (body or {}).get("detail", {})
                error = error.get("error") if isinstance(error, dict) else None
                if error == "quota_exceeded":
                    self.quota_exhausted = True
                    LOG.warning("DataNest daily quota exceeded after %s calls; "
                                "stopping enrichment and finishing the run", self.calls)
                    raise QuotaExceeded("quota_exceeded")
                wait = retry_after if retry_after is not None else 1.0
                LOG.debug("rate limited, waiting %.2fs (attempt %s)", wait, attempt + 1)
                if self.summary:
                    self.summary.bump("enrich", "rate_limited")
                self._sleep(wait)
                continue

            # 5xx, timeout or transport error: exponential backoff with jitter
            if attempt < self.max_retries:
                wait = config.API_BACKOFF_BASE * (2 ** attempt) + random.uniform(0, 0.2)
                LOG.debug("transient %s for %s, backing off %.2fs", status, path, wait)
                if self.summary:
                    self.summary.bump("enrich", "transient_errors")
                self._sleep(wait)
                continue

            LOG.warning("giving up on %s after %s attempts (last status %s)",
                        path, attempt + 1, status)
            if self.summary:
                self.summary.bump("enrich", "gave_up")
            return status, body

        return 0, None

    # ---------------- transport ----------------
    def _build_request(self, path, params=None):
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url)
        request.add_header("Authorization", f"Bearer {self.api_key}")
        request.add_header("Accept", "application/json")
        return request

    def _request_json(self, path, params=None):
        """-> (status, parsed body or None, retry_after seconds or None). Never raises."""
        try:
            with urllib.request.urlopen(self._build_request(path, params),
                                        timeout=config.API_TIMEOUT) as response:
                self._read_quota_header(response)
                raw = response.read()
                return response.status, (json.loads(raw) if raw else None), None
        except urllib.error.HTTPError as error:
            self._read_quota_header(error)
            retry_after = error.headers.get("Retry-After") if error.headers else None
            try:
                body = json.loads(error.read() or b"null")
            except (ValueError, OSError):
                body = None
            return error.code, body, _as_float(retry_after)
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            LOG.debug("transport error for %s: %s", path, error)
            return 0, None, None

    def _request_raw(self, path):
        """For binary responses (the logo PNG). -> (status, bytes or None)."""
        self._respect_rate_limit()
        self.calls += 1
        try:
            with urllib.request.urlopen(self._build_request(path),
                                        timeout=config.API_TIMEOUT) as response:
                self._read_quota_header(response)
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            self._read_quota_header(error)
            return error.code, None
        except (urllib.error.URLError, TimeoutError, OSError):
            return 0, None

    def _read_quota_header(self, response):
        value = None
        if getattr(response, "headers", None):
            value = response.headers.get("X-Quota-Remaining")
        if value is not None:
            try:
                self.quota_remaining = int(value)
                if self.summary:
                    self.summary.set("enrich", quota_remaining=self.quota_remaining)
            except ValueError:
                pass


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
