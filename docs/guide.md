# User guide and API

How each part of the app works, with its API. See the [README](../README.md) for an overview and installation, [Checks](checks.md) for how drafts are checked, and [Evaluation](evaluation.md) for test results.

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
- `POST /jobs/{id}/judge` — ask the judge model about a draft's sentences (see [Judge](checks.md#judge))
- `POST /jobs/{id}/explain` — ask why the judge may have flagged one sentence (see [Judge](checks.md#judge))
- `GET /jobs/{id}/headline` / `PUT /jobs/{id}/headline` — the headline approved for this job (see [Headline focus and left-out lines](checks.md#headline-focus-and-left-out-lines))
- `POST /jobs/{id}/revise` — change one sentence of a draft or letter (see [Reviewing a draft in the side panel](checks.md#reviewing-a-draft-in-the-side-panel))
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

The app does not say whether you meet a requirement, because a test showed that it cannot judge that well enough (see [Scoring checklists](evaluation.md#scoring-checklists)). Its limits:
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

Edit it as described under [Reviewing a draft in the side panel](checks.md#reviewing-a-draft-in-the-side-panel). `POST /jobs/{id}/cover-letter/recheck` with `{"letter": ...}` checks it again without a model call. Export (`POST /jobs/{id}/cover-letter/export`) builds a plain single-column DOCX with your contact details, the date, a "Re:" line with the role, your greeting, the paragraphs, your closing and your name:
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
To use a single model for analysis and drafting, set `OLLAMA_MODEL` and leave `OLLAMA_TAILOR_MODEL` empty. `.env.example` sets the tailor model to gemma4, chosen from [a comparison](evaluation.md#choosing-the-tailor-model). `GET /health` lists the model each step uses, except the judge. Compare candidates for the tailor step with `--compare` before switching.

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
