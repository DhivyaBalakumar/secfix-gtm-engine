"""Brief: "When the API fails or limits you, your pipeline keeps going and logs what happened."

Each test injects one failure and asserts the run survives it. The fake client's sleep is a
no-op, so backoff is verified by the recorded wait times rather than by waiting.
"""
import pytest

from gtm.common.http import DataNestClient, QuotaExceeded
from gtm.common.store import Store
from gtm.task1 import enrich as enrich_mod
from tests.conftest import FakeVendor, vendor_company


class ScriptedTransport(DataNestClient):
    """A real client with the network swapped out, so retry, backoff, caching and the rate
    limiter are all the production code paths."""

    def __init__(self, script, **kwargs):
        self.script = list(script)              # (status, body, retry_after) per attempt
        self.attempts = 0
        self.waits = []
        super().__init__(base_url="http://test", api_key="dn_test_x",
                         sleep=self.waits.append, **kwargs)

    def _request_json(self, path, params=None):
        self.attempts += 1
        return self.script.pop(0) if self.script else (503, None, None)


def company(domain="a.de"):
    return {"company_id": domain, "name": "A", "name_key": "a", "domain": domain, "flags": []}


def test_rate_limit_waits_retry_after_then_succeeds():
    client = ScriptedTransport([
        (429, {"detail": {"error": "rate_limited"}}, 2.0),
        (200, {"status": "ok", "company": vendor_company("c1", "a.de", "A")}, None),
    ])
    status, body = client.lookup_company("a.de")
    assert status == 200 and body["status"] == "ok"
    assert 2.0 in client.waits            # it honoured Retry-After rather than guessing


def test_server_error_backs_off_exponentially_then_gives_up():
    client = ScriptedTransport([(503, None, None)] * 10, max_retries=3)
    status, _ = client.lookup_company("a.de")
    assert status == 503
    assert client.attempts == 4                       # 1 try + 3 retries
    backoffs = [w for w in client.waits if w >= 0.5]
    assert backoffs == sorted(backoffs) and len(backoffs) == 3   # 0.5, 1, 2 (+ jitter)


def test_not_found_is_never_retried():
    """A 404 is a fact about the vendor's data. Retrying it only burns quota."""
    client = ScriptedTransport([(404, None, None), (200, {"status": "ok"}, None)])
    status, _ = client.lookup_company("a.de")
    assert status == 404 and client.attempts == 1


def test_quota_exceeded_raises_once_and_then_refuses_to_call_again():
    client = ScriptedTransport([(429, {"detail": {"error": "quota_exceeded"}}, None)])
    with pytest.raises(QuotaExceeded):
        client.lookup_company("a.de")
    assert client.quota_exhausted
    with pytest.raises(QuotaExceeded):
        client.lookup_company("b.de")
    assert client.attempts == 1                 # the second call never reached the network


def test_quota_exhaustion_does_not_stop_the_pipeline():
    class OutOfQuota(FakeVendor):
        def lookup_company(self, domain):
            raise QuotaExceeded("quota_exceeded")

    companies = [company("a.de"), company("b.de")]
    result, stats = enrich_mod.enrich(companies, OutOfQuota(), None)
    assert stats["skipped_quota"] == 2
    assert all("not_enriched_quota" in c["flags"] for c in result)   # flagged, not lost


def test_one_failing_company_does_not_affect_the_others():
    vendor = FakeVendor(
        companies={"a.de": vendor_company("c1", "a.de", "A"),
                   "b.de": vendor_company("c2", "b.de", "B")},
        failures={"a.de": [503, 503, 503, 503, 503]})

    class NoRetryClient(FakeVendor):
        def lookup_company(self, domain):
            status, body = vendor.lookup_company(domain)
            return status, body

    companies = [company("a.de"), company("b.de")]
    result, stats = enrich_mod.enrich(companies, NoRetryClient(), None)
    assert stats["ok"] == 1 and stats["failed"] == 1
    assert "enrichment_failed" in result[0]["flags"]
    assert result[1]["enriched"] is True


def test_moved_domain_is_followed_once():
    vendor = FakeVendor(companies={"old.de": "moved:new.de",
                                   "new.de": vendor_company("c1", "new.de", "New")})
    companies = [company("old.de")]
    result, stats = enrich_mod.enrich(companies, vendor, None)
    assert stats["moved"] == 1 and result[0]["vendor_id"] == "c1"
    assert "domain_moved" in result[0]["flags"] and result[0]["moved_from"] == "old.de"


def test_a_company_with_no_domain_is_never_looked_up():
    vendor = FakeVendor()
    result, stats = enrich_mod.enrich([company("")], vendor, None)
    assert vendor.calls == [] and stats["skipped_no_domain"] == 1
    assert "cannot_enrich_no_domain" in result[0]["flags"]


def test_permanent_failures_are_cached_so_a_rerun_costs_nothing(tmp_path):
    store = Store(tmp_path / "s.sqlite")
    client = ScriptedTransport([(404, None, None)], store=store)
    assert client.lookup_company("a.de")[0] == 404
    assert client.lookup_company("a.de")[0] == 404
    assert client.attempts == 1 and client.cache_hits == 1
    store.close()
