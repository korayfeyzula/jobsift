# jobsift

Messy job posts from four sites in, one clean deduplicated record out, with a live view of every step.

![The demo: posts move through the pipeline, one extraction is retried, a worker is killed and its post is taken over, and repeat posts merge into one record](assets/demo.gif)

Job posts come from the public Greenhouse, Lever, Remote OK and Hacker News "Who is hiring" APIs, each in its own format. A queue feeds a pool of workers. Each worker cleans the post, has an extractor fill a strict schema (title, company, level, remote, regions, salary, stack), checks the result, and compares the post with others from the same company so the same job posted on three sites ends up as one record.

## Run it

No model and no API key needed.

```bash
uv sync
uv run uvicorn app.main:app --port 8000
# open http://localhost:8000 and press Play demo
```

**Play demo** takes about 20 seconds and runs on 17 bundled, made-up posts, so it works offline. It feeds posts from four sites, makes one extraction fail once and another fail every time, kills a worker while it holds a post, and shows the takeover. The dots, progress bars and counters are driven by events from the real queue and workers. The failures and the kill are scripted.

You can also break things yourself: kill any worker, raise the failure rate, change the number of workers, slow it down. **Fetch live posts** calls the four public APIs; a source that cannot be reached falls back to its bundled samples.

## What's interesting underneath

- **Queue in SQLite with leases.** A worker claims a task by setting a 6 s lease and renews it while it works. If the worker dies, the renewals stop, the lease runs out and another worker takes the post over. Adding the same post twice is a no-op and results are upserts, so running a post twice is safe.
- **Retries with backoff and a dead letter.** A failed extraction waits 2 s, then 4 s. After 3 tries the post goes to the dead letter list with its error, and one click requeues it. A takeover from a dead worker counts as a try, so a post that keeps killing workers ends up there too, and a worker that lost its lease cannot overwrite the new owner's outcome.
- **Exact copies are caught before extraction.** Posts are hashed after cleaning, so a copy-pasted post costs nothing.
- **Checks after extraction.** A quoted piece of evidence that is not actually in the post is thrown away (and a salary with it). A salary is also dropped if it has no quote containing a number, has no currency and period, or isn't a plausible yearly amount (checked for USD, EUR, GBP, CAD and AUD). The rules and local extractors quote evidence for salary and remote policy (the rules extractor also for one stack item); title and company are not quote-checked.
- **Entity resolution.** Company names are normalised (Inc, GmbH, Ltd, case) and posts are only compared within the same company (blocking). Only titles with the same words after normalising "Sr.", "Fullstack", "Developer" can merge, ignoring brackets and anything after a `|`; region and salary fit are scored on top. A different level (Senior vs Staff) is never merged. Pairs merge at 0.75 with union-find, and the final record takes each field from the most trusted source, with the source shown per field.

## Extractors

| | needs | cost |
|---|---|---|
| **rules** (default) | nothing | free |
| local (optional) | Ollama with a local model (`JOBSIFT_LOCAL_MODEL`, default `qwen4`) | free |
| Claude Haiku (optional) | `ANTHROPIC_API_KEY` | a fraction of a cent per post |

The rules extractor is regexes and word lists. Its least predictable input is the Hacker News header, a free-form `Company | ... | ...` line where the role can be in any position or missing. It picks the first part that names a role and leaves the title empty when none does. On the 205 pipe-style headers in the December 2026 thread it found a title for 172. The rest were left blank. That counts coverage, not accuracy: it was not hand-labelled.

## Evals

`data/fixtures.json` holds 14 hand-labelled posts with traps: "Go" the language vs "Go to our site", German number format (70.000 €), monthly and hourly pay, a prompt injection, "Acme Health" vs "Acme Robotics", and the same company hiring Senior and Staff for similar titles.

The rules extractor scores 100% on field accuracy and on merge precision and recall here. Read that as a regression gate, not a quality claim: the posts are short and I wrote both them and the rules. It should grow with real posts that went wrong.

```bash
uv run pytest -q
uv run python scripts/eval.py rules   # or: local, claude
```

`eval.py` exits non-zero below 85% overall or below 100% merge precision or recall. CI runs the tests and the rules eval on pushes to main and on pull requests.

## Hosting it publicly

```bash
JOBSIFT_PUBLIC=1 uv run uvicorn app.main:app --port 8000 --timeout-graceful-shutdown 2
```

Run one process: the event stream and limits live in memory.

- `JOBSIFT_PUBLIC=1` offers only the rules extractor, so visitors cannot spend API credit or load a model.
- At most 8 workers and 100 live viewers.
- The database keeps 300 posts (`JOBSIFT_MAX_POSTS`); the oldest finished ones are removed to make room.
- Endpoints that add posts, reset, kill or change settings are rate limited, and most are refused while the demo plays.
- Live fetches are cached on disk for an hour.

There are no user accounts: everyone watching shares one queue, so one visitor's reset is everyone's reset.

## Layout

```
app/
  main.py          FastAPI routes, server-sent events stream
  workers.py       worker pool, stages, leases, retries, kill and takeover
  demo.py          the scripted demo and bundled samples
  guard.py         rate limits
  db.py            SQLite posts / tasks / results, atomic claim, size cap
  events.py        in-memory event bus
  sources.py       Greenhouse, Lever, Remote OK, HN fetchers (cached 1 h)
  clean.py         HTML to text, content hash
  header.py        company and title from free-form headers
  extract_rules.py regex extractor
  extract_local.py Ollama extractor (grammar-constrained JSON)
  extract_llm.py   Claude extractor (forced tool call, token cost)
  validate.py      evidence and salary checks
  resolve.py       company/title normalisation, pair scoring, union-find, final record
  evals.py         field accuracy and merge precision/recall
web/               the live page: plain JavaScript and canvas, no build step
scripts/eval.py    CLI eval gate
data/              bundled sample posts and labelled test posts
```

Live posts come from public APIs and may include contact details their authors published. They are stored only in the local database and cache, which are not in git, and each record links back to the original.
