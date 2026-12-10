"""The brief's own rules, end to end, on the hand-checked mini dataset.

The mini dataset has 20 rows and 2 of them are the same company, so 19 real companies. By hand:

  excluded  Eta Tiny (4 people), Theta Giant (4200), Iota (Netherlands), Kappa (Bauwesen),
            Lambda (Krankenhaus), Mu (customer by domain), Nu (customer by name), Xi (competitor)
  kept      Alpha, Beta DE, Beta AT, Gamma (no domain), Delta, Epsilon, Zeta, Omicron,
            Pi, Rho, Sigma (no domain)  -> 11
"""
import csv
import json
from pathlib import Path

from gtm import config
from gtm.common.store import Store
from gtm.task1 import pipeline
from gtm.verify.report import run_all


def run(mini, client, week=None, companies=None, out=None):
    return pipeline.run(
        companies or mini["companies"], mini["customers"], mini["competitors"],
        out or mini["out"], client=client, week=week,
        state_db=mini["state_db"])


def read(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def test_one_row_per_real_company(mini_inputs, fake_client):
    summary = run(mini_inputs, fake_client)
    assert summary["load"]["company_rows"] == 20
    assert summary["dedupe"]["companies_out"] == 19        # Alpha's two rows merged
    assert summary["dedupe"]["rows_merged_away"] == 1


def test_beta_de_and_beta_at_are_not_merged(mini_inputs, fake_client):
    run(mini_inputs, fake_client)
    accounts = read(Path(mini_inputs["out"]) / "accounts.csv")
    betas = sorted(a["domain"] for a in accounts if a["name"].lower().startswith("beta"))
    assert betas == ["beta.at", "beta.de"]


def test_customers_and_competitors_never_appear(mini_inputs, fake_client):
    run(mini_inputs, fake_client)
    accounts = read(Path(mini_inputs["out"]) / "accounts.csv")
    domains = {a["domain"] for a in accounts}
    assert "mu.de" not in domains and "xi.de" not in domains
    names = {a["name"] for a in accounts}
    assert "Nu Data" not in names                 # customer with no domain, matched by name

    excluded = read(Path(mini_inputs["out"]) / "excluded.csv")
    reasons = {e["name"]: e["excluded_reason"] for e in excluded}
    assert "existing customer" in reasons["Mu Compliance GmbH"]
    assert "existing customer by name" in reasons["Nu Data"]
    assert "competitor" in reasons["Xi Audit GmbH"]


def test_every_exclusion_has_a_reason(mini_inputs, fake_client):
    run(mini_inputs, fake_client)
    excluded = read(Path(mini_inputs["out"]) / "excluded.csv")
    assert len(excluded) == 8
    assert all(e["excluded_reason"].strip() for e in excluded)
    by_name = {e["name"]: e["excluded_reason"] for e in excluded}
    assert "too small" in by_name["Eta Tiny UG"]
    assert "too large" in by_name["Theta Giant SE"]
    assert "outside DACH" in by_name["Iota BV"]
    assert "industry not a fit" in by_name["Kappa Bau GmbH"]


def test_accounts_are_ranked_and_reasoned(mini_inputs, fake_client):
    run(mini_inputs, fake_client)
    accounts = read(Path(mini_inputs["out"]) / "accounts.csv")
    assert accounts, "no accounts produced"
    assert [int(a["rank"]) for a in accounts] == list(range(1, len(accounts) + 1))
    assert all(a["reason"].strip() for a in accounts)
    scores = [int(a["score"]) for a in accounts]
    assert scores == sorted(scores, reverse=True)


def test_capacity_split_is_per_bdr_and_day(mini_inputs, fake_client):
    """With only 11 companies there is no full week, so we check the shape, not the totals."""
    run(mini_inputs, fake_client)
    accounts = read(Path(mini_inputs["out"]) / "accounts.csv")
    bdrs = sorted({int(a["bdr"]) for a in accounts})
    assert bdrs == list(range(1, min(config.BDRS, len(accounts)) + 1))
    assert all(int(a["day"]) == 1 for a in accounts)      # fewer than one day of capacity


def test_contacts_belong_to_accounts_and_follow_the_personas(mini_inputs, fake_client):
    run(mini_inputs, fake_client)
    accounts = {a["company_id"] for a in read(Path(mini_inputs["out"]) / "accounts.csv")}
    contacts = read(Path(mini_inputs["out"]) / "contacts.csv")
    assert contacts
    assert all(c["company_id"] in accounts for c in contacts)
    assert all(c["email_status"] != "invalid" for c in contacts)
    titles = {c["title"] for c in contacts}
    assert "Praktikant Marketing" not in titles           # blocked by personas.md
    for company_id in accounts:
        assert sum(1 for c in contacts if c["company_id"] == company_id) <= config.CONTACTS_PER_COMPANY


def test_a_company_without_a_domain_is_kept_but_flagged(mini_inputs, fake_client):
    """Gamma's website is a LinkedIn page and Sigma has none: they cannot be enriched."""
    run(mini_inputs, fake_client)
    carried = read(Path(mini_inputs["out"]) / "carried_over.csv")
    accounts = read(Path(mini_inputs["out"]) / "accounts.csv")
    everything = {r["name"]: r for r in accounts + carried}
    assert "cannot_enrich_no_domain" in everything["Gamma Analytics AG"]["flags"]
    assert "cannot_enrich_no_domain" in everything["Sigma Industrie GmbH"]["flags"]


def test_running_twice_changes_nothing_and_calls_no_api(mini_inputs, fake_client):
    """Brief: "Run it twice in a row: no duplicates and no unnecessary API calls"."""
    first_out = Path(mini_inputs["tmp"]) / "run1"
    second_out = Path(mini_inputs["tmp"]) / "run2"

    run(mini_inputs, fake_client, out=str(first_out))
    calls_after_first = len(fake_client.vendor.calls)
    assert calls_after_first > 0

    run(mini_inputs, fake_client, out=str(second_out))
    assert len(fake_client.vendor.calls) == calls_after_first, "second run hit the vendor again"
    assert fake_client.cache_hits >= calls_after_first

    for name in ("accounts.csv", "contacts.csv", "excluded.csv", "carried_over.csv"):
        assert (first_out / name).read_text(encoding="utf-8") == \
               (second_out / name).read_text(encoding="utf-8"), f"{name} differs between runs"


def test_next_weeks_file_adds_and_updates_without_duplicates(mini_inputs, fake_client, tmp_path):
    """Brief: "Next week there will be a new file: your system adds and updates, without
    duplicates and without overwriting good data"."""
    run(mini_inputs, fake_client, week="2026-W10")
    week1 = read(Path(mini_inputs["out"]) / "accounts.csv")
    week1_ids = {a["company_id"] for a in week1}

    # Next week's file: one company we know (with a BETTER value in a field we had blank),
    # one company we know with a WORSE value, and one brand new company.
    next_file = tmp_path / "next_week.csv"
    with next_file.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["Company Name", "Website", "Country", "City", "Employees",
                         "Industry", "Source", "Notes"])
        writer.writerow(["Omicron GmbH", "omicron.de", "DE", "Trier", "70", "Software", "", ""])
        writer.writerow(["Alpha Software GmbH", "alpha.de", "", "", "", "", "Webinar", ""])
        writer.writerow(["Tau Fintech GmbH", "tau.de", "DE", "Berlin", "60", "Fintech", "", ""])

    fake_client.vendor.companies["tau.de"] = dict(fake_client.vendor.companies["alpha.de"],
                                            id="cmp_tau", domain="tau.de", name="Tau Fintech GmbH")
    fake_client.vendor.people["cmp_tau"] = fake_client.vendor.people["cmp_alpha"]

    out2 = tmp_path / "week11"
    summary = run(mini_inputs, fake_client, week="2026-W11",
                  companies=str(next_file), out=str(out2))

    week2 = read(out2 / "accounts.csv")
    week2_ids = [a["company_id"] for a in week2]

    assert len(week2_ids) == len(set(week2_ids)), "duplicate company in week 2"
    assert not (set(week2_ids) & week1_ids), "a company already worked was handed out again"
    assert "tau.de" in week2_ids, "the new company was not added"
    assert summary["assign"]["already_worked_skipped"] == len(week1_ids)

    # The master record kept Alpha's good data even though next week's row was emptier.
    store = Store(mini_inputs["state_db"])
    alpha = store.all_companies()["alpha.de"]
    store.close()
    assert alpha["city"] == "Berlin" and alpha["employees_low"] == 80


def test_verify_passes_on_the_pipelines_own_output(mini_inputs, fake_client, capsys):
    """The checks must agree with the pipeline: if they disagree, one of them is wrong."""
    run(mini_inputs, fake_client)
    code = run_all(mini_inputs["out"], mini_inputs["customers"], mini_inputs["competitors"],
                   printer=lambda *a: None)
    assert code == 0


def test_run_summary_counts_balance(mini_inputs, fake_client):
    run(mini_inputs, fake_client)
    summary = json.loads((Path(mini_inputs["out"]) / "run_summary.json").read_text(encoding="utf-8"))
    dedupe, csv_stage = summary["dedupe"], summary["suppress_csv"]
    assert dedupe["companies_out"] + dedupe["rows_merged_away"] == summary["load"]["company_rows"]
    assert csv_stage["kept"] + csv_stage["excluded"] + csv_stage["review"] == dedupe["companies_out"]


def test_next_week_still_fills_a_full_list_from_what_we_know(mini_inputs, fake_client, tmp_path):
    """A thin new file must not shrink the Monday list.

    Companies that did not fit into last week's capacity are still good prospects, and the
    enrichment we paid for is already cached, so the list is built from the master table plus
    the new file -- not from the new file alone.
    """
    run(mini_inputs, fake_client, week="2026-W10")
    week1 = read(Path(mini_inputs["out"]) / "accounts.csv")

    # Next week's export mentions ONE company we already know and nothing else.
    thin = tmp_path / "thin.csv"
    with thin.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["Company Name", "Website", "Country", "City", "Employees",
                         "Industry", "Source", "Notes"])
        writer.writerow(["Zeta Werke AG", "zeta.de", "DE", "Essen", "38", "Maschinenbau", "", ""])

    out2 = tmp_path / "w11"
    summary = run(mini_inputs, fake_client, week="2026-W11",
                  companies=str(thin), out=str(out2))

    assert summary["master"]["known"] >= len(week1)
    assert summary["master"]["this_week"] == 1
    # Everything known is reconsidered, so the carried-over companies are still visible.
    carried = read(out2 / "carried_over.csv")
    week2 = read(out2 / "accounts.csv")
    assert len(week2) + len(carried) > 1, "the thin file shrank what we know"
    assert not ({a["company_id"] for a in week2} & {a["company_id"] for a in week1})
