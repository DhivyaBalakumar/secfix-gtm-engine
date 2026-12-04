"""ICP fit score 0-100, with the reason in plain words.

Brief: "Prioritize the companies by ICP fit and show the reason in plain words."

No LLM here, deliberately. Every input is a fact we already hold and every rule is checkable,
so rules are free, instant, identical on every run, and a BDR can read why a company ranks
where it does. An LLM would make all four of those worse. (That trade-off is in the README.)

The weights live in config.WEIGHTS. They are a judgement call, not a truth: the structure --
fit first, then urgency signals, then penalties -- is the part worth defending.
"""
from gtm import config


def _size_band(low, high):
    """-> ("sweet_spot" | "in_range" | "unknown", text for the reason)."""
    if low is None or high is None:
        return "unknown", "size unknown"
    text = str(low) if low == high else f"{low}-{high}"
    sweet_low, sweet_high = config.SWEET_SPOT
    midpoint = (low + high) / 2
    if sweet_low <= midpoint <= sweet_high:
        return "sweet_spot", f"{text} employees"
    return "in_range", f"{text} employees"


def _is_automotive(company):
    """The TISAX signal comes from being an automotive supplier, whichever industry bucket
    the company landed in: a software company selling to car makers still needs TISAX."""
    text = " ".join([company.get("industry_raw", ""), company.get("vendor_industry", "")]).lower()
    return any(word in text for word in ("automot", "automobil", "fahrzeug"))


def _hiring_security(company):
    roles = company.get("open_roles") or []
    return [role for role in roles
            if any(word in role.lower() for word in config.SECURITY_ROLE_WORDS)]


def score(company):
    """-> (score 0-100, reason string, components dict).

    The components are returned as well as the number so `gtm verify` and the tests can check
    that the reason actually matches the arithmetic.
    """
    weights = config.WEIGHTS
    points, reasons, components = 0, [], {}

    def add(key, value, text=None):
        nonlocal points
        points += value
        components[key] = value
        if text:
            reasons.append(text)

    # ---- fit: country ----
    country = company.get("country")
    if country in config.DACH:
        reasons.append({"DE": "Germany", "AT": "Austria", "CH": "Switzerland"}[country])

    # ---- fit: industry ----
    industry = company.get("industry", "unknown")
    label = company.get("vendor_industry") or company.get("industry_raw") or "industry unknown"
    if industry == "tech":
        add("industry", weights["industry_tech"], label.lower())
    elif industry == "tech_near":
        add("industry", weights["industry_tech_near"], label.lower())
    else:
        add("industry", weights["industry_unknown"], "industry unknown")

    # ---- fit: size ----
    band, size_text = _size_band(company.get("employees_low"), company.get("employees_high"))
    add("size", weights[f"size_{band}"], size_text)

    # ---- urgency signals (ICP.md "Signals that a company needs us now") ----
    funding = company.get("last_funding")
    if funding and funding.get("months_ago") is not None:
        months = funding["months_ago"]
        if months <= config.FUNDING_RECENT_MONTHS:
            add("funding", weights["signal_funding"], f"raised funding {months} months ago")

    security_roles = _hiring_security(company)
    if security_roles:
        add("security_hiring", weights["signal_security_hiring"],
            f"hiring for security ({security_roles[0]})")

    certifications = company.get("certifications") or []
    has_iso = config.CERT_ISO in certifications
    has_tisax = config.CERT_TISAX in certifications

    if _is_automotive(company) and not has_tisax:
        add("automotive_no_tisax", weights["signal_automotive_no_tisax"],
            "automotive supplier without TISAX")

    # ---- penalties ----
    if has_iso:
        add("has_iso", weights["penalty_has_iso"], f"already has {config.CERT_ISO}")
    if has_tisax:
        add("has_tisax", weights["penalty_has_tisax"], f"already has {config.CERT_TISAX}")

    # ---- old CRM notes: soft signals only, never a silent exclusion ----
    notes = [note.lower() for note in company.get("crm_notes", [])]
    if any("hot lead" in note for note in notes):
        add("note_hot_lead", weights["note_hot_lead"], "marked hot lead in an old export")
    if any("not interested" in note for note in notes):
        add("note_not_interested", weights["note_not_interested"],
            "said not interested in 2024")
    if any("already has iso" in note for note in notes) and not has_iso:
        # Unconfirmed hearsay from an old export: a small penalty, not the full one.
        add("note_maybe_iso", weights["note_maybe_iso"], "old note suspects ISO 27001")

    # ---- data confidence ----
    if company.get("enriched"):
        add("enriched", weights["enriched_bonus"])

    final = max(0, min(100, points))
    reason = "; ".join(r for r in reasons if r)
    return final, reason, components


def score_all(companies):
    """Scores in place and returns the list sorted best first.

    Ties break on company_id so the order is identical on every run -- which is what makes
    "run it twice, get the same file" possible.
    """
    for company in companies:
        company["score"], company["reason"], company["score_components"] = score(company)
    return sorted(companies, key=lambda c: (-c["score"], c["company_id"]))
