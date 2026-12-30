# Checks

How drafts are written from your sources, and how each sentence is checked. What these checks catch and miss is measured in [Evaluation](evaluation.md).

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
- In a prototype on a 16 GB M3, judging took about 25 s for a resume draft and 60 s for a letter, plus loading the model. Why it stays: see [Results on unseen drafts](evaluation.md#results-on-unseen-drafts).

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
