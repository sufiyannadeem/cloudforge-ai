"""Offline exact-image retrieval benchmark using the existing release fixture."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import runpy
import sys
import time


def cgroup():
    root = Path("/sys/fs/cgroup")
    cpu = dict(line.split() for line in (root / "cpu.stat").read_text().splitlines())
    return {
        **{key: int(cpu[key]) for key in ("usage_usec", "nr_throttled", "throttled_usec")},
        "memory_peak_bytes": int((root / "memory.peak").read_text()),
    }


sys.path.insert(0, str(Path.cwd()))
phase = sys.argv[1]
start = time.perf_counter()
before = cgroup()
results = []
errors = []
try:
    from app.semantic_startup import configure

    configure()
    startup_ms = round((time.perf_counter() - start) * 1000, 2)
    benchmark = runpy.run_path("/release/scripts/verify-rag-release.py")["benchmark"]
    if phase != "concurrent":
        results.append(benchmark())
    else:
        from app.knowledge_config import load_knowledge

        knowledge, _, _ = load_knowledge(os.getenv("RAG_TEST_PROJECT_ID"))
        fixture = Path("/release/services/aiops-service/app/fixtures/retrieval-quality.json")
        cases = json.loads(fixture.read_text())
        knowledge.search(cases[0]["query"])

        def query(case):
            started = time.perf_counter()
            paths = [hit.chunk.path for hit in knowledge.search(case["query"])]
            expected = case["expected"]
            return (time.perf_counter() - started) * 1000, (
                expected in paths if expected else not paths
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            samples = list(pool.map(query, cases * 10))
        latencies = sorted(ms for ms, _ in samples)
        failures = sum(not valid for _, valid in samples)
        results.append({
            "queries": len(latencies), "failures": failures,
            "p95_ms": latencies[int(0.95 * (len(latencies) - 1))],
        })
        if failures:
            errors.append("RetrievalQualityFailure")
except Exception as exc:
    startup_ms = None
    errors.append(type(exc).__name__)
after = cgroup()
print(json.dumps({
    "phase": phase, "startup_config_ms": startup_ms, "wall_ms": round((time.perf_counter() - start) * 1000, 2),
    "cgroup": {key: after[key] - before[key] if key != "memory_peak_bytes" else after[key] for key in after},
    "results": results, "errors": errors,
}))
raise SystemExit(bool(errors))
