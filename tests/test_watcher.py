"""Offline tests: fake responses in each job system's format -> filters -> Discord + site."""
import json
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import watcher  # noqa: E402


class Resp:
    def __init__(self, payload, status=200, url="https://x"):
        self.payload, self.status_code, self.url = payload, status, url

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload

    @property
    def text(self):
        return self.payload if isinstance(self.payload, str) else json.dumps(self.payload)


GREENHOUSE = {"jobs": [
    {"title": "Cryptography Intern", "absolute_url": "https://gh/1", "location": {"name": "Amsterdam, Netherlands"}, "updated_at": "2026-12-01"},
    {"title": "Senior Cryptographer", "absolute_url": "https://gh/2", "location": {"name": "Amsterdam"}},
    {"title": "Junior Security Engineer", "absolute_url": "https://gh/3", "location": {"name": "Austin, TX"}},
    {"title": "Sales Representative", "absolute_url": "https://gh/4", "location": {"name": "Amsterdam"}},
    {"title": "Software Engineer", "absolute_url": "https://gh/5", "location": {"name": "Remote (within UK, France, Netherlands)"}},
]}
LEVER = [{"text": "Security Analyst", "hostedUrl": "https://lever/1", "createdAt": 1764547200000,
          "categories": {"location": "Utrecht", "commitment": "Full-time"}}]
ASHBY = {"jobs": [
    {"title": "Graduate Cryptography Engineer", "jobUrl": "https://ashby/1", "location": "Remote", "secondaryLocations": [{"location": "Europe"}], "isRemote": True},
    {"title": "Quantum Researcher", "jobUrl": "https://ashby/2", "location": "Remote", "isRemote": True, "secondaryLocations": [{"location": "United States"}]},
]}
SMART = {"totalFound": 1, "content": [{"id": "77", "name": "Junior PKI Consultant",
          "location": {"city": "Eindhoven", "country": "nl"}, "releasedDate": "2026-12-05"}]}
RECRUITEE = {"offers": [
    {"title": "Security Analyst Crypto", "careers_url": "https://rec/1", "city": "Delft", "country": "Netherlands"},
    {"title": "Unpaid Security Internship", "careers_url": "https://rec/2", "city": "Delft", "country": "Netherlands"},
]}
WORKDAY = {"total": 2, "jobPostings": [
    {"title": "Embedded Crypto Software Developer", "externalPath": "/job/Eindhoven/x_R1", "locationsText": "Eindhoven", "postedOn": "Posted Today"},
    {"title": "Security Intern", "externalPath": "/job/x/y_R2", "locationsText": "3 Locations"},
]}
ADZUNA = {"results": [
    {"id": "a1", "title": "Junior Information Security Officer", "company": {"display_name": "ING"},
     "location": {"display_name": "Amsterdam"}, "redirect_url": "https://adz/1", "created": "2026-12-10", "salary_min": 42000, "salary_max": 52000},
    {"id": "a2", "title": "Information Security Officer", "company": {"display_name": "ABN AMRO"},
     "location": {"display_name": "Amsterdam"}, "redirect_url": "https://adz/2"},
]}
PAGE = """<html><body>
<a href="/en/jobs/365704/phd-student-mfx/">PhD student (m/f/x)</a><p>CWI Amsterdam, cryptology</p>
<a href="/en/jobs/366194/postdoc/">Postdoc/researcher (m/f/x)</a>
<a href="/en/jobs/?page=2">Next</a>
<a href="https://linkedin.com/company/x">LinkedIn</a>
</body></html>"""
HOMEPAGE_WITH_ATS = '<a href="https://jobs.lever.co/acme">Careers</a>'


def fake_get(url, **kw):
    if "boards-api.greenhouse.io" in url:
        return Resp(GREENHOUSE)
    if "api.lever.co" in url:
        return Resp(LEVER)
    if "api.ashbyhq.com" in url:
        return Resp(ASHBY)
    if "api.smartrecruiters.com" in url:
        return Resp(SMART)
    if url.endswith("/api/offers/"):
        return Resp(RECRUITEE)
    if "api.adzuna.com" in url:
        return Resp(ADZUNA)
    if "academictransfer" in url:
        return Resp(PAGE, url=url)
    if "acme.example" in url:
        return Resp(HOMEPAGE_WITH_ATS, url=url)
    return Resp({}, 404)


def fake_post(url, **kw):
    return Resp(WORKDAY)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(watcher.session, "get", fake_get)
    monkeypatch.setattr(watcher.session, "post", fake_post)
    monkeypatch.setattr(watcher, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(watcher, "SITE_JSON", tmp_path / "jobs.json")
    monkeypatch.setenv("ADZUNA_APP_ID", "x")
    monkeypatch.setenv("ADZUNA_APP_KEY", "y")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/webhook")
    posts = []

    class DR:
        status_code = 204
        def raise_for_status(self): pass
        def json(self): return {}

    monkeypatch.setattr(watcher.requests, "post", lambda url, json=None, timeout=None: posts.append(json) or DR())
    monkeypatch.setattr(watcher.time, "sleep", lambda s: None)

    real = yaml.safe_load(watcher.CONFIG_PATH.read_text())
    cfg = {**real, "post_existing_on_first_run": False, "companies": [
        {"name": "GH Co", "category": "pqc", "type": "greenhouse", "board": "x", "require_domain": False},
        {"name": "Lever Co", "category": "security", "type": "lever", "board": "x"},
        {"name": "Ashby Co", "category": "pqc", "type": "ashby", "board": "x", "require_domain": False},
        {"name": "SR Co", "category": "sponsor", "type": "smartrecruiters", "board": "x"},
        {"name": "Rec Co", "category": "security", "type": "recruitee", "board": "x", "require_domain": False},
        {"name": "WD Co", "category": "security", "type": "workday", "board": "https://nxp.wd3.myworkdayjobs.com/careers", "queries": ["security"]},
        {"name": "Adzuna NL", "type": "adzuna", "junior_only": True, "queries": ["security"]},
        {"name": "AT", "category": "academic", "type": "html", "url": "https://www.academictransfer.com/en/jobs/?q=c",
         "link_pattern": "/en/jobs/\\d+/", "assume_netherlands": True, "require_domain": False},
        {"name": "Auto Co", "category": "sponsor", "homepage": "https://acme.example"},
        {"name": "Broken Co", "category": "sponsor", "type": "greenhouse", "board": "x"},
    ]}
    cfg_path = tmp_path / "companies.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    monkeypatch.setattr(watcher, "CONFIG_PATH", cfg_path)
    return posts, cfg_path


def titles(uniq):
    return sorted(j["title"] for j in uniq.values())


def test_filters_and_first_run(env, monkeypatch):
    posts, cfg_path = env
    # make "Broken Co" fail
    orig = watcher.FETCHERS["greenhouse"]
    monkeypatch.setitem(watcher.FETCHERS, "greenhouse",
                        lambda c: (_ for _ in ()).throw(RuntimeError("HTTP 404")) if c["name"] == "Broken Co" else orig(c))
    uniq, new, health = watcher.run()
    got = titles(uniq)
    print("\n".join(got))
    # kept
    for t in ["Cryptography Intern",                 # NL + junior
              "Software Engineer",                   # remote incl. Netherlands, specialist co
              "Security Analyst",                    # Utrecht, neutral level, security title
              "Graduate Cryptography Engineer",      # remote Europe
              "Junior PKI Consultant",               # smartrecruiters NL
              "Security Analyst Crypto",             # recruitee Delft
              "Embedded Crypto Software Developer",  # workday Eindhoven
              "Security Intern",                     # workday "3 Locations"
              "Junior Information Security Officer", # adzuna junior
              "PhD student (m/f/x)"]:                # academic page
        assert t in got, t
    # dropped
    for t in ["Senior Cryptographer", "Junior Security Engineer", "Sales Representative",
              "Quantum Researcher", "Unpaid Security Internship", "Information Security Officer",
              "Postdoc/researcher (m/f/x)", "Next", "LinkedIn"]:
        assert t not in got, t
    # auto-detect found the Lever board through the homepage
    auto = next(h for h in health if h["name"] == "Auto Co")
    assert auto["status"] == "ok" and auto["via"] == "lever:acme"
    assert next(h for h in health if h["name"] == "Broken Co")["status"] == "error"
    # first run: one summary message, no flood
    assert len(posts) == 1 and "tracker is live" in posts[0]["content"]
    site = json.loads(watcher.SITE_JSON.read_text())
    assert len(site["jobs"]) == len(uniq) and site["sources"]
    adz = next(j for j in site["jobs"] if j["company"] == "ING")
    assert adz["salary"] == "€42,000–€52,000" and adz["category"] == "aggregator"


def test_only_new_jobs_are_posted(env, monkeypatch):
    posts, _ = env
    watcher.run()
    posts.clear()
    watcher.run()                      # nothing changed
    assert posts == []
    GREENHOUSE["jobs"].append({"title": "Cryptography Thesis Internship", "absolute_url": "https://gh/9",
                               "location": {"name": "Delft, Netherlands"}})
    try:
        uniq, new, _ = watcher.run()
    finally:
        GREENHOUSE["jobs"].pop()
    assert [j["title"] for j in new] == ["Cryptography Thesis Internship"]
    assert len(posts) == 1
    e = posts[0]["embeds"][0]
    assert e["url"] == "https://gh/9" and e["author"]["name"] == "GH Co"
    assert "internship" in [f for f in e["fields"] if f["name"] == "Type"][0]["value"]


def test_many_new_jobs_batched_10_per_message(env, monkeypatch):
    posts, _ = env
    watcher.run()
    posts.clear()
    extra = [{"title": f"Junior Security Engineer {i}", "absolute_url": f"https://gh/n{i}",
              "location": {"name": "Rotterdam"}} for i in range(23)]
    GREENHOUSE["jobs"].extend(extra)
    try:
        watcher.run()
    finally:
        del GREENHOUSE["jobs"][-23:]
    assert [len(p["embeds"]) for p in posts] == [10, 10, 3]
    assert "23 new postings" in posts[0]["content"]


def test_real_config_parses_and_compiles():
    cfg = yaml.safe_load((Path(watcher.__file__).parent / "companies.yaml").read_text())
    f = watcher.Filters(cfg["filters"])
    assert len(cfg["companies"]) > 40
    for c in cfg["companies"]:
        t = c.get("type", "auto")
        assert t == "auto" and (c.get("homepage") or c.get("url")) or t in watcher.FETCHERS, c["name"]
    j = lambda title, loc="Amsterdam": watcher.job("X", title, "https://u", loc)
    assert f.check(j("Werkstudent Cyber Security"), {})[0]
    assert f.check(j("Afstudeeropdracht Cybersecurity (pentesting)"), {})[0]
    assert not f.check(j("Security Engineer II"), {})[0]
    assert not f.check(j("Head of Security"), {})[0]
    assert not f.check(j("Junior Security Engineer", "Berlin, Germany"), {})[0]
    assert f.check(j("Junior Security Engineer", "'s-Hertogenbosch"), {})[0]


def test_ats_detection():
    cases = {
        '<iframe src="https://boards.greenhouse.io/embed/job_board?for=pqshield">': ("greenhouse", "pqshield"),
        '<a href="https://job-boards.greenhouse.io/keyfactorinc/jobs/1">': ("greenhouse", "keyfactorinc"),
        '<a href="https://jobs.ashbyhq.com/zama">': ("ashby", "zama"),
        '<a href="https://careers.smartrecruiters.com/Sectigo">': ("smartrecruiters", "Sectigo"),
        '<a href="https://nxp.wd3.myworkdayjobs.com/en-US/careers/job/x">': ("workday", "https://nxp.wd3.myworkdayjobs.com/en-US/careers"),
        '<a href="https://acme.jobs.personio.de/">': ("personio", "acme.jobs.personio.de"),
        '<a href="https://apply.workable.com/acme/">': ("workable", "acme"),
        '<a href="/about">About</a>': (None, None),
    }
    for page, want in cases.items():
        assert watcher.detect_ats(page) == want, page


def test_workday_url_with_locale(monkeypatch):
    calls = []
    monkeypatch.setattr(watcher.session, "post", lambda url, **kw: calls.append(url) or Resp({"total": 0, "jobPostings": []}))
    watcher.fetch_workday({"name": "N", "board": "https://nxp.wd3.myworkdayjobs.com/en-US/careers"})
    assert calls == ["https://nxp.wd3.myworkdayjobs.com/wday/cxs/nxp/careers/jobs"]


def test_lever_eu_and_quantum_companies(monkeypatch):
    urls = []
    monkeypatch.setattr(watcher.session, "get", lambda url, **kw: urls.append(url) or Resp(RECRUITEE if "offers" in url else LEVER))
    assert watcher.detect_ats('<a href="https://jobs.eu.lever.co/quantinuum/abc">') == ("lever_eu", "quantinuum")
    watcher.FETCHERS_BY_ATS["lever_eu"]({"name": "Q", "board": "quantinuum"})
    watcher.fetch_lever({"name": "Q", "board": "q-ctrl"})
    watcher.fetch_recruitee({"name": "Qblox", "board": "https://careers.qblox.com"})
    assert urls == ["https://api.eu.lever.co/v0/postings/quantinuum?mode=json",
                    "https://api.lever.co/v0/postings/q-ctrl?mode=json",
                    "https://careers.qblox.com/api/offers/"]
    cfg = yaml.safe_load((Path(watcher.__file__).parent / "companies.yaml").read_text())
    f = watcher.Filters(cfg["filters"])
    j = lambda title, loc="Delft, Zuid-Holland, Netherlands": watcher.job("Qblox", title, "https://u", loc)
    qb = {"require_domain": False}
    assert f.check(j("Junior Quantum Application Engineer"), qb) == (True, ["junior", "quantum"])
    assert f.check(j("FPGA Design Engineer"), qb)[0]                     # neutral technical role in Delft
    assert not f.check(j("(Senior) Quantum Success Engineer"), qb)[0]
    assert not f.check(j("Head of Accounting"), qb)[0]
    assert not f.check(j("HR Operations Specialist"), qb)[0]
    assert not f.check(j("Electronics Engineer", "Sydney"), qb)[0]       # Q-CTRL Sydney
    esa = {"require_domain": False, "junior_only": True, "assume_netherlands": True}
    assert f.check(watcher.job("ESA", "ESA Graduate Trainee in Optical Space Network Applications", "https://u", ""), esa)[0]
