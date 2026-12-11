# PQC, quantum & security job tracker (Netherlands)

Every 3 hours this checks ~50 companies and job boards for **junior roles, paid
internships and paid PhD posts in post-quantum cryptography and information
security in the Netherlands**. It then:

* sends each **new** posting to your Discord channel (title, company, location,
  type, salary if known, with a link to the official posting), and
* updates a **website** listing every open match. You can search and filter it,
  and clicking a job opens the official posting.

It runs free on GitHub. You don't need a server and your computer doesn't need to be on.

**What it watches (67 sources):** PQC specialists (PQShield, SandboxAQ, Zama, CryptoNext…),
all 27 sponsors of the PKI Consortium **PQC Conference Amsterdam (1–3 Dec 2026)**
(IBM, Keyfactor, Cryptomathic, DigiCert, Entrust, Utimaco, Sectigo…), Dutch
security firms (NXP, Thales, Fox-IT, Riscure, Eye Security, Northwave, Orange
Cyberdefense, Computest, Brightsight, TNO…), quantum companies (Qblox, QuantWare,
Q-CTRL, Quantinuum, Xanadu, Qolab, QpiAI, Classiq, Applied Quantum, Quantum Security
Defence, IQC Waterloo), the Quantum Delta NL and Quantum Jobs List boards, ESA Graduate
Trainee posts at ESTEC Noordwijk, Signify, Cloudflare and Adyen, AcademicTransfer
(Dutch PhD posts are salaried jobs), and optionally the Adzuna job board, which
also catches banks, consultancies and big tech.

---

## Setup (about 15 minutes)

### 1. Make a Discord webhook
In your Discord server: **Server Settings → Integrations → Webhooks → New Webhook**.
Pick the channel (e.g. `#jobs`), then click **Copy Webhook URL**. Keep it private,
because anyone with this URL can post in that channel.

### 2. Put this folder on GitHub
1. On github.com click **New repository**. Name it `pqc-job-tracker` and
   choose **Public**, which gives you the free website. A private repo needs GitHub Pro
   for the website; Pro is free for students through the
   [GitHub Student Developer Pack](https://education.github.com/pack).
2. Upload the files. The easiest way is **GitHub Desktop** or, in a terminal:
   ```bash
   cd pqc-job-tracker
   git init && git add . && git commit -m "Job tracker"
   git branch -M main
   git remote add origin https://github.com/YOUR-USERNAME/pqc-job-tracker.git
   git push -u origin main
   ```
   You can also drag the files onto the repo page ("uploading an existing file").
   macOS hides the `.github` folder, though, so afterwards check that
   `.github/workflows/watch.yml` is in the repo. If it's missing, use
   **Add file → Create new file**, type that path as the name, and paste the
   file's contents.

### 3. Add the webhook as a secret and run it once
1. In the repo: **Settings → Secrets and variables → Actions → New repository secret**.
   Name: `DISCORD_WEBHOOK_URL`, value: the URL from step 1.
2. Go to the **Actions** tab. If asked, click "I understand… enable workflows".
3. Click **Check for new jobs → Run workflow**. After about 2 minutes, Discord gets a
   "✅ PQC job tracker is live" message saying how many roles are open right now.
   From then on you'll get a message for each new posting.

### 4. Turn on the website
**Settings → Pages → Build and deployment → Source: Deploy from a branch →
Branch: `main`, folder: `/docs` → Save.** About a minute later it's live at
`https://YOUR-USERNAME.github.io/pqc-job-tracker/`. Discord messages link to it
automatically.

### 5. (Optional, recommended) Add the Adzuna job board
Adzuna aggregates most Dutch job sites, so it catches roles at ING, ABN AMRO,
Rabobank, Deloitte, KPMG, Google, Microsoft and many companies not listed here.
Register for free at <https://developer.adzuna.com>, then add two more secrets:
`ADZUNA_APP_ID` and `ADZUNA_APP_KEY`.

---

## Changing what it watches
Edit **`companies.yaml`** on GitHub with the pencil icon. Saving it triggers a
run straight away.

* **Add a company:** add a line like
  `- {name: Acme Crypto, category: security, homepage: "https://acme.example"}`.
  The tracker finds the careers page and works out which job system it uses
  (Greenhouse, Lever, Ashby, Workday, SmartRecruiters, Recruitee, Workable or
  Personio). If it can't, it reads the careers page directly.
* **Too many messages?** Set `include_neutral_titles: false` so only titles saying
  junior, intern, graduate, trainee or similar are kept, or delete `remote_ok_words`
  so fully-remote EU roles are skipped.
* **Too few?** Remove words from `senior_words` (e.g. `ii`), or set
  `require_domain: false` on a company to get all its non-senior, technical
  roles in the Netherlands.
* **Want all current openings in Discord once?** Before the first run, set
  `post_existing_on_first_run: true`.

### How a job gets through the filters
1. **Netherlands:** a Dutch city or "Netherlands" appears in the location, or the
   job is remote and open to Europe or the EU.
2. **Level:** titles containing senior/lead/principal/manager/director/architect,
   postdoc, "II"/"III" and so on are dropped. Junior/intern/graduate/trainee/stage/
   afstudeer/werkstudent/PhD titles are tagged *junior*. Titles with no level
   word are kept unless the company has `junior_only: true`.
3. **Field:** at big companies, the title must mention security, crypto, cyber,
   PKI, quantum, privacy, pentest, SOC, mathematics and similar words.
   Non-technical roles (sales, marketing, HR, finance…) are always skipped.
4. **Paid:** postings that say unpaid, volunteer or onbetaald are dropped. Pay
   usually isn't listed in postings, so check it yourself. Dutch internships
   normally come with a *stagevergoeding*.

## When something breaks
Companies sometimes switch job sites. The website's **Source status** section
(at the bottom) shows each source as ok, error or skipped, with its job counts.
Discord also gets a ⚠️ message when a source starts failing. To fix one, open the
company's careers page, copy the URL, and set it as `url:` for that company.
To debug a source, re-run the workflow and read the log in the **Actions** tab.

If the "Save results" step fails with a permission error, go to **Settings →
Actions → General → Workflow permissions** and choose **Read and write**.

## Run it on your own computer
```bash
pip install -r requirements.txt
DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..." python watcher.py
python -m http.server -d docs   # website at http://localhost:8000
```
Tests (offline): `pip install pytest && python -m pytest tests`.
