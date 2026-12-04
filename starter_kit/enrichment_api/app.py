"""
Fake data vendor ("DataNest") for the Secfix GTM Engineer challenge.
Treat it as a black box, like any external API: use the endpoints, not the files.

Run:  uvicorn enrichment_api.app:app --port 8000      (from the starter_kit folder)
Docs: http://localhost:8000/docs
"""
import base64, hashlib, io, json, os, random, re, threading, time, zlib
from typing import Optional
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.responses import JSONResponse, Response
from faker import Faker

_DB = json.loads(zlib.decompress(base64.b64decode((Path(__file__).parent / "vendor_db.bin").read_text())))
_BY_ID = {v["id"]: v for v in _DB.values() if "id" in v}

RATE_PER_SEC = 5          # per API key
DAILY_QUOTA = 10_000      # per API key, resets when the server restarts
FAILURE_RATE = 0.03       # random 503s
SLOW_RATE = 0.01          # random slow responses
PAGE_SIZE = 10
SNAPSHOT = int(os.getenv("DATANEST_SNAPSHOT", "1"))   # vendor data release

app = FastAPI(title="DataNest Enrichment API (fictional)", version="1.3")
_lock = threading.Lock()
_calls: dict = {}
_quota: dict = {}


_bearer = HTTPBearer(auto_error=False, description="Your DataNest key, e.g. dn_test_abc")


def _check(creds: Optional[HTTPAuthorizationCredentials]):
    key = f"Bearer {creds.credentials}" if creds else None
    if not key or not key.startswith("Bearer dn_test_"):
        raise HTTPException(401, detail={"error": "unauthorized", "message": "Send 'Authorization: Bearer <your dn_test_ key>'."})
    k = key.split(" ", 1)[1]
    now = time.time()
    with _lock:
        win = [t for t in _calls.get(k, []) if now - t < 1.0]
        if len(win) >= RATE_PER_SEC:
            _calls[k] = win
            raise HTTPException(429, detail={"error": "rate_limited", "message": f"Max {RATE_PER_SEC} requests per second."},
                                headers={"Retry-After": "1"})
        used = _quota.get(k, 0)
        if used >= DAILY_QUOTA:
            raise HTTPException(429, detail={"error": "quota_exceeded", "message": "Daily quota used up."})
        win.append(now); _calls[k] = win; _quota[k] = used + 1
    if random.random() < FAILURE_RATE:
        raise HTTPException(503, detail={"error": "upstream_unavailable", "message": "Try again later."})
    if random.random() < SLOW_RATE:
        time.sleep(4)
    return DAILY_QUOTA - _quota[k]


@app.middleware("http")
async def quota_header(request: Request, call_next):
    resp = await call_next(request)
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer dn_test_"):
        resp.headers["X-Quota-Remaining"] = str(DAILY_QUOTA - _quota.get(auth.split(" ", 1)[1], 0))
    return resp


def _company_out(c):
    f = c.get("funding") or None
    emp = c.get("_week2", {}).get("employees", c["employees"]) if SNAPSHOT >= 2 else c["employees"]
    return {"id": c["id"], "name": c["name"], "domain": c["domain"], "country_code": c["country"], "city": c["city"],
            "employee_count": emp, "industry": c["industry"], "founded_year": c["founded"],
            "certifications": c["certifications"],
            "last_funding": None if not f else {"months_ago": f["last_round_months_ago"], "amount_eur": f["amount_eur"]},
            "logo_url": _logo_url(c),
            "open_roles": (["IT Security Manager (m/w/d)"] if c["hiring_security"] else []) + (["Senior Backend Engineer"] if c["employees"] > 40 else [])}


_LEGAL = re.compile(r"\s*\b(gmbh\s*&\s*co\.?\s*kg|gmbh|ag|se|kg|ug|ohg|e\.k\.|sarl|sa|ltd|inc)\b.*$", re.I)
_LOGO_FORCE = {"cmp_09001", "cmp_01232"}


def _logo_kind(c):
    """Like real vendors: most companies have a logo, some don't, a few links are broken."""
    if c["id"] in _LOGO_FORCE:
        return "ok"
    h = int(hashlib.sha256((c["id"] + "logo").encode()).hexdigest()[:6], 16) % 100
    return "none" if h < 20 else "broken" if h < 25 else "ok"


def _logo_url(c):
    return None if _logo_kind(c) == "none" else f"http://localhost:8000/v1/companies/{c['id']}/logo"


def _logo_png(c):
    from PIL import Image, ImageDraw, ImageFont
    seed = int(hashlib.sha256(c["id"].encode()).hexdigest()[:8], 16); r = random.Random(seed)
    name = _LEGAL.sub("", c["name"]).strip() or c["name"]
    color = r.choice([(37, 99, 235), (220, 38, 38), (5, 150, 105), (217, 119, 6), (79, 70, 229), (14, 116, 144), (190, 24, 93), (31, 41, 55)])
    font = ImageFont.truetype(str(Path(__file__).parent / "_logo_font.otf"), 44)
    w = int(ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength(name, font=font)) + 130
    im = Image.new("RGBA", (w, 100), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    shape = r.choice(["round", "circle", "square"])
    box = [10, 14, 82, 86]
    (d.ellipse if shape == "circle" else d.rounded_rectangle)(box, **({"radius": 16} if shape == "round" else {"radius": 0} if shape == "square" else {}), fill=color)
    d.text((46, 50), name[0].upper(), font=font, fill="white", anchor="mm")
    d.text((100, 50), name, font=font, fill=color if r.random() < .5 else (17, 24, 39), anchor="lm")
    buf = io.BytesIO(); im.save(buf, "PNG"); return buf.getvalue()


@app.get("/v1/health")
def health():
    return {"status": "ok"}


@app.get("/v1/companies/lookup")
def lookup(domain: str = Query(..., description="Bare domain, e.g. example.de"), auth: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)):
    _check(auth)
    d = domain.strip()
    if not d or "/" in d or ":" in d or "@" in d or d.lower().startswith("www.") or " " in d or "." not in d:
        raise HTTPException(400, detail={"error": "invalid_domain", "message": "Send a bare domain like example.de (no protocol, www, path or email)."})
    c = _DB.get(d.lower())
    if c is None:
        raise HTTPException(404, detail={"error": "not_found", "message": "No company for this domain."})
    if "_moved_to" in c:
        return JSONResponse(status_code=200, content={"status": "moved", "new_domain": c["_moved_to"],
                                                      "message": "This company now uses a different domain."})
    return {"status": "ok", "company": _company_out(c)}


TITLES = {
    "exec": ["CEO", "Geschäftsführer", "Managing Director", "Co-Founder & CEO", "Founder", "Geschäftsführerin"],
    "tech": ["CTO", "Chief Technology Officer", "VP Engineering", "Head of Engineering", "Co-Founder & CTO"],
    "it": ["Head of IT", "IT-Leiter", "Leiter IT", "IT Manager", "Head of IT & Infrastructure", "Teamlead IT"],
    "sec": ["CISO", "Information Security Officer", "Informationssicherheitsbeauftragter", "IT Security Manager", "Security Engineer"],
    "qm": ["Head of Quality", "Qualitätsmanager", "Quality & Compliance Manager", "Compliance Manager", "Datenschutzbeauftragter"],
    "ops": ["COO", "Head of Operations", "CFO", "Kaufmännischer Leiter"],
    "other": ["Software Engineer", "Sales Manager", "Account Executive", "HR Manager", "Marketing Manager", "Working Student IT",
              "Office Manager", "Product Manager", "Assistant to the CEO", "Praktikant Marketing", "Customer Success Manager"],
}


def _people(c):
    seed = int(hashlib.sha256(c["id"].encode()).hexdigest()[:8], 16)
    r = random.Random(seed); fk = Faker("de_DE"); fk.seed_instance(seed)
    n = max(3, min(60, int(c["employees"] ** 0.6) + r.randint(0, 4)))
    roles = ["exec"] + (["tech"] if r.random() < .7 else []) + (["it"] if c["employees"] > 30 and r.random() < .7 else []) \
        + (["sec"] if (c["employees"] > 80 and r.random() < .5) or c.get("hiring_security") and r.random() < .3 else []) \
        + (["qm"] if r.random() < .25 else []) + (["ops"] if r.random() < .4 else [])
    roles += ["other"] * max(0, n - len(roles))
    dom = c["domain"]; out = []
    for i, role in enumerate(roles):
        fn, ln = fk.first_name(), fk.last_name()
        pattern = r.choice(["{f}.{l}", "{f}", "{fi}{l}", "{f}.{l}"])
        local = pattern.format(f=fn.lower(), l=ln.lower(), fi=fn[0].lower())
        local = local.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss").replace(" ", "")
        status = r.choices(["verified", "catch_all", "invalid", "unknown"], weights=[70, 15, 8, 7])[0]
        left = r.random() < 0.07
        out.append({"id": f"{c['id']}_p{i+1:02d}", "first_name": fn, "last_name": ln, "title": r.choice(TITLES[role]),
                    "email": None if r.random() < .06 else f"{local}@{dom}", "email_status": status,
                    "linkedin_url": None if r.random() < .15 else f"https://www.linkedin.com/in/{fn.lower()}-{ln.lower()}-{r.randint(100,999)}",
                    "still_at_company": not left, "last_verified_days_ago": r.randint(1, 400)})
    if SNAPSHOT >= 2 and c.get("_week2", {}).get("ceo_left"):
        for p_ in out:
            if p_["title"] in TITLES["exec"]:
                p_["still_at_company"] = False
        fn, ln = fk.first_name(), fk.last_name()
        out.append({"id": f"{c['id']}_p99", "first_name": fn, "last_name": ln, "title": "CEO", "email": f"{fn.lower()}.{ln.lower()}@{dom}".replace("ä","ae").replace("ö","oe").replace("ü","ue").replace("ß","ss"),
                    "email_status": "verified", "linkedin_url": None, "still_at_company": True, "last_verified_days_ago": 2})
    if c["id"] == "cmp_09001":   # Brandtwerk Software: the people from the first call (call_transcript.md)
        keep_out = set(TITLES["exec"] + TITLES["tech"] + TITLES["it"])
        out = [p_ for p_ in out if p_["title"] not in keep_out]
        known = [("Michael", "Brandt", "CEO", "michael.brandt", "https://www.linkedin.com/in/michael-brandt-412", 12),
                 ("Jana", "Kessler", "CTO", "jana.kessler", "https://www.linkedin.com/in/jana-kessler-587", 9),
                 ("Tobias", "Wendt", "Head of IT", "tobias.wendt", "https://www.linkedin.com/in/tobias-wendt-236", 15)]
        for j, (fn, ln, title, local, li, days) in enumerate(known):
            out.append({"id": f"{c['id']}_k{j+1:02d}", "first_name": fn, "last_name": ln, "title": title,
                        "email": f"{local}@{dom}", "email_status": "verified", "linkedin_url": li,
                        "still_at_company": True, "last_verified_days_ago": days})
    r.shuffle(out)
    return out


@app.get("/v1/companies/{company_id}/people")
def people(company_id: str, page: int = Query(1, ge=1), auth: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)):
    _check(auth)
    c = _BY_ID.get(company_id)
    if c is None:
        raise HTTPException(404, detail={"error": "not_found", "message": "Unknown company id."})
    ppl = _people(c)
    total_pages = max(1, -(-len(ppl) // PAGE_SIZE))
    if page > total_pages:
        return {"data": [], "page": page, "total_pages": total_pages, "next_page": None}
    return {"data": ppl[(page - 1) * PAGE_SIZE: page * PAGE_SIZE], "page": page, "total_pages": total_pages,
            "next_page": page + 1 if page < total_pages else None}


@app.get("/v1/companies/{company_id}/logo")
def logo(company_id: str, auth: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)):
    _check(auth)
    c = _BY_ID.get(company_id)
    if c is None or _logo_kind(c) != "ok":
        raise HTTPException(404, detail={"error": "not_found", "message": "No logo for this company."})
    return Response(_logo_png(c), media_type="image/png")
