"""Replay the same 24 question/approval pairs against two Git revisions."""

import argparse
import asyncio
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile


ROOT = Path(__file__).resolve().parent
SAMPLE_INTERVAL_SECONDS = 0.02
WORKER_TIMEOUT_SECONDS = 90


async def replay(snapshot, inputs, db_path):
    sys.path.insert(0, str(snapshot))
    from tutor import TutorRuntime

    pairs = json.loads(inputs.read_text(encoding="utf-8"))
    durations = []
    async with TutorRuntime(db_path=db_path) as tutor:
        warmup = await tutor.start(pairs[0])
        await tutor.resume(warmup["run_id"], "approve")
        for question in pairs:
            start = time.perf_counter()
            draft = await tutor.start(question)
            result = await tutor.resume(draft["run_id"], "approve")
            if result["status"] != "approved" or not result["sources"] or not result["exercise"]:
                raise RuntimeError(f"The workload did not reach a grounded approval: {question}")
            durations.append((time.perf_counter() - start) * 1000)
    return durations


def export_revision(revision, destination):
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
        cwd=ROOT,
        text=True,
    ).strip()
    zip_path = destination.with_suffix(".zip")
    subprocess.run(["git", "archive", "--format=zip", f"--output={zip_path}", commit], cwd=ROOT, check=True)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(destination)
    zip_path.unlink()
    return commit


def run_worker(snapshot, inputs, database):
    from psutil import AccessDenied, NoSuchProcess, Process

    args = [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(snapshot), str(inputs), str(database)]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    peak = 0
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True, encoding="utf-8", env=env) as worker:
        process = Process(worker.pid)
        deadline = time.monotonic() + WORKER_TIMEOUT_SECONDS
        while worker.poll() is None:
            if time.monotonic() >= deadline:
                for child in reversed(process.children(recursive=True)):
                    try:
                        child.kill()
                    except (AccessDenied, NoSuchProcess):
                        continue
                worker.kill()
                raise TimeoutError(f"A benchmark replay exceeded {WORKER_TIMEOUT_SECONDS} seconds.")
            try:
                processes = [process, *process.children(recursive=True)]
            except (AccessDenied, NoSuchProcess):
                processes = []
            total = 0
            for current in processes:
                try:
                    total += current.memory_info().rss
                except (AccessDenied, NoSuchProcess):
                    continue
            peak = max(peak, total)
            time.sleep(SAMPLE_INTERVAL_SECONDS)
        output, _ = worker.communicate()
        if worker.returncode or not peak:
            raise RuntimeError(f"Benchmark replay failed: {worker.returncode}")
    return json.loads(output), peak


def comparison(baseline, candidate, repetitions):
    from config import EMOTION_SUFFIXES, QUESTIONS

    workload = [question + suffix for question in QUESTIONS.values() for suffix in EMOTION_SUFFIXES.values()]
    with tempfile.TemporaryDirectory(prefix="fraction-benchmark-") as folder:
        workspace = Path(folder)
        inputs = workspace / "inputs.json"
        inputs.write_text(json.dumps(workload, ensure_ascii=False), encoding="utf-8")
        revisions = {"baseline": baseline, "candidate": candidate}
        snapshots = {key: workspace / key for key in revisions}
        commits = {key: export_revision(rev, snapshots[key]) for key, rev in revisions.items()}
        samples = {key: [] for key in revisions}
        peaks = dict.fromkeys(revisions, 0)
        for repetition in range(repetitions):
            order = tuple(revisions) if repetition % 2 == 0 else tuple(reversed(revisions))
            for key in order:
                durations, peak = run_worker(snapshots[key], inputs, workspace / f"{key}-{repetition}.sqlite3")
                samples[key].extend(durations)
                peaks[key] = max(peaks[key], peak)

    summary = {}
    for key, values in samples.items():
        percentile_95 = sorted(values)[math.ceil(len(values) * 0.95) - 1]
        summary[key] = {
            "commit": commits[key],
            "samples": len(values),
            "p50_ms": round(statistics.median(values), 2),
            "p95_ms": round(percentile_95, 2),
            "peak_combined_rss_mib": round(peaks[key] / (1024**2), 2),
        }
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="2829190")
    parser.add_argument("--candidate", default="HEAD")
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--worker", type=Path, nargs=3, help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.worker:
        print(json.dumps(asyncio.run(replay(*options.worker))))
    else:
        if not 1 <= options.repetitions <= 10:
            parser.error("--repetitions must be between 1 and 10")
        try:
            import psutil
        except ImportError:
            parser.error("Install psutil in this Python environment before running the benchmark.")
        print(json.dumps(comparison(options.baseline, options.candidate, options.repetitions), indent=2))
