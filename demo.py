"""Multi-pass code review of a large pull request, with the Anthropic Python SDK.

The lesson: one review pass over many files spreads the model's attention too
thin (attention dilution). Findings get shallow and can contradict each other.
So the CI code splits the review into a fixed chain of steps (prompt chaining):

    1. per-file pass     one request per changed file, same criteria every time
    2. integration pass  one request over the per-file findings + an interface map
    3. verification pass one request per finding: check it against the code and
                         score it; the score routes the finding, nothing is dropped

`single` runs the one-big-pass baseline so you can compare.

Run `python demo.py --help` for the commands. See README.md.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

HERE = Path(__file__).resolve().parent
BASE = HERE / "sample_pr" / "base"  # the code before the PR
HEAD = HERE / "sample_pr" / "head"  # the code after the PR
PR_DESCRIPTION = (HERE / "sample_pr" / "PR.md").read_text(encoding="utf-8")
HISTORY = HERE / "history" / "past_findings.json"
RUN = HERE / "run"  # generated output, safe to delete

MODEL = "claude-sonnet-5-5"
PRICE_IN, PRICE_OUT = 2.00, 10.00  # USD per million tokens for MODEL
WORKERS = 4  # parallel requests for the per-file and verification passes
DEFAULT_THRESHOLD = 0.85  # used when `calibrate` has not been run

# The team's review criteria. Every pass gets exactly this text, which is why
# the same pattern gets the same verdict in every file.
REVIEW_CRITERIA = """\
You review pull requests for ShopAssist, an online store's support backend.

Team review criteria:
1. Correctness: wrong results, unhandled None or empty values, wrong exceptions, off-by-one errors.
2. Money: inside the refunds package every amount is integer cents. Rounding of money must
   be explicit and the same everywhere; say which rounding rule the code uses.
3. Data from events and orders can be missing or empty. Check it before using it.
4. Tests must check the behaviour they claim to check, with realistic data.
5. Ignore style, naming and formatting. Only report what you can tie to a line.

Severity: "bug" = wrong behaviour now; "risk" = goes wrong under realistic input; "nit" = minor.
Be concise: one short title and two or three sentences of detail per finding."""


# --------------------------------------------------------------------------- schemas
# Structured outputs: the SDK turns these Pydantic models into a JSON schema and
# returns a validated instance, so every pass returns short, structured findings.


class Finding(BaseModel):
    file: str = Field(description="Path of the file the finding is in, as given in the prompt")
    line: int = Field(description="Line number in the NEW version of the file")
    severity: Literal["bug", "risk", "nit"]
    title: str
    detail: str
    related_files: list[str] = Field(description="Other files involved; empty for a local issue")


class InterfaceNote(BaseModel):
    direction: Literal["provides", "consumes"]
    symbol: str = Field(description="Function, field or constant, e.g. calculate_refund()['amount']")
    counterpart: str = Field(description="Module on the other side, e.g. refunds.refund_service")
    meaning: str = Field(description="Type, unit and whether it can be None/empty, as this file assumes it")


class FileReview(BaseModel):
    findings: list[Finding]
    interface: list[InterfaceNote]


class SingleReview(BaseModel):
    findings: list[Finding]


class FlowCheck(BaseModel):
    from_file: str
    to_file: str
    data: str = Field(description="What moves between the files, e.g. refund['amount']")
    keeps_meaning: bool
    note: str


class IntegrationReview(BaseModel):
    flows: list[FlowCheck]
    findings: list[Finding]


class Verification(BaseModel):
    holds: bool = Field(description="True if the code really has this problem")
    confidence: float = Field(description="0.0 to 1.0: how sure you are about `holds`")
    evidence: str = Field(description="The lines that prove or disprove the finding")


# --------------------------------------------------------------------------- Claude calls

_client: anthropic.Anthropic | None = None
_usage = {"requests": 0, "input": 0, "output": 0}
_usage_lock = threading.Lock()


def load_dotenv(path: Path = HERE / ".env") -> None:
    """Copy KEY=value lines from .env into the environment. A variable that is
    already set in the environment wins over the file."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.removeprefix("export ").strip()
        os.environ.setdefault(key, value.strip().strip("'\""))


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        load_dotenv()
        # Reads ANTHROPIC_API_KEY, or an `ant auth login` profile.
        _client = anthropic.Anthropic()
    return _client


def ask(prompt: str, schema: type[BaseModel], system: str = REVIEW_CRITERIA, effort: str = "medium"):
    """One request to Claude that must come back as an instance of `schema`."""
    response = client().beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        output_format=schema,
        output_config={"effort": effort},
        # If the model declines for policy reasons, the API retries on its
        # default fallback model inside the same call.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    with _usage_lock:
        _usage["requests"] += 1
        _usage["input"] += response.usage.input_tokens
        _usage["output"] += response.usage.output_tokens
    if response.stop_reason == "refusal":
        raise RuntimeError(f"Claude declined the request: {response.stop_details}")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        raise RuntimeError(f"No usable output (stop_reason={response.stop_reason})")
    return response.parsed_output


def print_usage(step: str) -> None:
    cost = _usage["input"] / 1e6 * PRICE_IN + _usage["output"] / 1e6 * PRICE_OUT
    print(
        f"\n[{step}] running total: {_usage['requests']} requests, {_usage['input']:,} input + "
        f"{_usage['output']:,} output tokens, about ${cost:.2f}"
    )


# --------------------------------------------------------------------------- the PR


def changed_files() -> list[str]:
    """Paths that differ between base and head, sorted the way a PR lists them."""
    paths = {p.relative_to(HEAD).as_posix() for p in HEAD.rglob("*.py")}
    paths |= {p.relative_to(BASE).as_posix() for p in BASE.rglob("*.py")}
    return sorted(p for p in paths if read(BASE, p) != read(HEAD, p))


def read(root: Path, path: str) -> str:
    file = root / path
    return file.read_text(encoding="utf-8") if file.exists() else ""


def diff_of(path: str) -> str:
    old, new = read(BASE, path), read(HEAD, path)
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{path}" if old else "/dev/null",
            tofile=f"b/{path}",
        )
    )


def numbered(path: str) -> str:
    lines = read(HEAD, path).splitlines()
    return "\n".join(f"{i:3d} | {line}" for i, line in enumerate(lines, 1))


def file_block(path: str) -> str:
    return (
        f'<file path="{path}">\n<diff>\n{diff_of(path)}</diff>\n'
        f"<new_version>\n{numbered(path)}\n</new_version>\n</file>"
    )


# --------------------------------------------------------------------------- run/ files


def save(name: str, data) -> None:
    RUN.mkdir(exist_ok=True)
    (RUN / name).write_text(json.dumps(data, indent=2), encoding="utf-8")


def load(name: str, needed_by: str):
    file = RUN / name
    if not file.exists():
        sys.exit(f"run/{name} is missing. Run the step that writes it before `{needed_by}`.")
    return json.loads(file.read_text(encoding="utf-8"))


def show(finding: dict, indent: str = "    ") -> None:
    print(f"{indent}{finding['file']}:{finding['line']} [{finding['severity']}] {finding['title']}")


# --------------------------------------------------------------------------- baseline


def cmd_single(_args) -> None:
    """Baseline: every changed file in ONE request."""
    files = changed_files()
    print(f"SINGLE PASS: {len(files)} files in one request\n")
    prompt = (
        f"<pr_description>\n{PR_DESCRIPTION}</pr_description>\n\n"
        + "\n\n".join(file_block(p) for p in files)
        + "\n\nReview this pull request."
    )
    review = ask(prompt, SingleReview)
    findings = [f.model_dump() for f in review.findings]
    save("single_pass.json", findings)

    print(f"{'#':>2}  {'file':38} findings  words of detail")
    for i, path in enumerate(files, 1):
        mine = [f for f in findings if f["file"] == path]
        words = sum(len(f["detail"].split()) for f in mine)
        print(f"{i:>2}  {path:38} {len(mine):>8}  {words:>15}")
    print("\nFindings:")
    for f in findings:
        show(f)
    print_usage("single")


# --------------------------------------------------------------------------- step 1


def review_one_file(path: str) -> dict:
    prompt = (
        f"<pr_description>\n{PR_DESCRIPTION}</pr_description>\n\n{file_block(path)}\n\n"
        "Review ONLY this file. Report local issues: problems you can see inside this one file.\n"
        "Do not guess about code you cannot see; set related_files to [].\n"
        "Then list this file's interface: what it provides to other modules and what it\n"
        "consumes from them, with the type and unit it assumes (for example cents or dollars)\n"
        "and whether the value can be None or empty."
    )
    review = ask(prompt, FileReview)
    findings = [f.model_dump() | {"file": path} for f in review.findings]
    return {"file": path, "findings": findings, "interface": [n.model_dump() for n in review.interface]}


def cmd_per_file(_args) -> None:
    files = changed_files()
    print(f"STEP 1 - PER-FILE PASSES: {len(files)} requests, one per file, same criteria\n")
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(review_one_file, files))
    save("per_file.json", results)
    for r in results:
        print(f"  {r['file']}: {len(r['findings'])} findings, {len(r['interface'])} interface notes")
        for f in r["findings"]:
            show(f, "      ")
    print_usage("per-file")


# --------------------------------------------------------------------------- step 2


def cmd_integration(_args) -> None:
    per_file = load("per_file.json", "integration")
    print("STEP 2 - INTEGRATION PASS: per-file findings + interface map, no full code\n")

    interface_map = "\n".join(
        f"{r['file']} {n['direction']} {n['symbol']} ({n['counterpart']}): {n['meaning']}"
        for r in per_file
        for n in r["interface"]
    )
    local = "\n".join(
        f"{f['file']}:{f['line']} [{f['severity']}] {f['title']}" for r in per_file for f in r["findings"]
    )
    prompt = (
        f"<pr_description>\n{PR_DESCRIPTION}</pr_description>\n\n"
        f"<interface_map>\n{interface_map}\n</interface_map>\n\n"
        f"<per_file_findings>\n{local}\n</per_file_findings>\n\n"
        "Each file has already been reviewed on its own. Your job is the bugs that live\n"
        "BETWEEN files. Ask one question for every place where data moves from one file\n"
        "to another: does the data keep its meaning (type, unit, None/empty, field name)?\n"
        "List each flow you checked. Report a finding only for a mismatch between files;\n"
        "do not repeat the per-file findings. Put the file where the wrong result shows up\n"
        "in `file` and the other files in `related_files`."
    )
    review = ask(prompt, IntegrationReview, effort="high")
    result = {"flows": [x.model_dump() for x in review.flows], "findings": [f.model_dump() for f in review.findings]}
    save("integration.json", result)

    print("Flows checked:")
    for flow in result["flows"]:
        mark = "ok      " if flow["keeps_meaning"] else "MISMATCH"
        print(f"  {mark} {flow['from_file']} -> {flow['to_file']}: {flow['data']}")
    print("\nCross-file findings:")
    for f in result["findings"]:
        show(f)
        print(f"      also: {', '.join(f['related_files'])}")
    print_usage("integration")


# --------------------------------------------------------------------------- step 3


def verify_one(finding: dict) -> dict:
    files = [finding["file"], *finding.get("related_files", [])]
    code = "\n\n".join(f'<file path="{p}">\n{numbered(p)}\n</file>' for p in files if read(HEAD, p))
    prompt = (
        f"{code}\n\n<finding>\n{json.dumps(finding, indent=2)}\n</finding>\n\n"
        "A reviewer reported this finding. Check it against the code above, line by line.\n"
        "Decide whether the problem is real, and give a confidence from 0.0 to 1.0.\n"
        "Use a low confidence when it depends on code or data you cannot see."
    )
    check = ask(prompt, Verification)
    return finding | {
        "holds": check.holds,
        "confidence": max(0.0, min(1.0, check.confidence)),
        "evidence": check.evidence,
    }


def current_threshold() -> float:
    file = RUN / "threshold.json"
    if file.exists():
        return json.loads(file.read_text(encoding="utf-8"))["threshold"]
    print(f"(no run/threshold.json yet, using the default {DEFAULT_THRESHOLD}; run `calibrate` to set it from evidence)")
    return DEFAULT_THRESHOLD


def cmd_verify(_args) -> None:
    per_file = load("per_file.json", "verify")
    integration = load("integration.json", "verify")
    findings = [f | {"pass": "per-file"} for r in per_file for f in r["findings"]]
    findings += [f | {"pass": "integration"} for f in integration["findings"]]
    threshold = current_threshold()
    print(f"STEP 3 - VERIFICATION PASS: {len(findings)} findings, one request each, threshold {threshold}\n")

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        checked = list(pool.map(verify_one, findings))

    # Routing. The score is the model's own claim, so it only decides WHERE a
    # finding goes. Nothing is dropped: low confidence means a person looks first.
    posted = [f for f in checked if f["holds"] and f["confidence"] >= threshold]
    to_human = [f for f in checked if f not in posted]
    save("verified.json", {"threshold": threshold, "posted": posted, "human_review": to_human})
    write_markdown(posted, to_human, threshold)

    print(f"Posted as PR comments ({len(posted)}):")
    for f in sorted(posted, key=lambda f: -f["confidence"]):
        print(f"  {f['confidence']:.2f}", end="")
        show(f, " ")
    print(f"\nSent to a person first ({len(to_human)}):")
    for f in sorted(to_human, key=lambda f: -f["confidence"]):
        flag = "" if f["holds"] else "  (verifier doubts it)"
        print(f"  {f['confidence']:.2f}", end="")
        show(f | {"title": f["title"] + flag}, " ")
    print(f"\n{len(checked)} in, {len(posted) + len(to_human)} out: nothing dropped.")
    print("Wrote run/review_comments.md and run/human_review.md")
    print_usage("verify")


def write_markdown(posted: list[dict], to_human: list[dict], threshold: float) -> None:
    def block(f: dict) -> str:
        also = f" (also {', '.join(f['related_files'])})" if f.get("related_files") else ""
        return (
            f"### {f['file']}:{f['line']}{also}\n"
            f"**{f['severity']}** - {f['title']} - confidence {f['confidence']:.2f}, {f['pass']} pass\n\n"
            f"{f['detail']}\n\n> Verifier: {f['evidence']}\n"
        )

    (RUN / "review_comments.md").write_text(
        f"# Review comments (confidence >= {threshold})\n\n" + "\n".join(block(f) for f in posted),
        encoding="utf-8",
    )
    (RUN / "human_review.md").write_text(
        f"# For a person to check first (confidence < {threshold} or verifier doubts it)\n\n"
        + "\n".join(block(f) for f in to_human),
        encoding="utf-8",
    )


# --------------------------------------------------------------------------- threshold


def cmd_calibrate(args) -> None:
    """Pick the routing threshold from past scores and developer outcomes. No API calls."""
    history = json.loads(HISTORY.read_text(encoding="utf-8"))["findings"]
    total_confirmed = sum(h["developer_outcome"] == "confirmed" for h in history)
    print(f"CALIBRATE: {len(history)} past findings, {total_confirmed} confirmed by developers")
    print(f"Target: at least {args.target:.0%} of posted comments are real issues\n")
    print("threshold  posted  real  precision  real issues routed to a person")

    chosen = None
    for t in [x / 100 for x in range(50, 100, 5)]:
        posted = [h for h in history if h["confidence"] >= t]
        real = sum(h["developer_outcome"] == "confirmed" for h in posted)
        precision = real / len(posted) if posted else 1.0
        if chosen is None and precision >= args.target:
            chosen = t
        mark = "  <- chosen" if chosen == t else ""
        print(f"   {t:.2f}    {len(posted):>5} {real:>5}     {precision:>5.0%}   {total_confirmed - real:>6}{mark}")

    chosen = chosen if chosen is not None else 0.95
    save("threshold.json", {"threshold": chosen, "target_precision": args.target, "source": str(HISTORY.name)})
    print(f"\nSaved threshold {chosen} to run/threshold.json.")
    print("Real issues below the threshold are not lost: they go to a person instead of being posted.")


# --------------------------------------------------------------------------- compare


# Keyword checks for the three things the lesson talks about. They are rough
# (plain text search), so read the findings too.
def mentions(findings: list[dict], file_part: str, *words: str) -> bool:
    for f in findings:
        files = [f["file"], *f.get("related_files", [])]
        text = (f["title"] + " " + f["detail"]).lower()
        if any(file_part in p for p in files) and all(w in text for w in words):
            return True
    return False


def cmd_compare(_args) -> None:
    single = load("single_pass.json", "compare")
    per_file = [f for r in load("per_file.json", "compare") for f in r["findings"]]
    multi = per_file + load("integration.json", "compare")["findings"]

    rows = [
        ("cents bug: handoff prints cents as dollars", "handoff", ("cent",)),
        ("empty delivered_at not checked in the hook", "refund_hook", ("delivered_at",)),
        ("round() flagged in partial_refund.py", "partial_refund", ("round",)),
        ("round() flagged in shipping_refund.py", "shipping_refund", ("round",)),
    ]
    print(f"{'check (keyword match)':46} single  multi-pass")
    for label, file_part, words in rows:
        a = "yes" if mentions(single, file_part, *words) else "no"
        b = "yes" if mentions(multi, file_part, *words) else "no"
        print(f"{label:46} {a:>6}  {b:>10}")
    print(f"\n{'total findings':46} {len(single):>6}  {len(multi):>10}")


# --------------------------------------------------------------------------- misc


def cmd_pipeline(args) -> None:
    """The CI chain: fixed order, each step feeds the next."""
    cmd_per_file(args)
    print("\n" + "=" * 78 + "\n")
    cmd_integration(args)
    print("\n" + "=" * 78 + "\n")
    cmd_verify(args)


def cmd_all(args) -> None:
    cmd_calibrate(args)
    print("\n" + "=" * 78 + "\n")
    cmd_single(args)
    print("\n" + "=" * 78 + "\n")
    cmd_pipeline(args)
    print("\n" + "=" * 78 + "\n")
    cmd_compare(args)


def cmd_files(_args) -> None:
    for i, path in enumerate(changed_files(), 1):
        status = "new" if not read(BASE, path) else "changed"
        print(f"{i:>2}  {status:8} {path}")


def cmd_reset(_args) -> None:
    shutil.rmtree(RUN, ignore_errors=True)
    print("Deleted run/")


COMMANDS = {
    "files": (cmd_files, "list the changed files in the sample PR (no API calls)"),
    "single": (cmd_single, "baseline: review all files in one request"),
    "per-file": (cmd_per_file, "step 1: one request per file"),
    "integration": (cmd_integration, "step 2: one request across the files"),
    "calibrate": (cmd_calibrate, "pick the confidence threshold from history (no API calls)"),
    "verify": (cmd_verify, "step 3: check and score each finding, then route it"),
    "pipeline": (cmd_pipeline, "steps 1-3 in a fixed order (prompt chaining)"),
    "compare": (cmd_compare, "single pass vs multi-pass on the planted problems"),
    "all": (cmd_all, "calibrate, single, pipeline, compare"),
    "reset": (cmd_reset, "delete run/"),
}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=COMMANDS, help=" | ".join(f"{k}: {v[1]}" for k, v in COMMANDS.items()))
    parser.add_argument("--target", type=float, default=0.85, help="calibrate: wanted precision (default 0.85)")
    args = parser.parse_args()
    no_login = "Not signed in to the Claude API. Run `ant auth login` or set ANTHROPIC_API_KEY."
    try:
        COMMANDS[args.command][0](args)
    except anthropic.AuthenticationError:
        sys.exit(no_login)
    except TypeError as e:
        if "authentication method" not in str(e):  # the SDK found no credentials at all
            raise
        sys.exit(no_login)
    except anthropic.APIConnectionError:
        sys.exit("Could not reach the Claude API. Check your network.")
    except anthropic.APIStatusError as e:
        sys.exit(f"Claude API error {e.status_code}: {e.message}")


if __name__ == "__main__":
    main()
