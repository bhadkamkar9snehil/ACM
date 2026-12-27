"""Run the judging harness.

    uv run python -m bench.run --methods running-z --split dev --out results/bench

Writes one JSON record per case, a summary JSON and a markdown table per
method. Every case is reported, including the failures. --sensitivity
reruns a method with each of its structural constants halved and
doubled (rules of evidence, rule 2).
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from functools import partial
from pathlib import Path

from bench.cases import HEALTHY_ROWS, ONSET_AGES, SCENARIOS, make_case, suite
from bench.methods import METHODS
from bench.score import render, replay, summarize
from fleet_workers import spawn_context, worker_init


def _one(factory, spec: dict) -> dict:
    with tempfile.TemporaryDirectory(prefix="acm_bench_", ignore_cleanup_errors=True) as work:
        return replay(factory(), make_case(**spec), Path(work))


def run_method(factory, split, out_dir: Path, tag: str, workers: int = 0,
               verbose: bool = True, **suite_kw) -> dict:
    """Replay every case of the suite; one process per core by default."""
    specs = suite(split, **suite_kw)
    workers = min(workers or os.cpu_count() or 1, len(specs))
    t0 = time.perf_counter()
    if workers == 1:
        records = [_one(factory, s) for s in specs]
    else:
        with spawn_context().Pool(workers, worker_init) as pool:
            records = pool.map(partial(_one, factory), specs, chunksize=4)
    wall = time.perf_counter() - t0
    if verbose:
        for rec in records:
            print(f"  {tag:28s} {rec['case']:44s} false={rec['false_advisories']} "
                  f"detected={rec.get('detected', '-')}")
    print(f"  {tag}: {len(records)} cases in {wall:.1f} s on {workers} processes")
    summary = summarize(records)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = tag.replace("[", "_").replace("]", "")
    (out_dir / f"{safe}-{split}.json").write_text(
        json.dumps({"summary": summary, "records": records}, indent=1),
        encoding="utf-8")
    (out_dir / f"{safe}-{split}.md").write_text(
        render(tag, split, summary), encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--methods", nargs="+", default=["running-z"],
                    choices=sorted(METHODS))
    ap.add_argument("--split", choices=("dev", "judge", "held-out", "all"), default="dev")
    ap.add_argument("--out", default="results/bench")
    ap.add_argument("--stages", nargs="+", default=list(ONSET_AGES),
                    choices=list(ONSET_AGES))
    ap.add_argument("--types", nargs="+", default=None)
    ap.add_argument("--seeds", nargs="+", type=int, default=None)
    ap.add_argument("--controls", nargs=2, type=int, metavar=("FIRST", "COUNT"),
                    help="seeds of the healthy lives (default: --seeds)")
    ap.add_argument("--changes-only", action="store_true",
                    help="leave out the stuck, missing, frozen and spike cases")
    ap.add_argument("--workers", type=int, default=0, help="default: one per core")
    ap.add_argument("--quiet", action="store_true", help="no line per case")
    ap.add_argument("--healthy-days", type=float, default=HEALTHY_ROWS / 1440)
    ap.add_argument("--sensitivity", action="store_true")
    a = ap.parse_args()
    kw = dict(stages=tuple(a.stages), types=a.types, seeds=a.seeds,
              healthy_rows=int(a.healthy_days * 1440),
              workers=a.workers, verbose=not a.quiet)
    if a.controls:
        kw["control_seeds"] = range(a.controls[0], sum(a.controls))
    if a.changes_only:
        kw["scenarios"] = [s for s in SCENARIOS if s[0] != "data" and s[1] != "stuck"]
    out = Path(a.out)
    for name in a.methods:
        cls = METHODS[name]
        s = run_method(cls, a.split, out, name, **kw)
        print(render(name, a.split, s))
        if a.sensitivity:
            for const, value in cls.constants.items():
                for f in (0.5, 2.0):
                    tag = f"{name}[{const}x{f}]"
                    s2 = run_method(partial(cls, **{const: value * f}),
                                    a.split, out, tag, **kw)
                    print(render(tag, a.split, s2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
