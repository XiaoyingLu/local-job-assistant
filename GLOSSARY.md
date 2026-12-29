# Local AI Job Assistant

Tailoring one user's resume and cover letters to a job, without claiming anything the user's own sources do not support.

## Language

**Source**:
The master resume or a verified evidence record: the only places a fact about the user may come from.
_Avoid_: Background, context

**Evidence record**:
One piece of the user's work, study or volunteering: one project or occasion with one main activity.
_Avoid_: Experience item, story

**Verified record**:
An evidence record the user did themselves and can tie to a named occasion, worded so that someone who was there would agree, with a known origin for every number. The user's own memory is enough; no document is required.
_Avoid_: Proven, documented

**Application**:
One saved job together with its status, dates, notes, drafts and sent files.
_Avoid_: Tracker entry, submission

**Saved work**:
A job's analysis, resume draft and letter, at most one of each, with the user's edits and choices. A new one replaces the old.
_Avoid_: History, session, versions

**Sent file**:
The exact resume or letter the user says they sent. It is a record, not a source: no claim may be based on it.
_Avoid_: Attachment, exported file, final version

**Watchlist**:
The companies whose job boards the user asked the app to read.
_Avoid_: Feed, subscriptions

**Saved search**:
Words and a country that the user asked the app to look up on a job site.
_Avoid_: Alert, query, subscription

**Found posting**:
An open posting from a watched company's board or a saved search that the user has neither saved nor marked "Not interested", and that is not a double. It is not a job until it is saved.
_Avoid_: Match, recommendation, lead

**Double**:
A posting found by a saved search that a watched company's board has open too, by company and title. Only the board's is listed.
_Avoid_: Duplicate, copy

**Requirement**:
One thing a posting asks the applicant to have, be or be able to do that can be checked by itself, in the posting's own words. "SQL and Tableau" are two; "Python or R" is one.
_Avoid_: Criterion, keyword

**Checklist**:
The requirements of one job's posting, each with source lines that may help and the user's own mark. The app does not say whether a requirement is met.
_Avoid_: Fit view, match, score

**Line that may help**:
A source line the app suggests for a requirement. It is a suggestion, which can be wrong; having none does not mean that the user lacks something.
_Avoid_: Evidence, proof, match

**Mark**:
The user's own answer to one requirement: yes, partly or no. It is not a source: no claim may be based on it.
_Avoid_: Result, rating

**Target role**:
The job title being applied for. It is never by itself a description of the user.
_Avoid_: New role, desired title

**Held title**:
A position title the user has actually had, as the source gives it.
_Avoid_: Current role, real title

**Fixed fact**:
Something a draft never changes for any target role: held titles, employers, dates, numbers, tools, and the size of the user's part in the work.
_Avoid_: Hard fact, immutable

**Reframing**:
Presenting the same facts for a different target role by changing which appear, their order, emphasis or wording. Changing a fixed fact is not reframing.
_Avoid_: Repositioning, rebranding

**Same-activity test**:
The limit on rewording: someone who was there would agree the new phrase describes the same activity, with no added purpose, audience or responsibility.
_Avoid_: Synonym check

**Practice term**:
A phrase that names an established practice of a profession, such as "technical discovery" or "A/B testing". It needs a source that describes that practice.
_Avoid_: Buzzword, jargon

**Borderline rewording**:
A rewording where the work is the same but the new word suggests a different kind of work, such as "analyzed" for "wrote queries to check". It needs a confirmation.
_Avoid_: Soft flag

**Confirmation**:
The user's statement that one word is accurate for one source fact, or that one whole sentence of a draft is accurate. It does not extend to other facts or sentences, and lapses when that source or sentence is edited. Only a borderline rewording, or a flagged sentence for which no word is given, can be confirmed; an unsupported claim is fixed instead.
_Avoid_: Accepted term, whitelist

**Headline focus**:
A few source-supported terms shown after the held title in the headline, approved by the user for one job.
_Avoid_: Tagline, subtitle

**Claim**:
A phrase in a draft that says or implies something about what the user has done, can do or is. A plain wish to do the job's work, a general opinion about fit that names no skill, or a description of the employer is not a claim. Joined activities, each with its own verb and object, are separate claims.
_Avoid_: Statement, assertion

**Unsupported claim**:
A claim the sources do not back: a changed fixed fact, a practice term without a source, an inflating word, or a dropped qualifier that changes what the work was, such as leaving out "coursework".
_Avoid_: Hallucination, error

**Label**:
The words that say in a sentence that its work was study, volunteering or a hobby, such as "as coursework" or "as a side project". Leaving it out is a dropped qualifier.

**Inflating word**:
A word that raises the difficulty, quality, scale or skill level of real work beyond what the source says, such as "complex" or "robust".
_Avoid_: Filler, embellishment

**Flagged phrase**:
Neighbouring flagged words with only small joining words, such as "of" or "and", and no punctuation between them. The same word flagged in two places is two phrases.
_Avoid_: Flag group, hit

**Missed claim**:
An unsupported claim in a sentence that carries no flag. A flag on another sentence of the same passage does not count as catching it.
_Avoid_: False negative

**False flag**:
A flagged sentence that contains no unsupported claim and no borderline rewording. Counted per sentence, however many words in it are flagged.
_Avoid_: Noise, false positive

**Test draft**:
A labelled draft that has not been used to tune the evidence checks. It becomes a tuning draft once a fix is based on it.
_Avoid_: Unseen case, holdout

**Planted error**:
An unsupported claim added to a draft on purpose to test the evidence checks. It is never counted among the claims a model made by itself.
_Avoid_: Synthetic error, injected claim

**Trust bar**:
The limits on missed claims and false flags that the evidence checks must meet, on labelled drafts not used to tune them.
_Avoid_: Accuracy target, quality gate
