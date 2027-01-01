# Evaluation

How the app is tested, and every result so far, including the tests that failed. The [README](../README.md) has a summary.

## Bundled cases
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

### Labels by a second person
`evals/second_labeller.py` draws 40 sentences from a labelled set, shows them in the browser next to their sources without the labels, and compares the answers:
```bash
python -m evals.second_labeller draw evals/cases/private/unseen_2 evals/cases/private/second_labels
python -m evals.second_labeller label evals/cases/private/second_labels
python -m evals.second_labeller score evals/cases/private/second_labels
```
The sample has 16 sentences that Claude labelled as unsupported, 8 as borderline and 16 without a label. Planted errors, and sentences whose uncertain label a person had decided before, are left out. `evals/second_labels.sha256` holds the checksums of the sample, Claude's labels and the answers, which stay local.

**In the one trial, on 2026-12-30, the two hardly agreed.**

| | Same label | Cohen's kappa |
|---|---|---|
| Unsupported, borderline or supported | 15 of 40 | 0.01 |
| Unsupported, or not | 24 of 40 | 0.11 |

A kappa of 0 is what chance would give, and 1 is full agreement. The largest group of the 25 differences is 14 with a borderline label on one side; the two never chose it for the same sentence. In 5 others, the draft leaves out that the work was study or volunteering. The trial does not show which labels are right. The person decided not to use their own, so every result on this page rests on Claude's labels.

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

### Drafts by a frontier model
**Asked plainly, Claude Opus 5.6 still made unsupported claims, about two per application. With this app's prompts it made none. The checks are too noisy to use on its plain drafts.** Measured on 2026-12-31 with the 12 resume-and-letter pairs of the second unseen set: the same two fictional candidates and postings, with new drafts from Claude.

| Drafts | Sentences | Unsupported | Caught | False flags | Supported sentences flagged |
|---|---|---|---|---|---|
| Claude, asked in a few ordinary words | 369 | 27 | 25 | 279 | 84% |
| The same, citing records (added afterwards) | 369 | 27 | 25 | 241 | 73% |
| Claude, with the app's prompts | 255 | 0 | – | 27 | 11% |
| gemma4, with the app's prompts | 218 | 5 | 2 | 10 | 5% |

"Unsupported" counts sentences with at least one unsupported claim, and "Caught" those flagged by a check or the judge. [All 32 are listed](frontier-claims.md) with the reason for each.

- **The claims are small.** None invents an employer, a tool or a number. They stretch what is there: "explaining data to customers, call centre staff and operations managers" for one demo to customers, or "changes chosen with a product owner" where the product owner chose. Of the 27, 23 are in summaries and letters.
- **The prompts did more than the checks.** The app's prompts have the model restate source facts, and its letters use chosen facts only. That left nothing to catch.
- **Catching 25 of 27 means little here.** The checks and the judge flagged 85% of all sentences in the plain drafts, so flagging at random would have caught about as many. About 1 flag in 12 was right. Many false flags are on sentences that restate nothing, such as "I have not held a presales position", which the checks were not made for.
- **The cut-offs, fixed before any draft was made, were not good enough.** By them (at least 12 unsupported, at least 80% caught) the checks are "still useful with frontier models", but "cost more attention than they save". The first half should have asked for more than chance would catch, so it is not claimed here.
- **One cause was the test itself.** Plain drafts name no records, so the checks compared their bullets with resume lines only. The second row, added after the result was seen, lets each passage cite the record that the checks match it with. It helps, but not enough.

Limits: Claude wrote these drafts and labelled them. The labellers did not know who wrote a draft, but the app's fixed opening and closing sentences set two of the three sets apart. The two passes agreed on 835 of 842 sentences (kappa 0.92), which shows that one model is consistent, not that it is right; in the [trial above](#labels-by-a-second-person) a person hardly agreed with Claude. There are two candidates, one frontier model and one run. No agent product was tested. The checks were changed after the second unseen set was first scored, so the gemma4 row is not unseen; Claude's drafts are.

`evals/frontier.py` holds the prompts, the measure and the cut-offs, and says how to run it. `evals/frontier_1_labels.sha256` holds the checksums of the drafts and labels, made before any check result was seen.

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
`evals/fit_test.py` compares the [checklists](guide.md#checklist) of fictional candidates with labels:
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
