"""Offline exact-image retrieval benchmark using the existing release fixture."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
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
    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in [pool.submit(benchmark) for _ in range(2 if phase == "concurrent" else 1)]:
            try:
                results.append(future.result())
            except Exception as exc:
                errors.append(type(exc).__name__)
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
