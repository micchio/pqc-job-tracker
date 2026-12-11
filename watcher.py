#!/usr/bin/env python3
"""
PQC / infosec job watcher.

Every run:
  1. reads companies.yaml
  2. pulls open jobs from each company's job system (Greenhouse, Lever, Ashby,
     Workday, SmartRecruiters, Recruitee, Workable, Personio, Adzuna, or a plain
     careers page)
  3. keeps the ones that fit your filters (Netherlands + junior/intern + security)
  4. posts the NEW ones to Discord
  5. writes docs/jobs.json, which the website (docs/index.html) shows

State lives in data/state.json so nothing is posted twice.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse, quote

import requests
import yaml

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "companies.yaml"
STATE_PATH = ROOT / "data" / "state.json"
SITE_JSON = ROOT / "docs" / "jobs.json"

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36 pqc-job-tracker")
TIMEOUT = 25

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "en,nl;q=0.8"})


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def log(*a):
    print(*a, flush=True)


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def get_json(url, **kw):
    r = session.get(url, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r.json()


def get_text(url, **kw):
    r = session.get(url, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r.text, r.url


def job(company, title, url, location="", posted=None, source="", extra=None):
    """Normalised job record."""
    title = re.sub(r"\s+", " ", html.unescape(title or "")).strip()
    location = re.sub(r"\s+", " ", html.unescape(location or "")).strip()
    return {
        "company": company,
        "title": title,
        "url": url,
        "location": location,
        "posted": posted,
        "source": source,
        "context": (extra or {}).get("context", ""),
    }


# --------------------------------------------------------------------------- #
# Fetchers, one per job system
# --------------------------------------------------------------------------- #
def fetch_greenhouse(c):
    out = []
    for board in _as_list(c["board"]):
        data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs")
        for j in data.get("jobs", []):
            out.append(job(c["name"], j.get("title"), j.get("absolute_url"),
                           (j.get("location") or {}).get("name", ""),
                           j.get("first_published") or j.get("updated_at"), "greenhouse"))
    return out


def fetch_lever(c):
    out = []
    host = "api.eu.lever.co" if c.get("region") == "eu" else "api.lever.co"
    data = get_json(f"https://{host}/v0/postings/{c['board']}?mode=json")
    for j in data:
        cat = j.get("categories") or {}
        locs = [cat.get("location") or ""] + list(cat.get("allLocations") or [])
        posted = None
        if j.get("createdAt"):
            posted = datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc).isoformat()
        out.append(job(c["name"], j.get("text"), j.get("hostedUrl"),
                       "; ".join(dict.fromkeys(l for l in locs if l)) +
                       (f" ({j.get('workplaceType')})" if j.get("workplaceType") else ""),
                       posted, "lever",
                       {"context": cat.get("commitment") or ""}))
    return out


def fetch_ashby(c):
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{c['board']}")
    out = []
    for j in data.get("jobs", []):
        locs = [j.get("location") or ""]
        locs += [s.get("location", "") for s in j.get("secondaryLocations") or []]
        if j.get("isRemote"):
            locs.append("Remote")
        out.append(job(c["name"], j.get("title"), j.get("jobUrl"),
                       "; ".join(l for l in locs if l), j.get("publishedAt"), "ashby",
                       {"context": j.get("employmentType") or ""}))
    return out


def fetch_smartrecruiters(c):
    out, offset = [], 0
    while True:
        data = get_json(f"https://api.smartrecruiters.com/v1/companies/{c['board']}/postings",
                        params={"limit": 100, "offset": offset})
        for j in data.get("content", []):
            loc = j.get("location") or {}
            locs = loc.get("fullLocation") or ", ".join(
                x for x in [loc.get("city"), loc.get("country")] if x)
            if loc.get("remote"):
                locs += " (Remote)"
            out.append(job(c["name"], j.get("name"),
                           f"https://jobs.smartrecruiters.com/{c['board']}/{j.get('id')}",
                           locs, j.get("releasedDate"), "smartrecruiters"))
        offset += 100
        if offset >= data.get("totalFound", 0) or offset > 1000:
            break
    return out


def fetch_recruitee(c):
    base = c["board"]
    if not base.startswith("http"):
        base = f"https://{base}.recruitee.com"
    data = get_json(base.rstrip("/") + "/api/offers/")
    out = []
    for j in data.get("offers", []):
        locs = [j.get("location") or "", j.get("city") or "", j.get("country") or ""]
        if j.get("remote"):
            locs.append("Remote")
        out.append(job(c["name"], j.get("title"), j.get("careers_url"),
                       ", ".join(dict.fromkeys(l for l in locs if l)),
                       j.get("published_at") or j.get("created_at"), "recruitee",
                       {"context": j.get("employment_type_code") or ""}))
    return out


def fetch_workable(c):
    data = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{c['board']}")
    out = []
    for j in data.get("jobs", []):
        loc = ", ".join(x for x in [j.get("city"), j.get("country")] if x)
        if j.get("telecommuting"):
            loc += " (Remote)"
        out.append(job(c["name"], j.get("title"), j.get("url") or j.get("shortlink"),
                       loc, j.get("published_on"), "workable",
                       {"context": j.get("employment_type") or ""}))
    return out


def fetch_personio(c):
    import xml.etree.ElementTree as ET
    host = c["board"] if "." in c["board"] else f"{c['board']}.jobs.personio.de"
    text, _ = get_text(f"https://{host}/xml")
    root = ET.fromstring(text)
    out = []
    for p in root.iter("position"):
        pid = p.findtext("id")
        out.append(job(c["name"], p.findtext("name"), f"https://{host}/job/{pid}",
                       p.findtext("office") or "", p.findtext("createdAt"), "personio",
                       {"context": (p.findtext("employmentType") or "") + " " +
                                   (p.findtext("seniority") or "")}))
    return out


def fetch_workday(c):
    """c['board'] = full Workday site URL, e.g. https://nxp.wd3.myworkdayjobs.com/careers"""
    u = urlparse(c["board"])
    host = u.netloc
    tenant = host.split(".")[0]
    parts = [p for p in u.path.split("/") if p]
    parts = [p for p in parts if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", p)]  # drop en-US
    site = parts[0]
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    seen, out = set(), []
    for q in c.get("queries") or [""]:
        offset = 0
        while offset < 200:
            r = session.post(api, json={"appliedFacets": {}, "limit": 20,
                                        "offset": offset, "searchText": q},
                             headers={"Content-Type": "application/json",
                                      "Accept": "application/json"}, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
            posts = data.get("jobPostings", [])
            for j in posts:
                path = j.get("externalPath", "")
                if path in seen:
                    continue
                seen.add(path)
                out.append(job(c["name"], j.get("title"), f"https://{host}/{site}{path}",
                               j.get("locationsText", ""), j.get("postedOn"), "workday"))
            offset += 20
            if not posts or offset >= data.get("total", 0):
                break
    return out


def fetch_adzuna(c):
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        raise SkipSource("no ADZUNA_APP_ID / ADZUNA_APP_KEY secret set (optional)")
    out, seen = [], set()
    for q in c.get("queries", []):
        data = get_json(f"https://api.adzuna.com/v1/api/jobs/{c.get('country', 'nl')}/search/1",
                        params={"app_id": app_id, "app_key": app_key,
                                "results_per_page": 50, "what": q,
                                "max_days_old": c.get("max_days_old", 30),
                                "sort_by": "date", "content-type": "application/json"})
        for j in data.get("results", []):
            if j.get("id") in seen:
                continue
            seen.add(j.get("id"))
            comp = (j.get("company") or {}).get("display_name") or "Unknown"
            salary = ""
            if j.get("salary_min"):
                salary = f"€{int(j['salary_min']):,}"
                if j.get("salary_max") and j["salary_max"] != j["salary_min"]:
                    salary += f"–€{int(j['salary_max']):,}"
            rec = job(comp, j.get("title"), j.get("redirect_url"),
                      (j.get("location") or {}).get("display_name", "") + ", Netherlands",
                      j.get("created"), "adzuna",
                      {"context": (j.get("description") or "")[:400]})
            rec["salary"] = salary
            rec["via"] = "Adzuna"
            out.append(rec)
    return out


ANCHOR_RE = re.compile(r"<a\b[^>]*?href\s*=\s*([\"'])(.*?)\1[^>]*>(.*?)</a>", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")


def _strip(s):
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", s))).strip()


def fetch_html(c, page_html=None, final_url=None):
    """Plain careers page: every link whose URL matches `link_pattern` is a job.
    The text right after the link is kept as context (often holds the location)."""
    url = c["url"]
    if page_html is None:
        page_html, final_url = get_text(url)
    pattern = re.compile(c.get("link_pattern") or
                         r"(job|vacanc|vacature|career|position|opening|stage|intern)", re.I)
    exclude = re.compile(c.get("exclude_pattern") or
                         r"(#|mailto:|javascript:|/(search|filter|category|categories|tag|page)/?(\?|$)|linkedin\.com|facebook\.com|twitter\.com|x\.com/|instagram\.com|youtube\.com)", re.I)
    out, seen = [], set()
    for m in ANCHOR_RE.finditer(page_html):
        href, inner = m.group(2), m.group(3)
        full = urljoin(final_url or url, html.unescape(href))
        if not pattern.search(full) or exclude.search(full):
            continue
        if full.rstrip("/") == (final_url or url).rstrip("/"):
            continue
        title = _strip(inner)
        if len(title) < 6 or len(title) > 160:
            continue
        if re.fullmatch(r"(?i)(apply|apply now|read more|more|view|details|lees meer|bekijk|"
                        r"solliciteer|all jobs|vacancies|careers|jobs|vacatures|see all.*|view all.*)",
                        title):
            continue
        if full in seen:
            continue
        seen.add(full)
        ctx = _strip(page_html[m.end(): m.end() + 900])[:300]
        out.append(job(c["name"], title, full, "", None, "page", {"context": ctx}))
    return out


ATS_PATTERNS = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=|v1/boards/)?([A-Za-z0-9_-]+)")),
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_board/js\?for=([A-Za-z0-9_-]+)")),
    ("lever_eu", re.compile(r"jobs\.eu\.lever\.co/([A-Za-z0-9_.-]+)")),
    ("lever", re.compile(r"jobs\.lever\.co/([A-Za-z0-9_.-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")),
    ("smartrecruiters", re.compile(r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_-]+)")),
    ("recruitee", re.compile(r"https?://([a-z0-9-]+)\.recruitee\.com")),
    ("workable", re.compile(r"apply\.workable\.com/([a-z0-9_-]+)")),
    ("personio", re.compile(r"([a-z0-9-]+\.jobs\.personio\.(?:de|com))")),
    ("workday", re.compile(r"(https://[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?[A-Za-z0-9_-]+)")),
]
BAD_BOARDS = {"embed", "v1", "js", "api", "jobs", "job_board", "www", "careers", "app"}
FETCHERS_BY_ATS = {}


def detect_ats(page_html):
    for name, rx in ATS_PATTERNS:
        for m in rx.finditer(page_html):
            board = m.group(1)
            if board.lower() in BAD_BOARDS:
                continue
            return name, board
    return None, None


CAREER_LINK_RE = re.compile(r"(career|careers|jobs|vacanc|vacature|werken-bij|werkenbij|join-us|join|work-with-us|karriere)", re.I)


def fetch_auto(c):
    """Find the careers page from a homepage (if needed), detect the job system,
    and use its API. Falls back to reading the careers page itself."""
    url = c.get("url")
    if not url:
        home_html, home_url = get_text(c["homepage"])
        kind, board = detect_ats(home_html)
        if kind:
            return FETCHERS_BY_ATS[kind]({**c, "board": board}), f"{kind}:{board}"
        cands = []
        for m in ANCHOR_RE.finditer(home_html):
            full = urljoin(home_url, html.unescape(m.group(2)))
            if CAREER_LINK_RE.search(full) or CAREER_LINK_RE.search(_strip(m.group(3))):
                if urlparse(full).scheme.startswith("http"):
                    cands.append(full)
        if not cands:
            raise SkipSource("no careers link found on homepage; set `url:` in companies.yaml")
        # prefer the shortest, most 'careers'-looking link
        cands.sort(key=lambda u: (not re.search(r"career|vacanc|vacature|jobs", u, re.I), len(u)))
        url = cands[0]
    page_html, final_url = get_text(url)
    kind, board = detect_ats(page_html + " " + final_url)
    if kind:
        return FETCHERS_BY_ATS[kind]({**c, "board": board}), f"{kind}:{board}"
    return fetch_html({**c, "url": url}, page_html, final_url), f"page:{url}"


class SkipSource(Exception):
    pass


FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "smartrecruiters": fetch_smartrecruiters,
    "recruitee": fetch_recruitee,
    "workable": fetch_workable,
    "personio": fetch_personio,
    "workday": fetch_workday,
    "adzuna": fetch_adzuna,
    "html": fetch_html,
}
FETCHERS_BY_ATS.update({k: v for k, v in FETCHERS.items() if k not in ("adzuna", "html")})
FETCHERS_BY_ATS["lever_eu"] = lambda c: fetch_lever({**c, "region": "eu"})


def _as_list(x):
    return x if isinstance(x, list) else [x]


# --------------------------------------------------------------------------- #
# Filtering
# --------------------------------------------------------------------------- #
def compile_words(words):
    words = [w for w in words if w]
    if not words:
        return None
    return re.compile(r"(?<![a-z0-9])(" + "|".join(words) + r")(?![a-z0-9])", re.I)


class Filters:
    def __init__(self, f):
        self.location = compile_words(f["location_words"])
        self.remote = compile_words(f.get("remote_words", []))
        self.remote_ok = compile_words(f.get("remote_ok_words", []))
        self.junior = compile_words(f["junior_words"])
        self.senior = compile_words(f["senior_words"])
        self.domain = compile_words(f["domain_words"])
        self.block = compile_words(f.get("block_words", []))
        self.nontech = compile_words(f.get("nontech_words", []))
        self.include_neutral = f.get("include_neutral_titles", True)

    def location_ok(self, j, cfg):
        text = f"{j['location']} {j['title']} {j['context']}"
        if self.location.search(text):
            return True
        if not j["location"] and cfg.get("assume_netherlands"):
            return True
        # Workday says "3 Locations" without naming them; the search already
        # targeted NL, so keep it and let the posting tell
        if re.fullmatch(r"(?i)\d+ locations", j["location"]) and j["source"] == "workday":
            return True
        # remote roles count when the posting says they're open to people in NL/Europe
        if self.remote and self.remote.search(text) and self.remote_ok and self.remote_ok.search(text):
            return True
        return False

    def level(self, j):
        t = j["title"]
        ctx = j["context"]
        if self.block and self.block.search(f"{t} {ctx}"):
            return None
        if self.senior.search(t):
            return None
        if self.nontech and self.nontech.search(t):
            return None
        if self.junior.search(t) or self.junior.search(ctx[:120]):
            return "junior"
        return "open-level"

    def check(self, j, cfg):
        """Return (ok, tags)."""
        if not cfg.get("skip_location_filter") and not self.location_ok(j, cfg):
            return False, []
        lvl = self.level(j)
        if lvl is None:
            return False, []
        domain_hit = bool(self.domain.search(j["title"]))
        need_domain = cfg.get("require_domain", True)
        if need_domain and not domain_hit:
            # e.g. a "Junior Sales Rep" at a big company: skip
            return False, []
        crypto_title = bool(re.search(r"(?i)crypt|quantum|\bpqc\b|lattice|\bpki\b", j["title"]))
        if lvl == "open-level" and not self.include_neutral:
            return False, []
        if lvl == "open-level" and cfg.get("junior_only") and not crypto_title:
            return False, []
        tags = [lvl]
        if re.search(r"(?i)intern|stage|stagiair|afstudeer|thesis|graduat|werkstudent|working student", j["title"]):
            tags.append("internship")
        if re.search(r"(?i)\bph\.?d\b|promovend|doctoral", j["title"]):
            tags.append("phd")
        if re.search(r"(?i)crypt|\bpqc\b|lattice|\bpki\b|post-quantum", j["title"]):
            tags.append("crypto")
        if re.search(r"(?i)quantum|qubit", j["title"]):
            tags.append("quantum")
        return True, tags


# --------------------------------------------------------------------------- #
# Discord
# --------------------------------------------------------------------------- #
CATEGORY_COLORS = {"pqc": 0x7C3AED, "sponsor": 0x2563EB, "security": 0x059669,
                   "bigtech": 0xEA580C, "academic": 0xB45309, "quantum": 0xDB2777, "aggregator": 0x64748B}


def discord_post(webhook, payload):
    for attempt in range(5):
        r = requests.post(webhook, json=payload, timeout=TIMEOUT)
        if r.status_code == 429:
            time.sleep(float(r.json().get("retry_after", 2)) + 0.5)
            continue
        r.raise_for_status()
        time.sleep(0.6)
        return
    log("Discord: gave up after rate limits")


def notify(webhook, jobs, site_url):
    if not webhook:
        log("DISCORD_WEBHOOK_URL not set: skipping Discord, would have posted", len(jobs))
        return
    embeds = []
    for j in jobs:
        fields = []
        if j["location"]:
            fields.append({"name": "Location", "value": j["location"][:200], "inline": True})
        if j.get("salary"):
            fields.append({"name": "Salary", "value": j["salary"], "inline": True})
        fields.append({"name": "Type", "value": ", ".join(j["tags"]) or "-", "inline": True})
        embeds.append({
            "title": j["title"][:250],
            "url": j["url"],
            "author": {"name": j["company"] + (f"  ·  via {j['via']}" if j.get("via") else "")},
            "color": CATEGORY_COLORS.get(j["category"], 0x334155),
            "fields": fields,
            "footer": {"text": "PQC job tracker"},
            "timestamp": j["first_seen"],
        })
    for i in range(0, len(embeds), 10):
        chunk = embeds[i:i + 10]
        content = None
        if i == 0:
            n = len(jobs)
            content = f"🔐 **{n} new posting{'s' if n != 1 else ''}**" + (f" · all jobs: {site_url}" if site_url else "")
        discord_post(webhook, {"content": content, "embeds": chunk,
                               "allowed_mentions": {"parse": []}})


def discord_text(webhook, text):
    if webhook:
        discord_post(webhook, {"content": text[:1900], "allowed_mentions": {"parse": []}})


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def job_id(j):
    # URL is the stable identity; strip tracking query strings
    u = re.sub(r"[?&](utm_[^&]+|gh_src=[^&]+|source=[^&]+|se=[^&]+|v=[^&]+)", "", j["url"] or "")
    return hashlib.sha1(u.encode()).hexdigest()[:16]


def load_state():
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text())
    return {"seen": {}, "failing": [], "initialized": False}


def run(fetch_override=None):
    cfg = yaml.safe_load(CONFIG_PATH.read_text())
    filters = Filters(cfg["filters"])
    state = load_state()
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    site_url = os.environ.get("SITE_URL", cfg.get("site_url", "")).strip()
    first_run = not state.get("initialized")

    matched, health = [], []
    for c in cfg["companies"]:
        if c.get("enabled") is False:
            continue
        kind = c.get("type", "auto")
        t0 = time.time()
        try:
            if fetch_override:
                jobs, how = fetch_override(c), kind
            elif kind == "auto":
                jobs, how = fetch_auto(c)
            else:
                jobs, how = FETCHERS[kind](c), kind
            keep = []
            for j in jobs:
                if not j["url"] or not j["title"]:
                    continue
                ok, tags = filters.check(j, c)
                if ok:
                    j["tags"] = tags
                    j["category"] = c.get("category", "other")
                    if kind == "adzuna":
                        j["category"] = "aggregator"
                    keep.append(j)
            matched.extend(keep)
            health.append({"name": c["name"], "status": "ok", "via": how,
                           "total": len(jobs), "matched": len(keep),
                           "secs": round(time.time() - t0, 1)})
            log(f"✓ {c['name']:<28} {how:<40} {len(jobs):>4} jobs, {len(keep):>3} match")
        except SkipSource as e:
            health.append({"name": c["name"], "status": "skipped", "error": str(e)})
            log(f"- {c['name']:<28} skipped: {e}")
        except Exception as e:  # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"[:300]
            health.append({"name": c["name"], "status": "error", "error": msg})
            log(f"✗ {c['name']:<28} {msg}")
            if os.environ.get("DEBUG"):
                traceback.print_exc()

    # de-duplicate (same posting through two sources)
    uniq = {}
    for j in matched:
        uniq.setdefault(job_id(j), j)

    ts = now_iso()
    new = []
    for jid, j in uniq.items():
        prev = state["seen"].get(jid)
        if prev:
            j["first_seen"] = prev["first_seen"]
        else:
            j["first_seen"] = ts
            new.append(j)
        state["seen"][jid] = {"first_seen": j["first_seen"], "last_seen": ts,
                              "title": j["title"], "company": j["company"]}

    # forget jobs not seen for 60 days
    cutoff = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    state["seen"] = {k: v for k, v in state["seen"].items() if v["last_seen"] >= cutoff}

    # ---- Discord ----
    new.sort(key=lambda j: (j["category"] == "aggregator", j["company"].lower()))
    if first_run:
        discord_text(webhook,
                     f"✅ **PQC job tracker is live.** Watching {len(cfg['companies'])} sources; "
                     f"{len(uniq)} matching roles are open right now"
                     + (f". See them all: {site_url}" if site_url else ".")
                     + "\nFrom now on you'll get a message here whenever a new one appears.")
        if cfg.get("post_existing_on_first_run"):
            notify(webhook, new, site_url)
    elif new:
        notify(webhook, new, site_url)

    failing_now = sorted(h["name"] for h in health if h["status"] == "error")
    newly_broken = [n for n in failing_now if n not in state.get("failing", [])]
    if newly_broken and not first_run:
        discord_text(webhook, "⚠️ These sources stopped working (they may have changed job site): "
                     + ", ".join(newly_broken) + ". Check the Actions log or the site's status section.")
    state["failing"] = failing_now
    state["initialized"] = True

    # ---- website data ----
    jobs_out = sorted(uniq.values(), key=lambda j: j["first_seen"], reverse=True)
    for j in jobs_out:
        j.pop("context", None)
    SITE_JSON.parent.mkdir(parents=True, exist_ok=True)
    SITE_JSON.write_text(json.dumps({
        "updated": ts,
        "jobs": jobs_out,
        "sources": health,
        "categories": cfg.get("category_labels", {}),
    }, indent=1, ensure_ascii=False))

    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=1, ensure_ascii=False))
    log(f"\n{len(uniq)} matching jobs, {len(new)} new, {len(failing_now)} sources failing")
    return uniq, new, health


if __name__ == "__main__":
    run()
