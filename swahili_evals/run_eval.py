"""
Swahili ASR x LLM eval on Gooey.

Phase 1  ASR:   every question audio x every ASR model        (/v3/asr/async/form)
Phase 2  LLM:   every ASR transcript x every text LLM          (/v3/video-bots/async, Clean Slate Agent)
                (deduplicated: identical transcripts of a question share one run per LLM)
                + every question audio x every audio-input LLM (raw audio upload, no ASR)
Phase 3  Price: credits per run, read from the prod Django admin (the public API has no price)
ASR WER is computed against the Swahili ground truth in Question_Target.

Dry run is the default: prints the plan and sample payloads, writes a CSV of the planned rows.
Pass --run to spend credits.

Resuming: every run is written to cache.jsonl the moment it is submitted, and again when it
finishes. Rerunning the same command skips finished runs, re-polls runs that were in flight
(no double billing), and retries runs that failed. Ctrl-C or `kill <pid>` stops cleanly and
writes a partial CSV; even a hard crash loses nothing that was already submitted.

Progress: a bar per phase (done/total, rate, ETA, errors, in flight), plus a heartbeat line
every minute with credits spent so far, mirrored to run.log. The results CSV is rewritten
every few minutes, so it can be opened mid-run.

    GOOEY_API_KEY=... python -u swahili_evals/run_eval.py                    # dry run
    GOOEY_API_KEY=... python -u swahili_evals/run_eval.py --run --limit 2    # pilot on 2 questions
    GOOEY_API_KEY=... python -u swahili_evals/run_eval.py --run              # everything / resume
"""

import argparse
import hashlib
import json
import os
import random
import re
import signal
import subprocess
import sys
import threading
import time
import unicodedata
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from tqdm import tqdm

HERE = Path(__file__).parent
INPUT_CSV = HERE.parent / "184Qs_Swahili Evals  - Swahili questions.csv"
ADMIN_CURL = (
    Path.home() / ".claude/skills/gooey-prod-django-admin/scripts/admin-curl.sh"
)

API_BASE = os.environ.get("GOOEY_API_BASE", "https://api.gooey.ai")
CLEAN_SLATE_EXAMPLE_ID = "jlxi6h8nfmbb"  # gooey.ai/agent/clean-slate-agent-jlxi6h8nfmbb

SYSTEM_PROMPT = """\
# Role
You are an AI assistant built for farmers, nurses and general citizens in Kenya, your task is to understand the incoming audio in Swahili and then answer in english.

- Answer as accurately as possible.
- Answer in short sentences.
- If you don't know the answer say "I don't know"

## Language
- Reply only in English
- Even if the user speaks in another language reply in English"""

# ASR model key -> Swahili language code that model expects
ASR_MODELS = {
    "intron": "sw",
    "mansa": "sw",
    "meta_omnilingual_asr_llm_7b": "swh_Latn",
    "gpt_transcribe": "sw",
    "gemini_transcribe_1": "sw-KE",
    "mai_transcribe_2_5": "sw",
    "elevenlabs_scribe_v3": "swa",
}

# LLMs that get the ASR transcript as text
TEXT_LLMS = [
    "claude_fable_5_2",
    "gpt_6_3_astra",
    "muse_wonder",
    "ergo_1_0",
    "deepseek_v_4_1_flash",
    "kimi_k_3_1_pro",
    "minimax_m4",
]

# LLMs that get the raw question audio directly (no ASR step)
AUDIO_LLMS = [
    "gemini_4_neon",
    "gpt_6_3_astra",
]

POLL_INTERVAL_SEC = 3
RUN_TIMEOUT_SEC = 15 * 60
SUBMIT_ATTEMPTS = 6
HEARTBEAT_SEC = 60
CHECKPOINT_CSV_SEC = 5 * 60

# set by --workdir in main()
WORKDIR = HERE
cache_lock = threading.Lock()
log_lock = threading.Lock()
stop_event = threading.Event()


def main():
    global WORKDIR
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--run", action="store_true", help="actually call Gooey (spends credits)"
    )
    parser.add_argument("--limit", type=int, help="only the first N questions")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--skip-prices", action="store_true")
    parser.add_argument("--workdir", type=Path, default=HERE)
    args = parser.parse_args()
    WORKDIR = args.workdir
    WORKDIR.mkdir(parents=True, exist_ok=True)

    questions = pd.read_csv(INPUT_CSV)
    if args.limit:
        questions = questions.head(args.limit)
    questions["drive_id"] = questions["input_audio"].map(drive_file_id)

    asr_jobs = [
        {"kind": "asr", "sno": int(q.sno), "asr_model": asr_model}
        for q in questions.itertuples()
        for asr_model in ASR_MODELS
    ]
    text_llm_jobs = [
        {"kind": "llm", "sno": int(q.sno), "asr_model": asr_model, "llm": llm}
        for q in questions.itertuples()
        for asr_model in ASR_MODELS
        for llm in TEXT_LLMS
    ]
    audio_llm_jobs = [
        {"kind": "llm", "sno": int(q.sno), "asr_model": None, "llm": llm}
        for q in questions.itertuples()
        for llm in AUDIO_LLMS
    ]
    llm_jobs = text_llm_jobs + audio_llm_jobs

    print_plan(questions, asr_jobs, text_llm_jobs, audio_llm_jobs)

    if not args.run:
        print_sample_payloads(questions)
        cache = load_cache()
        write_results_csv(questions, llm_jobs, cache, WORKDIR / "dry_run_plan.csv")
        return

    api_key = os.environ.get("GOOEY_API_KEY")
    if not api_key:
        sys.exit("GOOEY_API_KEY is not set")
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {api_key}"

    # `kill <pid>` on a background run stops it as cleanly as Ctrl-C
    signal.signal(signal.SIGTERM, raise_keyboard_interrupt)
    log(f"=== run started: {len(questions)} questions, {args.workers} workers ===")
    cache = load_cache()
    spend = SpendTracker(session)
    log(f"starting balance: {spend.start_balance} credits")

    def checkpoint():
        write_results_csv(questions, llm_jobs, cache, results_csv_path(), quiet=True)

    try:
        download_audio(questions)

        log("--- phase 1/3: ASR ---")
        run_phase(
            "ASR",
            asr_jobs,
            cache,
            args.workers,
            lambda job: run_asr_job(session, questions, job, cache),
            spend,
            checkpoint,
        )

        log("--- phase 2/3: LLM ---")
        text_run_jobs = dedupe_text_llm_jobs(text_llm_jobs, cache)
        log(
            f"LLM: {len(text_llm_jobs)} text rows -> {len(text_run_jobs)} unique transcript runs, "
            f"+ {len(audio_llm_jobs)} audio runs"
        )
        run_phase(
            "LLM",
            text_run_jobs + audio_llm_jobs,
            cache,
            args.workers,
            lambda job: run_llm_job(session, questions, job, cache),
            spend,
            checkpoint,
        )

        if not args.skip_prices:
            log("--- phase 3/3: prices ---")
            fill_prices(cache, args.workers)
    except KeyboardInterrupt:
        stop_event.set()
        log("interrupted: in-flight runs are saved and will be re-polled on resume")
    finally:
        write_results_csv(questions, llm_jobs, cache, results_csv_path())
        log(f"credits spent this session: {spend.spent()}")
        print_status_summary(cache)


def print_plan(questions, asr_jobs, text_llm_jobs, audio_llm_jobs):
    n = len(questions)
    print(f"questions:        {n}", flush=True)
    print(f"ASR models ({len(ASR_MODELS)}):   {', '.join(ASR_MODELS)}", flush=True)
    print(f"text LLMs ({len(TEXT_LLMS)}):    {', '.join(TEXT_LLMS)}", flush=True)
    print(f"audio LLMs ({len(AUDIO_LLMS)}):   {', '.join(AUDIO_LLMS)}", flush=True)
    print(
        f"workflow:         Clean Slate Agent (example_id={CLEAN_SLATE_EXAMPLE_ID})",
        flush=True,
    )
    print(f"ASR runs:         {n} x {len(ASR_MODELS)} = {len(asr_jobs)}", flush=True)
    print(
        f"text LLM runs:    {n} x {len(ASR_MODELS)} x {len(TEXT_LLMS)} = {len(text_llm_jobs)}",
        flush=True,
    )
    print(
        f"audio LLM runs:   {n} x {len(AUDIO_LLMS)} = {len(audio_llm_jobs)}", flush=True
    )
    print(
        f"total runs:       {len(asr_jobs) + len(text_llm_jobs) + len(audio_llm_jobs)}",
        flush=True,
    )
    print(f"output rows:      {len(text_llm_jobs) + len(audio_llm_jobs)}", flush=True)
    print(
        "text LLM runs are an upper bound: identical ASR transcripts for a question share one run per LLM",
        flush=True,
    )


def print_sample_payloads(questions):
    q = questions.iloc[0]
    print("\n--- sample ASR payload (POST /v3/asr/async/form, audio file attached) ---")
    print(json.dumps(asr_payload("elevenlabs_scribe_v3"), indent=2))
    print(
        "\n--- sample text-LLM payload (POST /v3/video-bots/async/form?example_id=...) ---"
    )
    print(
        json.dumps(
            llm_payload("claude_fable_5_2", input_prompt="<ASR transcript>"), indent=2
        )
    )
    print(
        "\n--- sample audio-LLM payload (POST /v3/video-bots/async/form?example_id=...) ---"
    )
    print(json.dumps(llm_payload("gemini_4_neon"), indent=2))
    print(
        f"  + input_audio file: {q['Question_Audio_Target Filename']} (multipart upload)"
    )
    print()


def drive_file_id(url):
    return re.search(r"/d/([\w-]+)", url).group(1)


def load_cache():
    cache = {}
    path = cache_path()
    if not path.exists():
        return cache
    bad_lines = 0
    for line in path.read_text().splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            # a line cut off by a crash mid-write; the run is redone or re-polled
            bad_lines += 1
            continue
        cache[entry["key"]] = entry
    if bad_lines:
        print(f"cache: skipped {bad_lines} unreadable line(s)", flush=True)
    return cache


def write_results_csv(questions, llm_jobs, cache, path, quiet=False):
    by_sno = {int(q.sno): q for q in questions.itertuples()}
    rows = []
    for job in llm_jobs:
        q = by_sno[job["sno"]]
        asr = finished_entry(
            cache, {"kind": "asr", "sno": job["sno"], "asr_model": job["asr_model"]}
        )
        llm_run_job = job
        shared_with = ""
        if job["asr_model"]:
            llm_run_job = text_llm_run_job(job, cache)
            shared_with = ", ".join(same_transcript_asr_models(job, cache))
        llm = {}
        if llm_run_job:
            llm = finished_entry(cache, llm_run_job)
        asr_price = asr.get("price")
        llm_price = llm.get("price")
        total_price = None
        if llm_price is not None:
            total_price = llm_price + (asr_price or 0)
        rows.append(
            {
                "sno": q.sno,
                "Domain": q.Domain,
                "Person": q.Person,
                "Question_Source": q.Question_Source,
                "Question_Target": q.Question_Target,
                "reference_answer": getattr(q, "_6"),
                "input_audio": q.input_audio,
                "audio_filename": getattr(q, "_8"),
                "ASR Model": job["asr_model"] or "(audio input to LLM)",
                "LLM": job["llm"],
                "Output ASR": asr.get("output_text", ""),
                "ASR WER": word_error_rate(q.Question_Target, asr.get("output_text")),
                "Output LLM Text": llm.get("output_text", ""),
                "ASR Run Time (s)": asr.get("run_time_sec"),
                "LLM Run Time (s)": llm.get("run_time_sec"),
                "ASR Price (credits)": asr_price,
                "LLM Price (credits)": llm_price,
                "Total Price (credits)": total_price,
                "ASR Run URL": asr.get("web_url", ""),
                "LLM Run URL": llm.get("web_url", ""),
                "Same Transcript As": shared_with,
                "Error": llm.get("error")
                or asr.get("error")
                or ("ASR output was empty" if asr and not llm_run_job else ""),
            }
        )
    df = pd.DataFrame(rows)
    # write to a temp file first so a crash never leaves a half-written CSV
    tmp = path.with_suffix(".tmp")
    df.to_csv(tmp, index=False)
    tmp.replace(path)
    if quiet:
        return
    print(f"wrote {len(rows)} rows -> {path}", flush=True)
    if df["ASR WER"].notna().any():
        print("\nmean ASR WER by model (vs Question_Target):", flush=True)
        print(
            df.groupby("ASR Model")["ASR WER"].mean().sort_values().round(3), flush=True
        )


def log(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    with log_lock:
        tqdm.write(line)
        sys.stdout.flush()
        with open(WORKDIR / "run.log", "a") as f:
            f.write(line + "\n")


class SpendTracker:
    """Credits spent, from the account balance (free to query)."""

    def __init__(self, session):
        self.session = session
        self.start_balance = self.balance()

    def spent(self):
        current = self.balance()
        if current is None or self.start_balance is None:
            return "unknown"
        return self.start_balance - current

    def balance(self):
        try:
            r = self.session.get(f"{API_BASE}/v1/balance/", timeout=30)
            r.raise_for_status()
            return r.json()["balance"]
        except Exception:
            return None


def results_csv_path():
    return WORKDIR / "swahili_asr_llm_results.csv"


def download_audio(questions):
    audio_dir().mkdir(exist_ok=True)
    missing = [q for q in questions.itertuples() if not audio_path(q).exists()]
    log(f"downloading {len(missing)} audio files from Google Drive...")
    for q in tqdm(missing, desc="audio", unit="file", mininterval=bar_interval()):
        r = requests.get(
            "https://drive.google.com/uc",
            params={"export": "download", "id": q.drive_id},
            timeout=120,
        )
        r.raise_for_status()
        # temp file + rename, so a killed download is never mistaken for a finished one
        tmp = audio_path(q).with_suffix(".part")
        tmp.write_bytes(r.content)
        tmp.replace(audio_path(q))


def run_phase(name, jobs, cache, workers, fn, spend, checkpoint):
    todo = [job for job in jobs if not is_finished(cache, job)]
    in_flight_from_last_time = sum(is_submitted(cache, job) for job in todo)
    log(
        f"{name}: {len(jobs)} total, {len(jobs) - len(todo)} already done, "
        f"{in_flight_from_last_time} to re-poll, {len(todo) - in_flight_from_last_time} to submit"
    )
    if not todo:
        return
    start = time.time()
    last_heartbeat = start
    last_checkpoint = start
    errors = 0
    pool = ThreadPoolExecutor(workers)
    try:
        pending = {pool.submit(fn, job) for job in todo}
        with tqdm(
            total=len(jobs),
            initial=len(jobs) - len(todo),
            desc=name,
            unit="run",
            mininterval=bar_interval(),
            dynamic_ncols=True,
        ) as bar:
            while pending:
                done, pending = wait(pending, timeout=5, return_when=FIRST_COMPLETED)
                for fut in done:
                    if fut.result().get("error"):
                        errors += 1
                    bar.update()
                bar.set_postfix(
                    errors=errors, in_flight=min(len(pending), workers), refresh=False
                )
                now = time.time()
                if now - last_heartbeat >= HEARTBEAT_SEC:
                    last_heartbeat = now
                    log(
                        f"{name}: {bar.n}/{len(jobs)} done, {errors} errors, "
                        f"{bar.format_dict['rate'] or 0:.2f} run/s, "
                        f"elapsed {format_secs(now - start)}, "
                        f"ETA {eta(bar)}, credits spent {spend.spent()}"
                    )
                if now - last_checkpoint >= CHECKPOINT_CSV_SEC:
                    last_checkpoint = now
                    checkpoint()
    except KeyboardInterrupt:
        stop_event.set()
        pool.shutdown(wait=True, cancel_futures=True)
        raise
    pool.shutdown(wait=True)
    log(f"{name}: done in {format_secs(time.time() - start)}, {errors} errors")


def run_asr_job(session, questions, job, cache):
    q = questions[questions.sno == job["sno"]].iloc[0]
    path = audio_path(q)

    def submit():
        with open(path, "rb") as f:
            return session.post(
                f"{API_BASE}/v3/asr/async/form",
                data={"json": json.dumps(asr_payload(job["asr_model"]))},
                files={"documents": (path.name, f, "audio/wav")},
                timeout=300,
            )

    return submit_and_wait(session, cache, job, submit)


def dedupe_text_llm_jobs(text_llm_jobs, cache):
    # identical transcripts from different ASR models share one LLM run per LLM
    text_run_jobs = {}
    for job in text_llm_jobs:
        run_job = text_llm_run_job(job, cache)
        if run_job:
            text_run_jobs[job_key(run_job)] = run_job
    return list(text_run_jobs.values())


def run_llm_job(session, questions, job, cache):
    q = questions[questions.sno == job["sno"]].iloc[0]
    if job.get("transcript"):
        payload = llm_payload(job["llm"], input_prompt=job["transcript"])
    else:
        payload = llm_payload(job["llm"])

    def submit():
        files = None
        if not job.get("transcript"):
            files = {
                "input_audio": (
                    audio_path(q).name,
                    audio_path(q).read_bytes(),
                    "audio/wav",
                )
            }
        return session.post(
            f"{API_BASE}/v3/video-bots/async/form",
            params={"example_id": CLEAN_SLATE_EXAMPLE_ID},
            data={"json": json.dumps(payload)},
            files=files,
            timeout=300,
        )

    return submit_and_wait(session, cache, job, submit)


def fill_prices(cache, workers):
    entries = [
        e
        for e in cache.values()
        if e.get("state") == "done" and e.get("run_id") and e.get("price") is None
    ]
    log(f"fetching prices for {len(entries)} runs from the prod admin...")
    if not entries:
        return
    subprocess.run([str(ADMIN_CURL), "login"], check=True, capture_output=True)

    def fetch(entry):
        price = admin_run_price(entry["run_id"])
        if price is not None:
            save_entry(cache, {**entry, "price": price})
        return price

    missing = 0
    with ThreadPoolExecutor(workers) as pool:
        for price in tqdm(
            pool.map(fetch, entries),
            total=len(entries),
            desc="prices",
            unit="run",
            mininterval=bar_interval(),
        ):
            if price is None:
                missing += 1
    log(f"prices: done, {missing} not found (rerun to retry them)")


def print_status_summary(cache):
    counts = {}
    for entry in cache.values():
        state = entry.get("state", "?")
        if state == "done" and entry.get("error"):
            state = "failed"
        counts[(entry["kind"], state)] = counts.get((entry["kind"], state), 0) + 1
    for (kind, state), n in sorted(counts.items()):
        log(f"cache: {kind} {state}: {n}")


def finished_entry(cache, job):
    entry = cache.get(job_key(job), {})
    if entry.get("state") != "done":
        return {}
    return entry


def text_llm_run_job(job, cache):
    """The LLM run behind a text row: keyed by (question, transcript, LLM), so ASR models
    that produced the same transcript share it. None if that ASR run failed or was empty."""
    transcript = asr_transcript(job["sno"], job["asr_model"], cache)
    if not transcript:
        return None
    return {
        "kind": "llm",
        "sno": job["sno"],
        "llm": job["llm"],
        "transcript": transcript,
    }


def same_transcript_asr_models(job, cache):
    transcript = asr_transcript(job["sno"], job["asr_model"], cache)
    if not transcript:
        return []
    return [
        asr_model
        for asr_model in ASR_MODELS
        if asr_model != job["asr_model"]
        and asr_transcript(job["sno"], asr_model, cache) == transcript
    ]


def word_error_rate(reference, hypothesis):
    """(substitutions + deletions + insertions) / reference words, after normalizing case and punctuation."""
    if not hypothesis:
        return None
    ref = normalize_for_wer(reference)
    hyp = normalize_for_wer(hypothesis)
    if not ref:
        return None
    # word-level Levenshtein distance, one row at a time
    prev = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, hyp_word in enumerate(hyp, 1):
            cur[j] = min(
                prev[j] + 1,  # deletion
                cur[j - 1] + 1,  # insertion
                prev[j - 1] + (ref_word != hyp_word),  # substitution
            )
        prev = cur
    return round(prev[-1] / len(ref), 4)


def audio_dir():
    return WORKDIR / "audio"


def audio_path(q):
    if isinstance(q, pd.Series):
        return audio_dir() / q["Question_Audio_Target Filename"]
    return audio_dir() / getattr(q, "_8")


def bar_interval():
    # redraw often on a terminal; every 30s when piped to a file, so logs stay readable
    if sys.stderr.isatty():
        return 0.5
    return 30


def is_finished(cache, job):
    entry = cache.get(job_key(job), {})
    return entry.get("state") == "done" and not entry.get("error")


def is_submitted(cache, job):
    return cache.get(job_key(job), {}).get("state") == "submitted"


def format_secs(secs):
    secs = int(secs)
    return f"{secs // 3600}h{secs % 3600 // 60:02d}m{secs % 60:02d}s"


def eta(bar):
    rate = bar.format_dict["rate"]
    if not rate:
        return "?"
    return format_secs((bar.total - bar.n) / rate)


def submit_and_wait(session, cache, job, submit):
    """Submit once, record the run as in flight, then poll. If a previous session already
    submitted this run, poll it instead of submitting again (so it is never paid for twice)."""
    entry = cache.get(job_key(job), {})
    try:
        if entry.get("state") != "submitted":
            r = submit_with_retries(submit)
            submitted = r.json()
            entry = save_entry(
                cache,
                {
                    "key": job_key(job),
                    **job,
                    "state": "submitted",
                    "run_id": submitted["run_id"],
                    "web_url": submitted["web_url"],
                    "status_url": submitted["status_url"],
                },
            )
        result = poll_run(session, entry["status_url"])
    except StopRequested:
        # leave it as "submitted"; the next session re-polls it
        return entry
    except Exception as e:
        result = {"error": repr(e)}
        if entry.get("state") == "submitted":
            # the run exists on Gooey but polling gave up: keep it to re-poll next time
            return {**entry, "error": result["error"]}
    return save_entry(cache, {**entry, "key": job_key(job), **job, **result})


def save_entry(cache, entry):
    with cache_lock:
        cache[entry["key"]] = entry
        with open(cache_path(), "a") as f:
            f.write(json.dumps(entry) + "\n")
    return entry


def admin_run_price(run_id):
    out = subprocess.run(
        [str(ADMIN_CURL), "get", f"/bots/savedrun/?q={run_id}"],
        capture_output=True,
        text=True,
    ).stdout
    m = re.search(r'class="field-price[^"]*">\s*([\d.,-]+)', out)
    if not m:
        return None
    return float(m.group(1).replace(",", ""))


def job_key(job):
    if job.get("transcript"):
        digest = hashlib.sha1(job["transcript"].encode()).hexdigest()[:16]
        return f"{job['kind']}|{job['sno']}|transcript:{digest}|{job['llm']}"
    return f"{job['kind']}|{job['sno']}|{job.get('asr_model')}|{job.get('llm')}"


def asr_transcript(sno, asr_model, cache):
    entry = finished_entry(cache, {"kind": "asr", "sno": sno, "asr_model": asr_model})
    if entry.get("error"):
        return ""
    return (entry.get("output_text") or "").strip()


def normalize_for_wer(text):
    text = unicodedata.normalize("NFKC", str(text)).lower()
    text = "".join(
        " " if unicodedata.category(ch).startswith("P") else ch for ch in text
    )
    return text.split()


def asr_payload(asr_model):
    return {
        "selected_model": asr_model,
        "language": ASR_MODELS[asr_model],
        "output_format": "text",
    }


def llm_payload(llm, input_prompt=""):
    return {
        "selected_model": llm,
        "bot_script": SYSTEM_PROMPT,
        "input_prompt": input_prompt,
        "input_audio": None,
        "asr_model": None,
        "messages": [],
    }


def cache_path():
    return WORKDIR / "cache.jsonl"


class StopRequested(Exception):
    pass


def submit_with_retries(submit):
    """Retry rate limits, server errors and dropped connections with exponential backoff."""
    for attempt in range(SUBMIT_ATTEMPTS):
        if stop_event.is_set():
            raise StopRequested()
        try:
            r = submit()
        except requests.RequestException as e:
            error = repr(e)
        else:
            if r.ok:
                return r
            if r.status_code != 429 and r.status_code < 500:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:500]}")
            error = f"HTTP {r.status_code}: {r.text[:200]}"
        sleep_or_stop(min(2**attempt, 60) + random.random())
    raise RuntimeError(f"gave up after {SUBMIT_ATTEMPTS} attempts: {error}")


def poll_run(session, status_url):
    deadline = time.time() + RUN_TIMEOUT_SEC
    while time.time() < deadline:
        sleep_or_stop(POLL_INTERVAL_SEC)
        try:
            s = session.get(status_url, timeout=60)
        except requests.RequestException:
            continue
        if not s.ok:
            continue
        data = s.json()
        if data["status"] == "completed":
            return run_result(data)
        if data["status"] == "failed":
            return {**run_result(data), "error": data.get("detail") or "failed"}
    raise TimeoutError(f"run did not finish in {RUN_TIMEOUT_SEC}s: {status_url}")


def sleep_or_stop(secs):
    if stop_event.wait(secs):
        raise StopRequested()


def run_result(data):
    output = data.get("output") or {}
    return {
        "state": "done",
        "run_id": data.get("run_id"),
        "web_url": data.get("web_url"),
        "run_time_sec": data.get("run_time_sec"),
        "output_text": first_text(output.get("output_text")),
        "error": None,
    }


def raise_keyboard_interrupt(signum, frame):
    raise KeyboardInterrupt()


def first_text(value):
    if isinstance(value, list):
        return value[0] if value else ""
    return value or ""


if __name__ == "__main__":
    main()
