# Multi-pass AI code review for large pull requests

A small, runnable demo of how to review a pull request that is **too big for one careful
read**. Instead of one pass over every file, the review runs as a fixed chain of steps:

1. **One pass per file.** Same review criteria every time, so every file gets the same depth.
2. **One integration pass across the files.** It asks one question: *does the data keep
   its meaning when it moves from one file to the next?*
3. **One verification pass per finding.** Each finding is checked against the code and gets
   a confidence score. High confidence is posted as a PR comment; low confidence goes to a
   person first. **Nothing is dropped.**

A single-pass review runs alongside it as the baseline, so you can compare the two.

The pull request under review is made up: "partial refunds" for a toy online store, 10
changed files. It has a bug planted **between** two files: the refund service now returns
amounts in **cents**, but the support handoff still reads them as **dollars**. Each file is
correct on its own and all 6 tests pass. Together, the ticket asks a person to refund
**$62,600** instead of **$626**.

```powershell
python demo.py all
```

Python 3.10+ and an Anthropic API key. A full run on Claude Sonnet made 50 requests and
cost about $0.42.

## Why split the review?

One pass over many files gives each file only a small share of the model's attention
(**attention dilution**). The first files get detailed comments, later ones get one line or
none, and the same pattern can get a different verdict in two files. A bigger context
window doesn't help: the files already fit. The problem is attention, not space.

Running the steps in a fixed order from code, each feeding the next, is **prompt chaining**.

## What you will see

Output from a real run (trimmed):

```
SINGLE PASS: 10 files in one request
 #  file                                   findings  words of detail
 1  hooks/refund_hook.py                          2               59
 2  notifications/refund_email.py                 0                0
 4  refunds/refund_policy.py                      0                0
 9  tests/test_refund_hook.py                     0                0
    tests/test_refund_service.py:23 [bug] Expected partial refund amount is wrong   <- the test is correct

STEP 1 - PER-FILE PASSES: 10 requests, one per file, same criteria
  refunds/partial_refund.py:24  [bug]  Python round() uses banker's rounding, applied per line
  refunds/shipping_refund.py:14 [risk] Python round() uses banker's rounding for money
  support/handoff.py:17         [bug]  Integer cents formatted as dollars

STEP 2 - INTEGRATION PASS: per-file findings + interface map, no full code
  MISMATCH refunds/refund_service.py -> support/handoff.py: refund['amount'] (integer cents)
  ok       refunds/refund_service.py -> notifications/refund_email.py: refund['amount'] (integer cents)

STEP 3 - VERIFICATION PASS: 38 findings, one request each, threshold 0.85
Posted as PR comments (11)
Sent to a person first (27)
  0.97 hooks/refund_hook.py:28 create_handoff called with a new third argument  (verifier doubts it)
  0.80 support/handoff.py:17 [bug] Integer cents formatted as dollars
38 in, 38 out: nothing dropped.
```

## The three passes

**1. Per-file.** `demo.py` sends each changed file on its own: its diff, the numbered new
version and the team's review criteria. The pass looks only for **local** issues, such as a
missing check for an empty delivery date. Besides findings, it returns the file's
**interface**: what it provides to and takes from other files, with type and unit (cents or
dollars) and whether the value can be empty.

**2. Integration.** One request gets the per-file findings and that interface map, **not the
code**. For every place where data moves between files, it decides whether the data keeps
its meaning and reports only mismatches between files.

**3. Verification.** One request per finding, with the code of the files it names. The
verifier says whether the finding holds and gives a confidence from 0 to 1. The score is
only the model's own claim, so it **routes** findings and does not decide which ones are
true. The threshold comes from evidence: `calibrate` compares past scores with findings
that developers confirmed or dismissed (`history/past_findings.json`), and picks the lowest
threshold where at least 85% of posted comments were real issues.

**Don't** run the review three times and keep only the findings that appear twice: a real
bug that only one run catches would disappear.

## What we learned from real runs

- With only 10 small files, the single pass still caught the planted bugs. The difference
  was depth and accuracy: three files got no comments, and it called a correct test wrong in
  2 runs out of 2. The gap grows with the size of the change.
- The per-file pass caught the cents bug too, because the handoff file has a comment saying
  where the amount comes from. The integration pass marked that flow `MISMATCH`.
- **Each step only knows what the step before handed it.** The cents bug scored 0.80 and was
  sent to a person instead of being posted, because the verifier saw the handoff file but
  not the service that returns cents. The integration pass also reported false mismatches
  when the interface map left something out.
- Results vary from run to run (38 and 41 findings in two runs).

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env      # then put your key in .env
python demo.py files             # no API calls: checks the setup
python demo.py all
```

`demo.py` loads `ANTHROPIC_API_KEY` from `.env` (git-ignored). A variable already set in your
environment wins, and `ant auth login` works too. If PowerShell won't run `Activate.ps1`,
call `.\.venv\Scripts\python.exe demo.py ...` instead.

## Step by step

Each step saves its output in `run/`, and the next step reads it.

```powershell
python demo.py files         # the 10 changed files (no API calls)
python demo.py calibrate     # pick the threshold from past verdicts (no API calls)
python demo.py single        # baseline: all files in one request
python demo.py per-file      # step 1: one request per file
python demo.py integration   # step 2: one request across the files
python demo.py verify        # step 3: score and route each finding
python demo.py compare       # single pass vs multi-pass on the planted problems
python demo.py reset         # delete run/
```

`python demo.py pipeline` runs steps 1 to 3 in order. `calibrate --target 0.9` asks for a
stricter threshold.

## The planted problems

| Problem | Where | Which pass should catch it |
|---|---|---|
| Amount in cents shown as dollars ($62,600 for a $626 refund). All tests pass because the handoff test feeds it dollars. | `refunds/refund_service.py` → `support/handoff.py` | Integration |
| `datetime.fromisoformat(order["delivered_at"])` crashes when there is no delivery date yet | `hooks/refund_hook.py` | Per-file |
| The same `round()` pattern (banker's rounding) in two files | `refunds/partial_refund.py`, `refunds/shipping_refund.py` | Per-file, same verdict in both |

`notifications/refund_email.py` divides by 100 correctly, so the integration pass also has a
flow that does keep its meaning.

## What is real and what is made up

| Part | |
|---|---|
| Every review pass | **Real Claude requests** through the Anthropic Python SDK, with structured outputs (Pydantic schemas) |
| The pull request in `sample_pr/` | Made up, with the problems planted on purpose (`base/` before, `head/` after) |
| `history/past_findings.json` | Made-up past scores and developer verdicts, to show how `calibrate` works |
| Routing, `run/review_comments.md`, `run/human_review.md` | Real files written from the verifier's scores |

## Settings

At the top of `demo.py`:

- `MODEL` (default `claude-sonnet-5-5`) and `PRICE_IN, PRICE_OUT` (USD per million tokens,
  used for the cost printout). Change them together, e.g. `claude-opus-5-5` at 4.00, 20.00.
- `WORKERS`: how many requests run in parallel (default 4).
- `REVIEW_CRITERIA`: the review criteria every pass gets.

Requests use `client.beta.messages.parse()` with `output_config={"effort": ...}` (`medium`
for per-file and verify, `high` for integration), and `fallbacks="default"` so a request the
model declines for policy reasons is retried on a fallback model. If you calibrate for real,
use past scores from the model you run.

## Files

- `demo.py`: the passes, the routing and the CLI
- `sample_pr/`: the pull request under review (never modified)
- `history/past_findings.json`: past scores and verdicts for `calibrate`
- `requirements.txt`, `.env.example`
- `run/` (generated, git-ignored): `single_pass.json`, `per_file.json`, `integration.json`,
  `verified.json`, `threshold.json`, `review_comments.md`, `human_review.md`

## License

MIT
