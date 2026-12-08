# Independent end-to-end evaluation

The development sets (`evaluation/*_cases.json`) were written by the same author as the system, so they cannot show that it works on
someone else's questions. This folder is the start of an answer. It asks real questions of the running system and checks the **whole
answer**, not just retrieval:

| Measure | Question it answers |
|---|---|
| router consulted the right clouds | did it look in the right documentation? |
| a cited source from the right place | does a citation point at the expected page? |
| answer has the expected facts | does the text contain the facts a correct answer must contain? |
| unanswerable: said so, no invention | for a question about a service that does not exist, did it decline instead of making something up? |
| wrongly said "I don't know" | did it refuse a question it could have answered? |
| cited sentences backed by source | for each sentence with a `[n]` marker, is it supported by the page `[n]` points at? (`src/adaptive_router/groundedness.py`) |

## What the support check is, and is not

It is deterministic and cheap (no second model). A cited sentence is "backed" when every code name in backticks, every number and at
least 55% of its content words appear in the cited page's text. That catches invented method names, invented numbers and sentences about
something the page does not mention. It **cannot read meaning**: a sentence that reverses the page's meaning with the same words passes,
and a correct paraphrase can fail (a test pins this limit). Read its "unbacked" list by hand; the report prints it.
"Backed" means "has a source behind it", not "is true".

## Running it

```powershell
.\.venv\Scripts\python evaluation\independent\run.py --validate      # schema, duplicates, overlap with the dev sets (no server needed)
.\.venv\Scripts\python evaluation\independent\run.py                 # needs the API on :8000 and Ollama; ~10 minutes
.\.venv\Scripts\python evaluation\independent\run.py --only az-01,no-01 --cards
```

Results are written to `last_run.json`. The report is split by `author`, with Wilson 95% confidence intervals: with about 40 questions
the intervals are wide, and you should quote them.

## Adding your own questions (this is the point)

Every question has `"author": "human"` or `"assistant"`. **Today all 40 are `assistant`**, written by the AI that helped build Atlas, from
the documentation, before the first run, and not changed after seeing results. That is better than nothing, not independent. The
`human` row of the report stays empty until a person adds questions, and that row is the number worth quoting.

Rules, so the number means something:

1. **Write the question first, from your own head or a real problem you had.** Do not look at what Atlas answers, and do not copy phrasing
   from the docs or from other questions here.
2. **Do not edit a question after seeing the result** (you may fix a typo or a wrong expectation, and say so in the commit).
3. Add the fields below, then run `--validate`.

```json
{"id": "hu-01", "author": "human", "kind": "howto",
 "query": "my upload keeps failing with a 403 when I use a SAS token, what should I check?",
 "clouds": ["azure"],
 "sources": ["learn.microsoft.com"],
 "mentions": [["permission", "signed permissions", "sp="], ["expiry", "expired", "se="]]}
```

* `kind`: `howto`, `concept`, `troubleshoot`, `lookup`, `compare` or `unanswerable`.
* `clouds`: the clouds a good answer must consult (`azure`, `aws`, `gcp`); empty means "not scored". `"only": false` means "at least these".
* `sources`: substrings that must all appear in some citation URL.
* `mentions`: a list of groups; every group needs at least one of its alternatives in the answer (case-insensitive). Write the facts a correct
  answer cannot avoid, not one particular wording.
* `"expect": "abstain"`: for a service or feature that does not exist; the answer must say it cannot help and must not invent.
