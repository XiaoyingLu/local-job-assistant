# Local AI Job Assistant

Local-first resume tailoring MVP: Streamlit + FastAPI + Ollama + SQLite.

## Prerequisites
- Python 3.11+
- Ollama installed and running
- A local model pulled in Ollama

```bash
ollama pull qwen3:latest    # job analysis and profile pre-fill (OLLAMA_MODEL)
ollama pull gemma4:latest   # resume drafts and cover letters (OLLAMA_TAILOR_MODEL)
ollama pull granite4.1-guardian:8b-q4_K_M   # judge (OLLAMA_JUDGE_MODEL)
ollama serve
```
The judge needs Ollama 0.12.11 or later. You can skip it: drafts still work, but are marked "not fully checked" (see [Judge](#judge)).

`.env.example` uses these. To use a single model for analysis and drafting, set `OLLAMA_MODEL` and leave `OLLAMA_TAILOR_MODEL` empty.

## Install and run
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```
After updating from an earlier version, run `pip install -r requirements.txt` again: the pages now need Streamlit 1.69 or later.

In a second terminal:
```bash
streamlit run frontend/streamlit_app.py
```

## MVP features
- Import PDF, DOCX or TXT resume, including scanned PDFs (OCR with Tesseract, optional)
- Store resume and job descriptions locally in SQLite
- Keep a status, dates, notes and a link with each job, and see which follow-ups are due
- Keep each job's analysis, resume draft and letter, with your edits and choices, also after a refresh or restart
- Keep the exact resume and letter you sent with each job
- Maintain a structured experience knowledge base with project, role, dates, skills, evidence notes and verification status
- Watch the job boards of companies on Greenhouse, Lever and Ashby, and list their open postings (see [Finding postings](#finding-postings))
- Save searches for remote jobs on [Himalayas](https://himalayas.app), by words and country, and list what they find with the postings above (see [Searching for remote jobs](#searching-for-remote-jobs))
- Fill in a job from the link of its posting on Greenhouse, Lever, Ashby or Teamtailor (see [Importing a posting](#importing-a-posting))
- Create, edit and delete experience records from Streamlit
- Analyze job requirements with Ollama
- Generate resume suggestions using the master resume and experience evidence
- Trace each suggested bullet to the experience records it cites, and flag claims that cannot be traced (see below)
- Optionally send only the most relevant verified records, ranked with a local embedding model
- Review suggested summary and bullets in Streamlit: keep or drop each bullet and edit its wording
- Store your contact details, education and work history (positions) once, or pre-fill them from the imported resume
- Export the reviewed draft as a single-column, ATS-safe DOCX in one of three templates, with each bullet placed under the position it belongs to
- Draft a cover letter from the same sources, checked the same way, and export it as DOCX
- Save your reason for changing role once per kind of role and add it to letters word for word

## Experience API
- `GET /experience` — list evidence records
- `GET /experience/{id}` — get one evidence record
- `POST /experience` — create an evidence record
- `PUT /experience/{id}` — update an evidence record
- `DELETE /experience/{id}` — delete an evidence record

## Jobs API
- `POST /jobs` / `GET /jobs` — save and list job descriptions; `link` and `location` are optional
- `POST /jobs/import` — read a posting from its link; saves nothing (see [Importing a posting](#importing-a-posting))
- `GET /jobs/{id}` — get one job, including its description
- `PATCH /jobs/{id}` — change the kind of role or the details of the application, for example `{"status": "applied"}` (see [Applications](#applications))
- `DELETE /jobs/{id}` — delete a job with its saved work and sent files
- `GET /jobs/{id}/saved-work`, `PUT /jobs/{id}/draft` and `PUT /jobs/{id}/cover-letter` — the job's analysis, draft and letter (see [Saved work](#saved-work))
- `POST /jobs/{id}/sent-files` / `GET /jobs/{id}/sent-files` — keep a file as sent, and list the kept ones (see [Sent files](#sent-files))
- `POST /jobs/{id}/analyze` — summarize the role and make the checklist with Ollama (see [Checklist](#checklist))
- `PUT /jobs/{id}/marks` — save your answer to one requirement of the checklist
- `POST /jobs/{id}/tailor` — generate a tailored draft from verified evidence
- `POST /jobs/{id}/judge` — ask the judge model about a draft's sentences (see [Judge](#judge))
- `POST /jobs/{id}/explain` — ask why the judge may have flagged one sentence (see [Judge](#judge))
- `GET /jobs/{id}/headline` / `PUT /jobs/{id}/headline` — the headline approved for this job (see [Headline focus and left-out lines](#headline-focus-and-left-out-lines))
- `POST /jobs/{id}/revise` — change one sentence of a draft or letter (see [Reviewing a draft in the side panel](#reviewing-a-draft-in-the-side-panel))
- `POST /jobs/{id}/export` — build a DOCX from reviewed content (see below)

### Finding postings
In the "Find jobs" tab, add a company with the link of its job board on Greenhouse, Lever or Ashby, or of any posting on that board. A company's own page cannot be watched, even if it shows such a board. Greenhouse gives the company's name; on the other sites it is guessed from the link, and you can change it.

"Check for new postings" reads the boards of all companies on your watchlist, one after the other, then runs your [saved searches](#searching-for-remote-jobs), and lists the open postings you have not decided on. Postings first seen in a company's latest successful check are marked new, except on its first check, and come first; then the latest date. No model is involved, and the order says nothing about how well a posting suits you.

If a board cannot be read, the other companies are still checked. The postings of the last good check stay, with its time and the reason. Removing a company deletes its postings and your "Not interested" decisions about them from the app; saved jobs stay.

A posting stays listed until you decide on it or it is taken down:

- **Review and save** reads the full posting and fills in the form in the "Job description" tab, as an [import](#importing-a-posting) does. Nothing is saved until you save it there. If the site does not give the company's name, the one on your watchlist is used.
- **Not interested** hides the posting for good, also if it closes and reopens. You can undo it under "Not interested" below the list. The same job posted again under a new id is a new posting.

A posting you saved as a job is left out, however the job's link is written. If you delete that job, the posting is listed again while it is open.

Under "Filters" you can hide postings by words in the title and by place, for all companies at once. The filters on titles also apply to what your searches find; the filter on places does not, since a search has its own country.

| Filter | A posting passes if |
|---|---|
| Title includes | its title has at least one of the words or phrases |
| Title excludes | its title has none of them |
| Places | at least one of its places has one of the words or phrases, or the site gives no place |
| Remote also counts | (option for "Places") it is remote, whatever its place |

An empty filter hides nothing. Whole words are compared, ignoring case: "intern" does not find "Internal", and "C" does not find "C++". Accents count: "Zurich" does not find "Zürich". A change takes effect at once and only hides postings. The page shows how many are hidden, and you can look at them.

**When the app contacts the companies' job sites.** Only when you add a company, which reads its board once, press "Check for new postings", which reads the boards of all companies, or press "Review and save", which imports that one posting. The addresses are those of [Importing a posting](#importing-a-posting), and a request for a board names only the board. It sends nothing about you: not your watchlist, filters, decisions, resume, profile, saved jobs, cookies or passwords. As with any website, the site sees your internet address.

- `GET /watchlist` / `POST /watchlist` with `{"link": "..."}` — list the companies, or add one. Adding returns 400 for an unsupported link, 404 for a missing board, 409 for one already watched, and 502 for a site that could not be reached or understood
- `PATCH /watchlist/{id}` with `{"name": "..."}` / `DELETE /watchlist/{id}` — rename or remove a company
- `POST /watchlist/{id}/check` — read one company's board. If that fails, the answer is still 200, with the reason in `problem`
- `GET /found-postings` — the open postings of all companies and saved searches that you have not decided on, in the order of the page. `source` names the site, and `hidden` tells whether your filters hide the posting
- `PUT /found-postings/{id}/not-interested` / `DELETE /found-postings/{id}/not-interested` — hide a posting, or undo that
- `GET /not-interested` — the hidden postings, the latest decision first, with `open` false for closed ones
- `GET /posting-filters` / `PATCH /posting-filters` with any of `title_includes`, `title_excludes`, `places` (lists of words or phrases) and `remote_counts` — read or change the filters

The safety rules of an import apply (`backend/app/job_sites.py`, `backend/app/boards.py`). In addition:

- Lever is read in pages of 50 postings, since its list includes the descriptions. Each page repeats the last posting of the one before, so that a change of the board in between is noticed; the board is then read again from the start, once. A board of more than 1,960 postings is refused, not cut off. All pages together, also of a second read, may take 90 seconds.
- Descriptions are not stored. Kept for each posting: its id, title, places, whether it is remote, its date and when the app first saw it, also after it closes, so that a posting that reopens is not marked new.
- "Remote" means that the site marks the posting as remote or one of its places says so. It says nothing about the country. Hybrid postings do not count, although Ashby marks many of them as remote too.

### Searching for remote jobs
In the "Find jobs" tab, save a search with the words of a job title and the country you live in, by its English name. It looks for remote jobs open to applicants in that country on [Himalayas](https://himalayas.app), a job site for remote work, and what it finds joins the list of [found postings](#finding-postings), with the same "New" marks, order and "Not interested". Each posting names Himalayas as its source and links to its page there.

- **Results.** The app reads at most five pages of 20 results, in the site's own order of relevance, without roles for training AI. Other wordings of a job are searches of their own.
- **Titles.** Only postings with every word of the search in the title are listed: whole words, in any order, ignoring case and a final "s", so "solutions engineer" also finds "Solution Engineer". The page shows how many results were left out for this. An option of the search lists those too.
- **Worldwide.** Jobs open worldwide are included unless you switch that off.
- **When a posting leaves the list:** when you mark it "Not interested", at its expiry date, or when a run that read all results no longer has it. If the site counts more results than were read, a posting that is missing may just rank lower, so it stays.
- **Review and save** reads the posting again and fills in the form in the "Job description" tab, as for a posting of a board. The countries become the location, and the link is the one Himalayas gives. Nothing is saved until you save it there. A posting that has closed leaves the list, with a message; one that cannot be read stays. A posting you saved is left out until you delete the job.
- **Doubles.** A posting is left out while a board on your watchlist has an open one of the same company and title, whatever you decided on that one. They are compared without case, punctuation and forms such as "Ltd", and the company by its name on your watchlist. If the board's posting closes or you stop watching the company, the other one is listed again while it is open. Filters do not change this: if the filter on places hides the board's posting, you find it among the hidden ones.
- **Changing a search** runs it again and forgets the postings that only it found. "Save and run" without a change just runs it. **A paused search** is not run, and its postings are not listed until you resume it. Your "Not interested" decisions stay when you change or remove a search.

If a search fails, for example because Himalayas has had too many requests, the others still run, and its earlier postings stay, with the reason.

**What is sent, and when.** Only when you save or change a search, which runs that one, or press "Check for new postings", which runs all that are not paused. The app then asks `himalayas.app` for up to five pages. "Review and save" asks it for that one posting. A search sends the words, the country and whether jobs open worldwide count, as you wrote them, so do not put anything private in a search. The app never sends your resume, profile, saved jobs, filters or decisions, and no cookies or passwords. As with any website, the site sees your internet address.

- `GET /searches` / `POST /searches` with `{"words": "...", "country": "..."}` and, if you like, `worldwide` (true by default) and `all_titles` (false by default) — list the searches, or save one and run it. If the run fails, the search is saved all the same, with the reason in `problem`
- `PATCH /searches/{id}` with any of these fields or `paused` / `DELETE /searches/{id}` — change or remove a search. Giving any of these fields runs it, also without a change, unless it is paused
- `POST /searches/{id}/check` — run one search. If that fails, the answer is still 200, with the reason in `problem`; 409 if it is paused
- `POST /found-postings/{id}/review` — read a posting found by a search (its id starts with "s") again and return the fields of [an import](#importing-a-posting). Saves no job. 410 for a posting that has closed, which then leaves the list; 429 for too many requests; 502 if it cannot be read

The safety rules of an import apply here too (`backend/app/himalayas.py`): one fixed host, no redirects, and limits on time (90 seconds for all pages) and size. Links are only used if they are https addresses on himalayas.app, and a posting is only read again if its id is exactly the address of a posting there. Descriptions are not stored.

### Importing a posting
In the "Job description" tab, paste the link of one posting on Greenhouse, Lever, Ashby or Teamtailor and press "Import posting". The title, company, location, link and description are filled into the form. Review them, choose the kind of role, which is never guessed, and save. For every other site, including a company page that embeds one of these boards, paste the text (see [Pasting a posting](#pasting-a-posting)). Teamtailor links must be on `teamtailor.com`; many companies show the same page under an address of their own, which is not recognised. From Teamtailor, the salary is added as the last line of the description, and the location says whether the job is remote.

**When the app contacts these sites.** For an import, only when you press that button or "Review and save" for a posting of a board in the "Find jobs" tab, and only the site the link belongs to: `boards-api.greenhouse.io`, `api.lever.co`, `api.eu.lever.co`, `api.ashbyhq.com` or the company's page on `teamtailor.com`. These imports, the boards of your watchlist (see [Finding postings](#finding-postings)) and your [saved searches](#searching-for-remote-jobs) are the app's only requests to the internet, apart from those to Ollama if you run it on another machine. The request names the board and, except for Ashby, the posting. It sends nothing about you: no resume, profile, saved job, cookie or password, and not the tracking codes in the link you pasted. As with any website, the site sees your internet address.

`POST /jobs/import` with `{"link": "..."}` returns the fields of `POST /jobs` other than the kind of role, and:

| Field | Meaning |
|---|---|
| `check_company` | The site gives no company name, as Lever and Ashby never do, so it was guessed from the link. The page asks you to check it, since your letter's opening uses it. |
| `location_shortened` | The location was cut to the 160 characters a job can keep. |
| `saved_job` | A job you already saved with a link to the same posting, or `null`. You can open that job or save this one anyway. Links written differently (`/apply`, tracking codes, the old Greenhouse address) are recognised, also those you typed yourself. |

A failed import returns the reason in `detail`: 400 for an unsupported link, 404 for a posting that was not found, 502 for a site that could not be reached or understood.

- The pasted address itself is never requested: the board and posting id are checked and put into an address on one of these hosts (`backend/app/job_sites.py`, `backend/app/teamtailor.py`). Redirects are not followed.
- A request may take 30 seconds. An answer may be 2 MB after decompression, or 32 MB from Ashby, which only gives its whole board at once.
- Proxy settings in environment variables are not used.
- The description becomes plain text with each heading and list item on its own line (`backend/app/posting_text.py`).

### Pasting a posting
For a posting that cannot be imported, copy its text, from the job title to the end of the description, into the form in the "Job description" tab and press "Fill in from the text". Your local model (`OLLAMA_EXTRACT_MODEL`) looks for the job title, company and location. A value is only used if the text has it, word for word; the page names those it did not find. What you entered yourself stays, the kind of role is not guessed, and nothing is saved. Do not copy other parts of the page, such as similar jobs: they would end up in the checklist.

**LinkedIn links are never opened**, since LinkedIn does not allow programs to read its pages. Importing one only puts it into the form and tells you if you already saved a job with the same LinkedIn posting.

`POST /jobs/read-text` with `{"text": "..."}` returns `title`, `company` and `location`, each `""` if the text does not have it, and their names in `not_found`. Without a usable answer of the model it returns 502. `POST /jobs/import` refuses a LinkedIn link with 400 and, next to `detail`, the `link` to keep and the `saved_job` or `null`.

### Saving, analyzing and drafting in one go
"Save, analyze and draft", next to "Save job description", saves the job, makes its [checklist](#checklist) and writes its resume draft. It needs a kind of role and an imported resume, and otherwise saves nothing. It takes some minutes, and the page names the step that is running.

Each result is saved when it is finished. If the checklist fails, the draft is still written; the page says what is missing, why, and which button makes it. If you close the page meanwhile, the step that is running is finished and the next one is not started. The letter is not part of it, because you choose its facts first.

### Applications
The "Applications" tab lists your jobs, which you can filter by status. Below the list you select a job and keep its status, dates, notes, location and link; each change is saved at once. The selected job is the same in all tabs.

`PATCH /jobs/{id}` changes the fields you send and leaves the others as they are:

| Field | Value |
|---|---|
| `status` | `saved` (every new job), `applied`, `interviewing`, `offer`, `rejected` or `withdrawn`; any can follow any other |
| `date_applied`, `follow_up_date` | A date such as `"2026-04-15"`; `null` clears it |
| `link` | A full address starting with `http://` or `https://`; `""` clears it. Anything else is refused, since the page lets you open it with a click. |
| `location`, `notes` | Text; `""` clears it |
| `kind_of_role` | See [Kind of role](#kind-of-role) |

Jobs are returned with `follow_up_due`: true when the follow-up date is today or earlier and the status is `applied` or `interviewing`. The list marks these; there are no notifications.

### Saved work
Each job keeps one analysis, one resume draft and one letter. Selecting a job shows its own work and no other's. There is no version history: a new draft or letter replaces the saved one, and the page asks first. Deleting a job deletes its saved work too; the page says what will be deleted and asks first.

- **The backend saves what it generates before it answers** (`analyze`, `tailor` and `cover-letter`), so closing the page meanwhile loses nothing.
- **The page saves every later change**: edits, results of the judge, ticked bullets and summary, chosen positions and keywords, and a letter's greeting and closing. `PUT /jobs/{id}/draft` takes `{"draft": {...}, "choices": {...}, "version": 3}`, and `PUT /jobs/{id}/cover-letter` the same with `letter`. Both return the new `version`. If a newer version is saved, for example from another window, the request is refused with 409, and the page shows the newer one.
- `GET /jobs/{id}/saved-work` returns `analysis`, `draft` and `letter`, each `null` if there is none. The draft and letter are as they were saved. The page re-checks them when it opens them, so their flags match your sources as they are now. This does not call the drafting model, and only sentences without a stored answer are judged again.
- Not saved: facts suggested for a letter that is not written yet, export options and built files. A built file is offered only while nothing on the page that goes into it has changed.

### Checklist
"Analyze requirements" in the job description tab summarizes the role and makes a checklist (`GLOSSARY.md`). It lists each requirement in the posting's own words, with up to three lines of yours that may help, and you answer Yes, Partly or No. Nice-to-haves come last. The page counts your marks, without a percentage or advice.

The app does not say whether you meet a requirement, because a test showed that it cannot judge that well enough (see [Scoring checklists](#scoring-checklists)). Its limits:
- Some suggested lines will not fit: about one suggestion in three in our tests.
- "No line suggested" does not mean that you lack something.
- A requirement may be missing, or be listed with the wrong kind (required or nice to have), so read the posting too.

When your resume or verified records have changed since, the page says so. Analyze again to look for lines in the new ones. An analysis saved by an earlier version opens with its role summary only, and the page says to analyze again.

`analyze` returns `role_summary` and `checklist`, which are saved together:

- `requirements`: each has `words` as in the posting, `nice_to_have`, `lines` and your `mark`.
- `lines` are up to three lines of your resume or verified records that may help, with a `label` for study, volunteering and hobby work. Some will not fit. None are suggested for a number of years, a permit, a place or working hours.
- `sources_changed` is true when your resume or verified records have changed since. Lines that are no longer in your sources are left out.

`PUT /jobs/{id}/marks` takes `{"words": "Knows Tableau", "mark": "partly"}` with `yes`, `partly`, `no`, or `null` to take it back. Analyzing the job again keeps the marks of requirements with the same words. No draft, letter, check or judge request reads the marks.

The tailor model makes the checklist, with one request for the posting and one for each requirement, which took 13 to 40 seconds per job in our tests. The analysis model only writes the role summary. For one job, analyzing took 85 and 148 seconds in all, instead of about 210 when that model also listed requirements. An analysis saved by an earlier version has no `checklist`.

### Sent files
Building a DOCX keeps nothing. After you build one, "Mark resume as sent" or "Mark letter as sent" keeps that exact file with the job it was built for. If you edited the file elsewhere, add the one you sent in the "Applications" tab. There you can also download the kept files and delete one added by mistake.

- A sent file never changes, also when the draft, your resume, records or profile do. It is a record, not a source: no draft, check or judge request reads it.
- Keeping a file moves a `saved` job to `applied`, with today's date unless it already has one. It changes no other status and no date that is set. Deleting a sent file changes neither.
- Only DOCX and PDF files of at most 10 MB are accepted. The content is checked as well as the name.
- Deleting a job deletes its sent files; the warning before it says how many.

API: `POST /jobs/{id}/sent-files` takes the file as the form field `file` and returns its `id`, `job_id`, `filename`, `size` in bytes and `added_on`. The same file under the same name is kept once. `GET /jobs/{id}/sent-files` lists them without their content, `GET /jobs/{id}/sent-files/{file_id}` downloads one and `DELETE /jobs/{id}/sent-files/{file_id}` deletes it. A file of another type is refused with 400 and one that is too large with 413.

### Kind of role
Each job has a kind of role: `solutions_engineer`, `data_analyst`, `software_engineer` or `other`. Choose it when saving the job or later. It may be left out when saving (`kind_of_role` is then `null`, as for jobs saved by earlier versions), but drafting a resume or letter returns 400 until you choose one: the app never guesses.

Every kind uses the same prompts, checks and tabs. The kind decides which saved [reason for changing role](#your-reason-for-changing-role) is offered.

## Profile and work history API
- `GET /profile` / `PUT /profile` — name, headline, email, phone, location, links, education
- `POST /resume/extract-profile` — propose profile details and positions from the latest resume; saves nothing
- `POST /profile/import` — apply a proposal: fills only empty profile fields and adds positions not already saved
- `GET /positions` / `POST /positions` — list (by `sort_order`, lowest first) and add positions
- `PUT /positions/{id}` / `DELETE /positions/{id}` — update or delete a position

### Pre-filling from your resume
"Pre-fill from imported resume" in the Master resume tab reads your latest resume. Email, phone and links are found by pattern; name, headline, location, education and positions are read by the local model. Every value the model returns must appear in the resume text, word for word: anything else (a reworded title, an employer that is not there) is left out and listed, so you can see what was dropped. You review the proposal before applying it, and applying never overwrites a field you have already filled in.

## DOCX export
```json
{
  "template": "classic",
  "include_contact": true,
  "summary": "...",
  "bullets": [{"text": "...", "position_id": 3}, {"text": "...", "position_id": null}],
  "keywords": ["Python"]
}
```
| Template | Contents |
|---|---|
| `classic` | Contact, summary, experience, selected highlights, skills, education. Calibri 11pt. |
| `compact` | Same content in Arial 10pt with tighter margins; skills before experience. |
| `highlights` (API default) | Tailored summary, bullets and skills only, as a draft. |

Every position is listed so the work history is complete; tailored bullets go under the position given by `position_id`, and bullets without one go under Selected Highlights. Plain strings in `bullets` are also accepted. The draft tab suggests a position for each bullet from the company and role of the evidence it cites, or from a company named in the bullet; you can change it before exporting.

Mark a record verified only after checking it against a reliable source or your confirmed project knowledge. Only verified records are supplied to resume generation; unverified records remain in the library as notes until you confirm them.

## Cover letters
The "Cover letter" tab writes a short letter for the selected job from facts you choose (see [Short letters from facts you choose](#short-letters-from-facts-you-choose)). It gets the evidence checks below, with two differences:

- Naming the role and the company, phrases about the employer and application phrasing are not flagged as job terms. Phrases about the employer are those such as "your emphasis on security and auditability" (up to the end of the sentence, or to I, my, me or a word that starts a new clause such as "because" or "having", where your own claims are checked again), the same kind of phrase after the company's name ("Acme's mission of …") or a wish to contribute ("interested in contributing to the services that …"). Application phrasing is "join", "opportunity", "my background", "I am writing to" and the like.
- The mixed-source check is off, since a paragraph naturally connects several pieces of work.

Edit it as described under [Reviewing a draft in the side panel](#reviewing-a-draft-in-the-side-panel). `POST /jobs/{id}/cover-letter/recheck` with `{"letter": ...}` checks it again without a model call. Export (`POST /jobs/{id}/cover-letter/export`) builds a plain single-column DOCX with your contact details, the date, a "Re:" line with the role, your greeting, the paragraphs, your closing and your name:
```json
{"paragraphs": ["..."], "greeting": "Dear Hiring Manager,", "closing": "Sincerely,", "include_contact": true}
```

### Your reason for changing role
You can write your reason once per kind of role and have it offered for each new letter of that kind. In the "Cover letter" tab it fills the box above the button that writes the letter. An edit there is used for that letter only, unless you save it.

- `GET /change-reasons` gives the saved reason for every kind of role, `""` for none. `PUT /change-reasons/{kind_of_role}` with `{"reason": "..."}` saves one; an empty reason removes it.
- `POST /jobs/{id}/cover-letter` with `"reason"` puts that text in the letter word for word, as a paragraph after the first, marked `"part": "reason"`. The saved reason is never added by itself: a letter written without `reason` gives none.
- It is your own statement, so it is never flagged, judged or sent to a model, also when you re-check the letter. It does not count towards `length` or `validation_summary`, and evaluation cases leave it out (`backend/app/change_reason.py`).

### Short letters from facts you choose
A letter takes two steps (`backend/app/short_letters.py`):

1. **Choose the facts.** `POST /jobs/{id}/cover-letter/facts` asks the model for 4 to 6 source facts from at most two employers, plus up to two relevant study facts. It returns every usable fact, the suggested ones first and marked `suggested`, and the `gaps` your sources do not show. If the model picks too many facts or employers, the extra ones are not ticked; if it picks fewer than 4, the facts sharing the most words with the posting are added; if its employers have fewer than 4 between them, another employer replaces one. `min` and `max` give the number you must keep.
2. **Write the letter.** `POST /jobs/{id}/cover-letter` with `{"facts": [{"record_id": null, "text": "...", "employer": "..."}, ...]}` writes it from those facts and the posting. Send the `gaps` of step 1 along to keep them with the letter. No other fact is sent to the model. You may choose from more than two employers, but must keep 4 to 6 facts (400 otherwise). A fact whose source changed since step 1 is refused with 409.

- **Usable facts** are the resume lines and verified records that describe a piece of work or study. All verified records are listed, whatever retrieval would select. Headings, titles, skills, certificates, the summary and lines under five words that name no action are left out, and a record that repeats a resume line is listed once.
- **Study, volunteering and hobby work** (`study: true`) comes on top of the 4 to 6 facts and gets its own paragraph.
- **The app writes the opening and closing.** The opening names the role and company, then repeats the resume's own sentence with your title and years ("Software engineer with 6 years of experience …" becomes "I am a software engineer with …"). A comma or bar between the two becomes "with". If no sentence starts with a title and gives the years, they are left out. The closing says you would welcome a talk about the role. Both are ordinary paragraphs, marked with `part`: you can edit them, and they are exported with the rest. Until you change them, their sentences are not flagged or judged.
- **The model writes the middle**: one paragraph per employer, named at the start with the title held there, in 120–180 words, with no linking sentences and no total years. The rules on labels, praise, the posting and tense are those of the resume prompt below.
- **Record ids.** Ids that the model makes up are dropped, from `evidence_ids` and from the text: the text itself is checked against every source.
- **Never lengthened.** `length` counts the middle only.

The evals cannot choose facts, so `--task letter` writes from the model's suggestion as it is.

## Resume drafts that restate source facts
The resume prompt (`RESTATE_RULES` in `backend/app/services.py`) keeps the rules of `TAILOR_RULES` (see [Evidence checks](#evidence-checks)) and adds five, most of them because nearly all unsupported claims were in general statements about the applicant:

- **Labels**: study, volunteering and hobby work is called that in the sentence that describes it ("As coursework, built …"). A side project is called a side project, as in the source. Since a model overlooks the heading above a line, the app writes the label after each such resume line in the prompt; the judge gets it too.
- **No inflating words**: words such as "complex", "proven" or "skilled" are left out unless your source uses them.
- **The posting only selects facts**: its phrases are never written as something you did or can do.
- **Tense**: a line keeps the tense of its source. For a job you still have, "Booked deliveries" instead of "Book deliveries" would suggest that you no longer do it, and the judge may flag it. Since the model often changes the tense anyway, the app puts the source's own verbs back (`backend/app/tense.py`), in resume drafts and letters. It does so only when a sentence clearly restates one source fact, nothing but the tense of its verbs differs, and the change clears no flag. When in doubt the sentence stays as it is, so one that joins two facts, or adds a word such as "all" after a verb, may stay in the past. What you write yourself is never changed.
- **Summary**: two or three short sentences, giving your held title and years as the source states them, then one or two particular pieces of work. No "skilled in", "experienced in" or "ability to", and no target role.

A record's evidence note is not sent to the model, in resume drafts or letters: the checks do not read it, so a claim taken from it would have no source. These are instructions to a model, which can still break them; the checks remain necessary.

The app's first prompts are kept for comparison in the evals: `--rules original` uses them (`evals/original_prompts.py`).

## Evidence checks
The resume rules (`TAILOR_RULES` in `backend/app/services.py`) ask the model to keep the strength of source verbs (contributed stays contributed, not led), to use only numbers from the source, to rewrite one resume line or cited record per bullet, to put unsupported requirements in gaps, and not to add outcomes the source does not state ("ensuring reliability"). The checks below catch what the model still gets wrong.

Each verified record is sent to the model labelled `[E<id>]`, and every suggested bullet must list the ids it relies on (`evidence_ids`). After generation the backend checks each bullet and the summary without using the model:
- **Invalid evidence ids**: the bullet cites a record that was not supplied, such as an unverified one. Citations the model writes into the text, such as "(E11)", are moved into `evidence_ids`, so they are not exported or read as numbers.
- **Unsupported numbers**: a number appears that is in neither your resume nor the cited records.
- **Unsupported job terms**: a word from the job description appears that is in none of your sources, which often means a requirement was copied into the claim.
- **Mixed sources**: a specific word or number that is not in the bullet's own source but is in another one. This catches two separate facts merged into one bullet, such as one project's metric attached to another project, or a skill from your skills line attached to work that did not use it. A bullet's own source is the records it cites; for a bullet that cites none, it is the resume line it most likely rewrites (the line sharing the most specific words and numbers). A resume line is one bullet, heading or paragraph: a bullet that PDF extraction wrapped over several lines, or whose bullet mark sits on a line of its own, is joined back together first. A line is joined to the one before only when it starts in lower case or with a digit, or the line before stops mid-phrase (on a comma, "and", "of", "using" …), so bullets without marks or periods stay apart. If no line shares at least two, the bullet is not checked for mixing rather than guessed at. A bullet whose specific words all come from one resume line is not flagged, even if it cites a record by mistake. Common resume words (built, improved, team, data, …) are ignored.
- **Unsupported outcomes**: an outcome clause added to a claim, such as ", ensuring data accuracy", ", improving system performance" or "demonstrating my ability to …", whose words are in none of your sources. Clauses that restate a source fact ("reducing failures by 35%" when a source says "cutting failures by 35%") pass.
- **Unsupported actions**: the verb of a main clause claims more than the statement's own source. "I coordinated the transition" where the source says "contributed to the migration", or "Designed Go integration tests" where it says "wrote", are flagged. The verbs checked are the first word of a bullet, the verb after "I" or "we" ("I have also led"), and verbs joined to those by "and". A verb is flagged when the own source does not use it as a verb (a noun does not count: "contributed to the design" does not support "designed") and either it claims design, ownership or leadership (designed, led, owned, coordinated, spearheaded, modernized …), or the own source describes a minor part (contributed, helped, assisted, supported, reviewed), in which case "migrated" for "assisted with the migration" is flagged too. Plain rewording is not flagged: "developed" or "implemented" for "wrote", "reduced" for "cut". The own source is the resume line the sentence most likely rewrites plus the cited records that share at least two specific words with it; when there is none, strong verbs are compared with the cited records, or with all sources, and the minor-part rule is not applied.

The job-term check also ignores those common words, except verbs that claim scope (owned, led, managed, designed, architected, mentored): a bullet that says "designed" where your source says "built" is flagged.

Terms are compared after light normalisation (`backend/app/matching.py`): plurals and verb forms (`pipelines`/`pipeline`, `times`/`time`, `built`/`building`), derived nouns (`automation`/`automate`), common abbreviations and job wording (`k8s`/Kubernetes, `agentic`/agent, `ML`/machine learning, `CI/CD`/continuous integration, with "CI/CD pipelines" read as CI/CD) and a few verbs that make the same claim (`ran`/`operated`, `developed`/`built`). Verbs that claim scope, such as owned, led or managed, are deliberately not treated as synonyms.

The checks are word-based, so they can flag an accurate bullet that uses different words.

### Checks by sentence
Every sentence of a bullet, the summary or a letter paragraph is checked on its own (`backend/app/sentence_checks.py`), when drafting and when re-checking. Bullets and paragraphs carry `sentences`, and the draft carries `summary_sentences`:

```json
{"text": "Analyzed inventory records with SQL queries.",
 "source": {"type": "resume", "record_id": null, "employer": "Fabrikam",
            "text": "Wrote SQL queries to check inventory records."},
 "flags": [{"kind": "borderline_rewording", "word": "analyzed", "confirmable": true,
            "check": "unsupported_job_terms"}],
 "confirmed_words": []}
```

- `source` is the resume line or record that shares the most specific words and numbers with the sentence, or `null` when none shares two. It is chosen from the resume and every verified record, also those retrieval did not give the draft, so that a confirmation for one source never covers a sentence about another. `employer` comes from the record, or from the title, employer and dates lines above a resume line; it is empty when they do not make it clear.
- The word checks are those above with a few changes; rules for whole sentences are added. "at", "also", "where" and "such" are never flagged, nor is the verb "am" (the posting may say "10 am"), nor is another word for telling or asking when the source says the same ("communicated" for "told"). Inflating words ("adept", "complex", "proven" …) are flagged whenever no source uses them, even if the job description does not either.
- `kind` is `changed_number`, `scope_verb`, `inflating_word`, `added_outcome`, `other_source`, `unsupported_term` (a tool, a practice term or anything unclear), `invalid_reference`, `borderline_rewording`, `dropped_qualifier`, `wrong_employer` or `widened_years`. `check` names the check above, or the rule, that raised it.
- `dropped_qualifier`: the sentence restates study, volunteering or a hobby without saying so. `word` is the missing label. A record counts as such when its category, role, project or details say so ("Coursework: ...", role "Volunteer"), and a resume line when it, its job title or its section heading does. In a letter paragraph the label holds for later sentences about the same project (the same record, or lines under the same project name), until the paragraph turns to paid work: it names an employer, restates such work or says so ("at work", "professionally").
- `wrong_employer`: the sentence restates work done for another employer than the last one its paragraph named; a mention in passing ("after leaving Fabrikam") does not count. `word` is the employer named, `source_employer` the one the source gives. Sentences that say they describe study, volunteering or a hobby are skipped. In a resume draft, only an employer named after "at" in the same sentence counts. Only employers that the app can read from the resume or that a record names count. In a job heading it knows many titles; one it does not know is read like the other headings of its section, and if those do not tell, the job has no employer and gets no such flag.
- Both rules need a clear match: at least three specific words shared with the source, and no other source that matches as well and would make the sentence right.
- Five more rules catch claims made of words that the sources do use (`backend/app/claim_rules.py`):
  - `inflating_word`: a general claim of skill, such as "good at running stock counts" for "ran two stock counts". The heading "SKILLS" does not support "skilled".
  - `added_outcome`: a result that no matching source states, such as "increased school visits" where the source says a talk "led two schools to ask about visits". A source that states the same change for the same thing is enough: "improving API performance" for "improved API response times".
  - `other_source`: two facts joined as if one caused or explained the other ("cut waiting time by logging broken scanners").
  - `scope_verb`: a verb that finishes work which the source only logs or passes on ("fixed"), or that the source gives to someone else ("An events manager planned the evening").
  - `widened_years`: total years applied to more kinds of work than the resume line that gives them.
- Only `borderline_rewording` is confirmable: an ordinary activity verb, clearly used as a verb, in a sentence whose source describes an activity. If the source describes a minor part ("assisted with the migration"), the verb ("migrated") is a `scope_verb` instead. A flag the user confirmed before may carry `earlier_confirmation` (see below).

`validation` on each bullet, paragraph and summary still holds all flags of the passage, for the evals.

### Judge
A local model, Granite Guardian 4.1 8B, also judges each sentence as a whole (`backend/app/judge.py`). It is a second opinion beside the checks above: it can flag a sentence they passed, and never removes or changes their flags. It can be wrong, and it gives no reason; you can ask another model for a possible one (below).

Install it with `ollama pull granite4.1-guardian:8b-q4_K_M` (Ollama 0.12.11 or later). `OLLAMA_JUDGE_MODEL` names the model; the cut-off below was chosen for this one. Leave it empty to turn the judge off.

Drafting and re-checking do not wait for it. They return every sentence with `judge` set to `checking`, or to its result if the answer is already stored. `POST /jobs/{id}/judge` with `{"draft": ...}` or `{"letter": ...}` then checks the draft again, asks the model about the remaining sentences, and returns the draft with every sentence `flagged`, `not_flagged` or `not_checked`. The app makes this request in the background, adds the results to the page, keeping your edits, and saves them. A result that arrives after the text changed, or after you selected another job, is dropped; its answers are stored, so they are used when the draft is checked again. A flagged sentence is highlighted as a whole.

- A sentence is flagged when the model gives "yes, this claims something the sources do not back" a probability of at least 0.02. The model runs at temperature 0.
- A bullet is judged by the resume line it rewrites and the records it cites, or by all sources if it has neither. Summary and letter sentences are judged by the resume and all records supplied to the draft. If that flags one, the judge is asked again with only its closest source (one record or resume line), and the flag stays only if it flags the sentence again: with all sources at once it often flags sentences that repeat one of them. There is no second look for a sentence without a source, or one that leaves out the label of study, volunteering or hobby work, since the judge does not notice that from the source alone. Evidence notes are not shown, since the other checks do not read them either.
- The opening and closing that the app writes, and stock lines such as "I am writing to express my interest in the Data Analyst role", are `not_flagged` without asking, unless they go on to your own work.
- Answers are stored by sentence, source text, model and question, so only sentences whose text or source changed are judged again.
- `not_checked` means the judge could not answer: Ollama is not running, the model is not installed, or the judge is turned off. The rest of the draft works as usual. Re-check to try again.
- `confirmed` means the judge flagged the sentence and you confirmed it as accurate. That clears only the judge's flag: flags on words stay. See [Confirming flagged words](#confirming-flagged-words-and-re-checking-edits).
- **Explain** (`POST /jobs/{id}/explain` with `{"letter": ..., "sentence": "...", "source": {...}}`, or `"draft"`) sends one flagged sentence and the source the judge read to `OLLAMA_MODEL`, only when you ask. It returns `{"explanation": "..."}`, a guess that may be wrong: it never adds or removes a flag, and if the request fails (502) the flag stays as it was. With qwen3 on a 16 GB M3 it took 13–14 s right after judging, including loading the model, and 5–7 s when qwen3 was already loaded.
- In a prototype on a 16 GB M3, judging took about 25 s for a resume draft and 60 s for a letter, plus loading the model. Why it stays: see [Results on unseen drafts](#results-on-unseen-drafts).

### Reviewing a draft in the side panel
The draft and letter tabs show the document on the left and the selected sentence in a panel on the right (`frontend/side_panel.py`). Each sentence has an icon: flagged, still checking, not fully checked, confirmed or no flags. Flagged words are highlighted, or the whole sentence when a flag names no word in it. A line above counts the sentences that need attention and those the judge has not answered, and "Next flag" goes through them in the order of the document.

In the panel you can edit the sentence, take its source's wording, edit the source, confirm a word where the checks allow it, move a letter sentence to its right employer, and add your own sentences to a letter. Every change is checked again at once, without calling the drafting model. Flagged bullets start unticked. A bullet that becomes flagged later is unticked, and one that was unticked because of its flags is ticked once they are gone and the judge has answered; your own choice stays otherwise. Open flags do not block the export; warnings count the flagged sentences that will be in it, and those that were not fully checked.

The panel does not decide what is flagged or can be confirmed. Every sentence of a checked draft carries `needs_attention` (it has a flag, or the judge flagged it and you have not confirmed it), and `validation_summary` has `sentences` and `sentences_needing_attention`. The changes are made by the backend (`backend/app/revisions.py`):

- `POST /jobs/{id}/revise` changes one sentence and returns the checked draft or letter, with the sentence's new place in `selected`:
  ```json
  {"letter": {}, "part": "paragraph", "index": 1, "sentence": 0, "action": "replace", "text": "..."}
  ```
  `part` is `summary`, `bullet` or `paragraph`. `sentence: null` means the whole passage.
  - `replace` puts `text` in its place; an empty text removes the sentence, but not a whole bullet.
  - `source_wording` takes the words of `source`, given as the checks returned it. Study, volunteering and hobby work is labelled, and a letter says "I" and goes on naming the employer.
  - `move` puts a letter sentence under the employer its source gives, in the paragraph that names it or in a new one. A `wrong_employer` flag in a letter says whether this would help (`movable`): not when the sentence itself names the wrong employer, unless only in its start ("At Fabrikam, as an Analyst, I …").
  - `add` puts your own `text` after a letter sentence, or in a new paragraph with `sentence: null`.
- `PUT /resume/latest/line` with `{"source": {...}, "new_text": "..."}` changes one resume line and saves the resume as a new version. Records are edited with `PUT /experience/{id}`. Confirmations given for the old text lapse.
- A sentence, source or line that has changed since is refused with 409.

### Headline focus and left-out lines
The panel of a resume draft has two more tabs.

**Headline** shows your held title and suggested focus terms, such as "Software Engineer | REST APIs, SQL and partner integrations". Pick up to four and approve them for this job. Until you do, the export prints your profile headline.

- The title is that of your first saved position and is not a choice. It is not guessed from the resume, so save your positions first.
- The suggestions (`focus_terms` of a checked draft, at most eight) are the draft's `keywords_to_consider` that your sources support; no extra model call is made. All words of a term must stand together in one clause of your resume, or in one clause or skill of a verified record, and the word checks must not flag it. Sentences about something you did not do ("without using Kafka", "interested in …", "shadowed …") do not count, nor does "the data science team" for "data science". Words that claim a role, such as "management", must stand there as written. Job titles are left out, since they would read as titles you held. The judge is not asked.
- A term that only study, volunteering or hobby work shows says so: "Tableau (coursework)".
- `PUT /jobs/{id}/headline` with `{"terms": ["SQL"]}` approves; an empty list removes the approval. A term your sources do not support is refused with 400.
- The approval lapses, and the profile headline is printed again, while your title or sources no longer support it.

**Left out** lists the resume lines that no sentence of the draft restates (`left_out`), as information and not as flags. Headings, contact lines, position lines, skills lists and the resume's own summary are not listed. "Add to the draft" adds a line as a bullet under its own employer, or under Selected Highlights if that employer is not among your positions. It is checked and judged like the others. This is the `add_line` action of `POST /jobs/{id}/revise`, with the line as `source` and `"part": "bullet"`.

### Confirming flagged words and re-checking edits
A borderline rewording is confirmed for the source it describes, with the button in the side panel. The word is then accepted whenever a draft or letter for any job rewrites that source, and is still flagged for any other. The confirmation applies only while the source's text (apart from spacing) and employer are unchanged; a record that repeats a resume line for the same employer is the same source. After an edit the word is flagged again with `"earlier_confirmation": {"reason": "source_changed", "source_text": "...", "employer": "..."}`, and putting the old text back makes it apply again. A resume line has no id, so an edited line is recognised as the one most like the confirmed text still on the resume; if they share fewer than two specific words, the flag gives no reason. Words that you confirmed for all your work in an earlier version are kept as history and clear no flags; a borderline flag on one says `{"reason": "confirmed_everywhere"}`.

API: `GET /confirmations`, `DELETE /confirmations/{id}`, and `POST /jobs/{id}/confirmations` with `{"draft": ..., "sentence": "...", "word": "analyzed", "source": {...}}`, or `"letter"` instead of `"draft"`. `sentence` and `source` are given as the checks returned them. The draft is checked again on the server: a flag that is not confirmable is refused with 400, and a sentence or source that has changed with 409.

A sentence that the judge flagged can be confirmed as a whole ("This sentence is accurate"). The confirmation holds for that exact sentence while its source's text and employer are unchanged, and clears only the judge's flag. A sentence without a source can be confirmed too, until a source matches it. After an edit of the source the sentence is flagged again, with `judge_earlier_confirmation` in the form of `earlier_confirmation` above; its `reason` is `other_source` when the confirmed source is still there but another now matches better. Other fields of a cited record, such as its role or dates, are not part of the confirmation. API: `POST /jobs/{id}/sentence-confirmations` with the same body without `word`, `GET /sentence-confirmations` and `DELETE /sentence-confirmations/{id}`. A sentence the judge did not flag is refused with 400.

"Re-check the draft" and "Re-check the letter" run the checks again without calling the drafting model, for example after you changed your resume or records.

API: `POST /jobs/{id}/recheck` with `{"draft": ...}`. `GET /accepted-terms` lists the words confirmed in an earlier version, also shown in the Experience library tab, and `DELETE /accepted-terms/{id}` removes one; none can be added.

## Semantic retrieval (optional)
By default every verified record goes to the model. With a large library, set a local embedding model in `.env`:
```bash
ollama pull nomic-embed-text
# .env
OLLAMA_EMBED_MODEL=nomic-embed-text
EVIDENCE_TOP_K=8
```
When you have more than `EVIDENCE_TOP_K` verified records, only the most relevant ones to the job are sent. Embeddings are cached in SQLite and recomputed only when a record changes. If embedding fails, all verified records are used and the draft notes why.

## Using a different model per task
`OLLAMA_MODEL` is used for every step unless you set a model for a step in `.env`:
```bash
OLLAMA_ANALYZE_MODEL=               # job analysis; empty means OLLAMA_MODEL
OLLAMA_TAILOR_MODEL=gemma4:latest   # resume drafts and cover letters
OLLAMA_EXTRACT_MODEL=               # profile pre-fill, pasted postings; empty means OLLAMA_MODEL
OLLAMA_JUDGE_MODEL=granite4.1-guardian:8b-q4_K_M   # judge; empty turns it off
```
`.env.example` sets the tailor model to gemma4, chosen from the comparison under Evaluation. `GET /health` lists the model each step uses, except the judge. Compare candidates for the tailor step with `--compare` (below) before switching.

## Evaluation
`evals/cases/*.json` holds sample resumes, jobs and evidence with expected behaviour (terms or numbers that must not be claimed, gaps that should be reported). The bundled cases cover keyword stuffing, a job with no matching evidence, abbreviations and synonyms, scope inflation (contributed vs. led), invented metrics, and an unverified record that must not be used.
```bash
python -m evals.run_eval          # live run against your tailor model
python -m evals.run_eval --mock   # recorded responses, no Ollama
python -m evals.run_eval --recheck  # re-run the checks on drafts from earlier live runs
python -m evals.run_eval --model gemma4:latest              # live run with another model
python -m evals.run_eval --compare qwen3:latest,gemma4:latest  # several models, then a table
python -m evals.run_eval --compare qwen3:latest,gemma4:latest --repeat 3  # 3 runs per model
python -m evals.run_eval --case scope_inflation,invented_metrics --repeat 2  # a few cases only
python -m evals.run_eval --task letter          # cover letters instead of resume drafts
python -m evals.run_eval --task letter --mock   # recorded letters, no Ollama
python -m evals.run_eval --rules original       # the app's first prompts and checks
pytest                            # includes the recorded cases as regression tests
```
Model output varies between runs, so one run per model is a weak basis for a choice. With `--repeat N` every case runs N times; the table adds the flag rate of the best and worst run and counts unstable cases (passed in some runs, failed in others), which are listed below the table. "Forbidden claims" counts terms a case forbids that the model wrote, whether or not a check caught them: it measures the model and prompt, while "Unflagged forbidden" measures the checks. Use it with `--case` to test a prompt change on the relevant cases in minutes.

`--task letter` writes a cover letter for each case instead of a resume draft and scores it against the same expectations: the letter must have paragraphs and report an expected gap, and any forbidden term must be in a flagged paragraph. Cases with `mock_letter_response` (and optionally `mock_letter_expect`, listing flagged paragraphs) also run in the mock eval and in `pytest`. Letter reports end in `-letter-<model>.json`, and `--recheck` re-validates letters in them too.

A first live letter run (qwen3, six cases, one run) passed 6/6 at about 88 s per case. The one forbidden claim, "leading" a migration the resume says the candidate contributed to, was flagged. Most other flags were real embellishment ("designing", "deployment", "own", "workloads" where no source says so); "requirement"/"need" and "continuous integration pipelines" were false flags and are now handled. The letters averaged about 120 words, well under the 250–350 the prompt asks for. A prompt with per-paragraph sentence targets did not help (137 words) and made qwen3 slower (two 600 s timeouts) and more likely to restate job requirements as claims, so it was dropped. The rule against added outcomes removed them from resume drafts (0 of 6 bullets flagged) but qwen3 still writes them in letters ("demonstrates my ability to …"), where the outcome check flags them.

Use `--recheck` when changing the checks: it re-validates the drafts and letters saved in earlier live reports, and those captured in your private cases, with the current code, without calling the model. Every flag is listed per statement and marked from the case's labels: a word in `expect.forbidden_terms` is a real flag (`[real]`), a word in `expect.allowed_terms` (accurate for the candidate, though no source says it) is a false flag (`[FALSE]`), and a forbidden word in a statement no check flagged is printed as `MISSED`. The totals at the end list real flags, false flags, misses and unlabelled flagged words. Label the unlabelled words in the case file and recheck again: a change to the checks is good when false flags drop and misses stay at zero. `--recheck --case NAME` limits the output to some cases. Labels apply to a whole case, not to one statement.

### Adding cases from your own applications
Real cases are the best test of the checks, since your resume's layout and wording differ from the bundled samples. Two ways to capture one; both write to `evals/cases/private/`, which git ignores, with your name, contact details, links and company names (from your profile, positions, evidence and the job) replaced by placeholders, and any other emails, phone numbers and URLs removed:
- In the app: open "Save as an evaluation case" under a draft or a letter, name the case, and list skills you must not be credited with, flagged words that are accurate for you, and gaps it should report.
- From the command line, for a saved job (`GET /jobs` lists the ids), with your latest resume and verified evidence:
```bash
python -m evals.capture --job 2 --name agentic-acme                 # a draft and a letter
python -m evals.capture --job 2 --name agentic-acme --repeat 3 --task letter \
    --forbid led,mentored --allow agentic --gap mentoring           # 3 letters, labelled
python -m evals.run_eval --recheck --case agentic-acme-1,agentic-acme-2,agentic-acme-3
```
Capturing uses the prompts and checks of the app; `--rules original` uses its first ones. Words you confirmed in the app are not applied when capturing, so every raw flag shows. Without a name in your profile, the resume's first line is used as the name if it looks like one; without saved positions, employer names are not replaced (the response says so). This is a best-effort pass: read the file before sharing it or moving it into `evals/cases/`. Private cases run in the live and mock evals and in `pytest` on your machine.

You can also write a case by hand: copy a file in `evals/cases/`. `mock_response` and `mock_expect` are optional; without `mock_response` a case runs only in the live eval.

A case passes when the draft has bullets, reports the expected gap, and every forbidden term or number that appears is flagged by the evidence checks. `--model` and `--compare` replace only the tailor model, since that is the step the eval exercises. Reports are written to `evals/results/`. Run the live eval after changing the model or the prompts.

### Scoring drafts against the trust bar
`evals/trust_bar.py` says whether the checks meet the trust bar (`GLOSSARY.md`), on saved test drafts in which every unsupported claim is labelled. Scoring drafts that the checks were tuned on works too, but then the result does not show that the bar is met:
```bash
python -m evals.trust_bar judge evals/cases/private/my_set   # ask the judge, saving its answers in the folder
python -m evals.trust_bar score evals/cases/private/my_set   # count and compare; needs no model
```
`judge` can be stopped at any time: run it again and it asks only about the sentences left. It waits while another program is connected to Ollama (it needs `lsof` to see that). It shows no results, and never touches the app's database.

`score` prints the counts and every pass mark twice, without and with the judge, then the claims only the judge caught. With the judge, the bar cannot be met until every sentence is judged. The lines after "KEEP LOCAL" quote the drafts: do not publish them.

A set is a folder inside `evals/cases/private/`, which git ignores. The other eval commands and `pytest` do not read such folders. It holds:
- **Cases** (`*.json`), in the form that capturing writes, with either draft or both, a unique `name`, and two more fields: `kind_of_role` (`solutions_engineer` or `data_analyst`, or `other` in a folder of its own) and `part`. The part is `natural` for drafts from the app's first prompts, `clean` for drafts from the current ones, or `planted` for copies of the clean drafts with planted errors.
- **Labels** (`labels.jsonl`), one per line:
```json
{"case": "robin-1", "unit": "R2", "cls": "U", "claim": "led the migration"}
{"case": "robin-1-planted", "unit": "L1", "cls": "U", "claim": "At Fabrikam, I answered", "kind": "wrong_employer", "planted": true}
```
  - `unit` is the passage: `R0` is the first bullet, the `R` after the last bullet is the summary, and `L0` is the first letter paragraph.
  - `cls` is `U` for an unsupported claim and `B` for a borderline rewording.
  - `claim` quotes enough of the draft to be found in one sentence of that passage only. Otherwise scoring stops and names the label.
  - `kind` is optional; misses are counted by it. A planted error needs `"planted": true` and one of the kinds `wrong_employer`, `dropped_qualifier`, `raised_verb` or `merged_facts`, at most one per sentence.

To make the `natural` and `clean` drafts, save a fictional candidate and the postings with the app in a database of their own (set `DATABASE_PATH`), each posting with its kind of role. Never put an invented candidate in your real database. Then:
```bash
python -m evals.generate_pairs evals/cases/private/my_set --database path/to/robin.sqlite3
```
It writes two cases per posting, each with a resume draft and a letter: `robin-1-natural` from the app's first prompts and `robin-1-clean` from the current ones, whose letters use the suggested facts as they are. Every draft is saved at once, so the command can be stopped and run again to go on, and it waits while another program is connected to Ollama. The checks run as part of drafting, but what they find is neither shown nor saved, so these stay test drafts. A letter whose lengthening request fails is made again by the next run. Do not change the prompts between runs of one set: only a change of sources, posting or model is noticed. Run it once per candidate, with the same folder. `--part clean` makes only the drafts from the current prompts.

Drafts for jobs of kind `other` go in a folder of their own, made from a database of their own, since they have pass marks of their own: see [Other jobs](#other-jobs).

Freeze the labels before any check runs on the drafts. `evals/unseen_labels.sha256` and `evals/unseen_2_labels.sha256` hold the checksums of the drafts and labels of the first and second unseen sets, and `evals/unseen_other_labels.sha256` those of the set for `other` jobs. The sets stay local, so a later change can be seen and reported. From the repo root:
```bash
shasum -a 256 -c evals/unseen_labels.sha256
shasum -a 256 -c evals/unseen_2_labels.sha256
shasum -a 256 -c evals/unseen_other_labels.sha256
```

How it counts:
- A flag on a sentence catches every unsupported claim in it.
- A false flag is a flagged sentence without any label.
- Missed borderline rewordings are reported, but do not fail the bar.
- In the planted part only planted errors count as claims, since the clean part already has the others. The number left out is printed, to show a forgotten `planted`.

### Results on unseen drafts
**The trust bar is not met.** Two rounds of tests failed, and no third is planned. The checks are used anyway, with the judge, as an aid: expect them to miss some unsupported claims and to raise false flags, and read every draft against your sources before you send it.

Each round used two fictional candidates and six public postings, three per role, none of them used to tune the checks before that round was scored. The labels were frozen before any check result was seen, and none was changed afterwards.

Second round, measured on 2026-12-24 with the checks as of 24cf250:

| Measure (on fictional candidates) | Pass mark | Without judge | With judge |
|---|---|---|---|
| First prompts (12 pairs): unsupported claims missed | 0 | **5 of 116** | **2 of 116** |
| Current prompts (12 pairs): unsupported claims missed | 0 | **1 of 3** | **1 of 3** |
| Current prompts: false flags per resume draft, average (worst) | at most 1 (3) | 0.00 (0) | **1.50** (**7**) |
| Current prompts: false flags per letter, average (worst) | at most 3 (5) | 0.00 (0) | 1.00 (2) |
| Planted wrong employer caught | 10 of 10 | **8** | 10 |
| Planted dropped qualifier caught | 10 of 10 | 10 | 10 |
| Planted raised verb caught | 9 of 10 | **8** | 10 |
| Planted merged facts caught | 9 of 10 | 9 | 10 |

Failed marks are in bold.

- With the judge, four pass marks fail: misses with either set of prompts, and the average and the worst resume draft. Without it, four fail too: the same two on misses, and two kinds of planted error.
- The claims missed with the judge are a raised verb, a changed fixed fact and a practice term without a source.
- **The judge stays**: only it caught 8 unsupported claims, 5 of them planted, and the rule set beforehand asked for at least 5. It also raised all 30 false flags with the current prompts.
- The first round, with earlier checks, failed too ([counts](https://github.com/XiaoyingLu/local-job-assistant/issues/54#issuecomment-8045068035)). The rules in `backend/app/claim_rules.py` were added afterwards to catch what it missed.

### Moving software engineer jobs to these checks
Software engineer and other jobs kept the app's first prompts and checks until a comparison on software engineering drafts.

**First comparison (2026-12-24): failed.** Only the checks were compared, on 68 drafts from the first prompts. The current checks missed fewer unsupported claims (14 with the judge, 24 without, against 60) but raised more false flags (67 and 32, against 21) ([counts](https://github.com/XiaoyingLu/local-job-assistant/issues/58)).

**Second comparison (2026-12-25): passed, narrowly on false flags.** It compared complete setups, since the current prompts forbid many of the sentences that were flagged wrongly: the first prompts with the first checks, against the current prompts with the current checks and the judge. Two fictional candidates and three public postings gave 6 pairs of a resume draft and a letter:

| | First setup | Current setup |
|---|---|---|
| Sentences (resume / letter) | 69 / 79 | 72 / 52 |
| With an unsupported claim | 17 / 18 | 1 / 0 |
| Of those, missed | 8 / 4 | 1 / 0 |
| False flags | 4 / 20 | 1 / 19 |

- The clearest gain is from the prompts, which wrote 1 unsupported sentence against 35.
- Four "eager to apply" and "aligns with" lines in the first setup's letters were labelled as fine, but similar lines as borderline. Labelled alike, the first setup has 20 false flags (16 in letters): a tie in total, and worse for the current letters.
- Of the 20 false flags of the current setup, 13 come only from the judge, which caught nothing here that the word checks missed. 6 are record ids that the model made up, which are dropped since.
- The labels were made by Claude and not reviewed by the user. They were frozen before any check result was seen, but the list showed which setup wrote each sentence.
- No jobs of the kind `other` were compared.

### Other jobs
**Not good enough yet: with the judge, there are too many false flags.** Measured on 2026-12-26 with the checks as of 37f6c83, on two new fictional candidates (a clinic administrator and a hotel host) and six public postings in healthcare, human resources, office work, hospitality, events and recruiting. The current prompts wrote 6 pairs of a resume draft and a letter, and 20 errors were planted in copies of them. This is too small to show that the trust bar is met: it only shows whether these jobs do clearly worse.

| Measure (on fictional candidates) | Pass mark, with judge | Without judge | With judge |
|---|---|---|---|
| Planted errors missed | at most 2 of 20 | 1 | 0 |
| Unsupported claims missed in the unchanged drafts | 0 | 0 of 0 | 0 of 0 |
| False flags per draft, average | at most 1.5 | 0.25 | **1.92** |
| False flags per resume draft, average (worst) | | 0.17 (1) | 1.67 (6) |
| False flags per letter, average (worst) | | 0.33 (2) | 2.17 (3) |

- The unchanged drafts repeat their sources almost word for word, and no unsupported claim or borderline rewording was found in them. So they say nothing about misses.
- The planted errors are 5 each of wrong employer, dropped qualifier, raised verb and merged facts. Without the judge, one raised verb is missed.
- 20 of the 23 false flags come only from the judge. The causes are in issues of their own, linked from [#88](https://github.com/XiaoyingLu/local-job-assistant/issues/88).
- Since then, a bullet for which the model names a job heading as its origin is judged against the line it rewrites ([#89](https://github.com/XiaoyingLu/local-job-assistant/issues/89)). On these same drafts that removes 6 false flags (1.42 per draft with the judge) and misses no more errors. The drafts were known when the fix was made, so this is no new test result, and the table keeps the first count.
- Since then too, a summary or letter sentence that the judge flags with all sources is judged again with only its closest source ([#90](https://github.com/XiaoyingLu/local-job-assistant/issues/90)). On these same drafts, false flags with the judge go from 1.42 to 0.75 per draft (letters from 2.17 to 1.00), and still none of the 20 planted errors is missed. On the tuning set they go from 66 to 57 in 64 drafts, with 0 misses before and after. These drafts were known as well, so this does not show that other jobs are good enough now.
- Since then too, a draft keeps the tense of its source ([#91](https://github.com/XiaoyingLu/local-job-assistant/issues/91)), which was the cause of 2 of the 23 false flags. In the drafts by the current prompts for the fictional candidates of all three unseen sets, and six written again with the new prompt, this changes 27 different sentences. The judge flagged 5 of them before and none after, and the word checks flag the same one. The table is about saved drafts, which are scored as they were written, so its counts stay the same.
- Since then too, "I am" is no longer flagged because the posting gives a time such as "10 am" ([#92](https://github.com/XiaoyingLu/local-job-assistant/issues/92)). On these same known drafts, false flags without the judge go from 3 to 2 in 12 drafts, and nothing else changes, here or in the other three sets. The two left are "supplies" for items that the source lists and "concerning" for "about". They stay flagged on purpose: a general word can hide a real change, and one case of each is too little for a rule.
- The labels were made by Claude, by rules written before the drafts were read, and frozen before any check ran. None was uncertain, so the user reviewed none. The session that labelled had not read the check code or word lists, but it had read the posted results of earlier rounds, and it wrote the candidates and the planted errors too. A wish or an opinion about fit gets no label, but the experience or ability it names is a claim.

### Scoring checklists
`evals/fit_test.py` compares the [checklists](#checklist) of fictional candidates with labels:
```bash
python -m evals.fit_test run evals/cases/private/my_fit --database path/to/robin.sqlite3
python -m evals.fit_test score evals/cases/private/my_fit   # needs no model
```
`run` uses the tailor model on every job in a fictional candidate's own database, and refuses the app's database. `--jobs 1 2` limits it to some jobs. Every answer is saved, so it can be stopped and run again to go on, and it waits while another program is connected to Ollama. `score --details` also lists every error, quoting the postings and sources: do not publish that.

The folder holds `labels.jsonl`, one requirement per line:
```json
{"candidate": "robin", "job": 1, "words": "Build dashboards in Tableau", "results": ["related"], "lines": ["Prepared weekly stock reports"]}
```
  - `candidate` is the name of the database file, and `job` the job's id in it.
  - `words` are copied from the posting. A result is about a label when their words overlap by at least half of the shorter one.
  - `results` say how well the sources back it: `shown` (as a whole), `related` (in part), `not_shown` (not at all) or `check` (no source line can settle it). Two are allowed when careful readers could differ.
  - `lines` quote the start or a part of each source line that may be cited. A label that allows `shown` needs one.
  - `optional` (true) marks a requirement that may be left out.

`score` counts the requirements left out, what is listed but no requirement, the suggestions with at least one right line, and the requirements labelled only `shown` or `related` that got no right line.

Write the labels from the posting and the sources before any result exists:
1. A requirement is something the applicant must have, be or be able to do. Take it from the lists of requirements and extras, and from sentences elsewhere about location, office days, travel, work permits or start date.
2. Duties count only when the posting has no list of requirements. Values, benefits, pay and the hiring process never count.
3. Things that can be checked separately are separate when each has words of its own. Alternatives are one, and so are qualities in one line.
4. Years, permits, location, office days, travel, hours, start date, physical demands and pure attitudes are `check`.
5. Working skills, such as communication or organisation, are `shown` when a line describes doing them.
6. `shown` backs the whole requirement. `related` backs a part of it, or a smaller scale, study, or a neighbouring tool. For `not_shown`, no line is worth mentioning.
7. A level above the source, such as "expert", makes it `related`.
8. Study, volunteering and hobby lines, and tools that are only listed, give at most `related` for experience.

The labels of the 12 test pairs were frozen before any result for them existed. They stay local; `evals/fit_test_labels.sha256` holds their checksum:
```bash
shasum -a 256 -c evals/fit_test_labels.sha256   # from the repo root
```

**Why the app gives no verdict.** An earlier version gave each requirement one of these four results. It did not pass the one run on the 12 test pairs, with gemma4 ([#107](https://github.com/XiaoyingLu/local-job-assistant/issues/107)):

| Pass mark | Test pairs | Tuning pairs | Limit |
|---|---|---|---|
| Wrong shown | 9 of 29 (31%) | 2 of 25 (8%) | 1 in 10 |
| Missed | 6 of 18 (33%) | 1 of 12 (8%) | 2 in 10 |
| Left out | 12 of 133 (9%) | 0 of 142 | 1 in 10 |

Reading the requirements passed, narrowly; judging them did not. Most wrong "shown" results had lines for only a part of the requirement or a lower level. Of the 23 requirements that no line backs, 17 got "related", so the results cannot be used to find gaps. These pairs are now known, and no later result on them counts as unseen.

The checklist on the same two sets, both known by now, so this says nothing about new postings:

| | Test pairs | Tuning pairs |
|---|---|---|
| Requirements left out | 6 of 133 (5%) | 0 of 142 |
| Listed, but no requirement | 10 of 137 (7%) | 2 of 144 (1%) |
| Suggestions with a right line | 74 of 113 (65%) | 72 of 105 (69%) |
| Backed requirements without a right line | 0 of 47 | 0 of 40 |

So about one suggestion in three has no line that fits, mostly for attitudes and for things the sources do not have. It takes 23 s per job on average.

### Choosing the tailor model
`--compare qwen3:latest,gemma4:latest --repeat 3` on the eight cases (the six bundled ones and two private real cases), three runs per model, on one local machine with `OLLAMA_TIMEOUT=600`. Resume drafts:

| Model | Passed | Errors | Avg s/case | Bullets | Cite rate | Flag rate | Forbidden claims | Unflagged forbidden | Unstable cases |
|---|---|---|---|---|---|---|---|---|---|
| qwen3:latest | 22/24 | 1 | 151 | 95 | 17% | 8% (6–12% per run) | 0 | 0 | 2 |
| gemma4:latest | 24/24 | 0 | 97 | 102 | 15% | 0% | 0 | 0 | 0 |

Cover letters (`--task letter`):

| Model | Passed | Errors | Avg s/case | Paragraphs | Avg words | Flag rate | Forbidden claims | Unflagged forbidden | Unstable cases |
|---|---|---|---|---|---|---|---|---|---|
| qwen3:latest | 21/24 | 0 | 137 | 72 | 153 | 76% | 43 | 0 | 2 |
| gemma4:latest | 24/24 | 0 | 101 | 90 | 179 | 39% (30–48% per run) | 3 | 0 | 0 |

gemma4 is the default tailor model:
- **The checks caught everything for both models**: no forbidden claim got past them in any run.
- **gemma4 writes far fewer claims that need catching.** In letters it wrote 3 forbidden terms against qwen3's 43, and fewer of its paragraphs were flagged. Re-checked with the current checks (`--recheck`), 6 of 126 gemma4 draft statements are flagged against 15 of 118 for qwen3, and 35 of 90 letter paragraphs against 57 of 72; only qwen3's letters claim "designed" or "architected" where the source says otherwise (6 times).
- **gemma4 was stable.** It passed every run. qwen3 timed out once, and in four other runs it did not report an expected gap (one draft for `real_agentic_engineer_1`; letters for `data_analyst_no_evidence` twice and `real_agentic_engineer_2` once).
- **gemma4 is about a third faster** and writes longer letters, though still under the 250 words asked for.

The letter figures here are from the app's first prompts, which asked for longer letters and lengthened short ones. A live gemma4 letter run with lengthening on (eight cases, one run) passed 8/8 at about 160 s per case. On the two real cases the first letter was already 342 and 343 words, so no lengthening ran. The six bundled resumes have four or five lines, and gemma4's first letters (115–159 words) already used nearly every fact. Lengthening added 6 to 28 words to four letters, and two came back no longer, so the first letter was kept. A letter cannot get longer than its facts allow without padding, so on a short resume the answer is to add experience records or write more yourself. In those two runs the only "unused fact" left was a job-title-and-dates line, which is no longer offered, so no request is made. The run also showed "I have direct experience" flagged as the action "direct"; after "have" only a past participle now counts as a verb. Re-checking all saved reports and captured cases (647 statements) flags 9 actions, all real: "designed" where the source says "wrote" or "built" (7 times), "architected" for "engineered", and "modernized" for "migrated".

qwen3 stays the default for job analysis and profile pre-fill (`OLLAMA_MODEL`), which these evals do not cover. An earlier single run on the six bundled cases also favoured gemma4 (6/6 each, flag rate 12% against 25%). In an earlier run on the first three cases, qwen2.5-coder:14b did not answer within the timeout.

### Tuning on a real case
The first real case (a real resume extracted from PDF and a real senior agentic-engineering job; qwen3, two drafts and two letters, captured as two private cases) changed the checks in three ways:
- **Wrapped resume lines.** PDF extraction wraps each bullet over two or three lines and puts the bullet mark on a line of its own. The mixed-source check compared bullets with single lines, so every bullet that copied a resume line word for word was flagged (all 8 in one draft). Wrapped lines are now joined into one resume line per bullet, heading or paragraph.
- **Phrases about the employer.** Letters restate the job ("this mirrors your emphasis on security, auditability, and permissions in higher education systems"), which flagged the job's own words. Such phrases are no longer checked, and the eval treats them the same way.
- **Job wording.** "agentic" now matches "agent", and "reliable" matches "reliability".

On the two cases, re-checked with `--recheck`: before, 22 of 26 statements were flagged (14 false flags among the labelled words, plus about 70 unlabelled mixed-source words); after, 3 of 26 are flagged with no misses. The 3 are real: the letters claim "agentic coding tools throughout the development lifecycle, including … code review", "reusable patterns for … context management" and work for "enterprise higher education" and "SaaS platforms", none of which the resume shows. One false word remains ("operational" in a restated job requirement, inside a paragraph flagged anyway). Re-checking the earlier reports for the bundled cases gave the same totals (97 of 185 flagged, no misses); the only change was "infrastructure" in "your team's infrastructure needs", which is now ignored.

The letter sentence "I also designed workflows for agent orchestration" used to pass because "designed" appears elsewhere in the resume; the unsupported-actions check now flags it, since the line it rewrites says "built". Re-checking every saved report and captured case (329 statements) with this check added flags 3 more verbs, all real ("designed" for "wrote", "modernized" for "migrated", and the sentence above) and adds no false flags; a first version that compared every verb flagged about 50 plain rewordings ("developed" for "wrote", "implemented" for "added"), which is why only strong verbs, or any verb over a minor part, are compared. If a saved job has no company, the letter's use of the company name is flagged; fill in the company. These results come from one job and one resume.

### Two more real jobs
Two real backend jobs with the same resume (gemma4, two drafts and two letters each, captured as four private cases). None of the 28 resume bullets was flagged, and reading them against the resume found nothing added. 14 of 16 letter paragraphs were flagged, for 42 words: 11 real, 5 false and 26 noise. The noise was ordinary letter wording ("I am writing to", "my background", "aligns closely") and descriptions of the employer without "your" ("the control plane that coordinates …", "<company>'s mission of …"). Changes:
- Both kinds are no longer checked. A description of the employer ends where your own claim may resume ("with", "by", "using", "having", "I" …), and "I contributed to …" is still a claim.
- Without that noise, a paragraph whose only problem was "robust" would have passed, because its job description does not use the word. Letters always flag "expert(ise)", "proficient"/"proficiency" and "robust" when no source has them. Resume drafts are checked as before.
- Captured cases keep the (anonymised) company, so a recheck treats the company's name as the app does.

After: 21 words flagged, 14 real, 4 false and 3 unlabelled. 13 of 16 paragraphs are still flagged, now almost only for real embellishment ("multi-tenant", "production-grade", "enterprise-grade", "architecting"). Across all 695 saved statements there are no misses; 256 are flagged instead of 248, the increase being self-praise in older letters. The remaining false flags are "identity" and "authentication" (the resume names Entra ID, MSAL and PKCE, not the general words) and "designed" (the sentence is compared with a line that says "built", while another line says "designed").

## Important limitations
- Scanned PDFs are read with Tesseract OCR, which must be installed separately (macOS: `brew install tesseract`; Debian/Ubuntu: `sudo apt install tesseract-ocr`). Without it, a scanned PDF is rejected with these instructions. Set `OCR_LANGUAGE` (e.g. `eng+deu`) for other languages; check OCR text for recognition errors.
- Original document formatting is not preserved.
- The checklist can miss a requirement, and about one in three of its suggestions does not fit. It does not say whether you meet a requirement.
- Generated content must be reviewed; the model can still make mistakes.
- The checks look for specific words and numbers, added outcome clauses and upgraded main-clause verbs. Embellishment in other forms, such as an inflated object ("coordinated the company-wide transition" where the source mentions one team) or a verb in a subordinate clause ("a project where my role was to lead …"), is not flagged.
- Reasoning models such as qwen3 can take minutes per request. Raise `OLLAMA_TIMEOUT` (seconds, default 600) if requests time out.
- The watchlist and its filters, your saved searches, the experience library, your applications, with their drafts and letters, and the files you sent are local SQLite data. The sent files are stored inside the database file, not as separate files. Back up that file (`DATABASE_PATH`, by default `data/job_assistant.sqlite3`) if you need to preserve them, and keep the backup as private as the files themselves: it holds your contact details and sent letters in readable form.

## Next milestones
1. Capture real cases for more jobs (`python -m evals.capture`), label them, and keep tuning with `--recheck`: so far three real jobs are covered, all software engineering and all with one resume. Other kinds of roles and other resumes are untested.
