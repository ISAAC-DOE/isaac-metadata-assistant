#!/usr/bin/env python3
"""Measure recording answers one write each against ONE write for the batch (1.24.0, slice 5c item 5). SYNTHETIC only.

    PYTHONPATH=$PWD/src:$PWD/apps/api python scripts/bench_answer_batch.py --work <empty scratch folder> \
        [--runs 99] [--answers 10] [--json]

Scales the committed synthetic multi-operator corpus (``tests/fixtures/bl15/semantics/multi_operator_corpus``: year
2100, samples ZZ1..ZZn, every value invented) up to ``--runs`` runs (five per sample), imports and groups it into
``--work``, then records ``--answers`` answers (each sample's formula, on its first run) twice on two copies: one
``decide`` (one write) per answer, and all of them through ``mutations.one_write`` (one write). Prints the bundle size,
both times, and whether the two ``bundle.json`` files are the same once the times are taken out. Reads nothing outside
the repository and ``--work``; ``--work`` must be empty or absent.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORPUS = REPO / "tests/fixtures/bl15/semantics/multi_operator_corpus"
TEMPLATE = "01_01_ZZ1_acid_after500Cycling_filter10_100mV"
_TIMES = re.compile(r'"(decided_utc|rederived_utc|upgraded_utc|at_utc|created_utc)": "[^"]*"')


def scale(out: Path, runs: int) -> None:
    out.mkdir(parents=True)
    for name in ("readme.txt", "Zz_XAS.mac", "run01.mac", "2099 SYNTHETIC semantics notes.txt"):
        shutil.copy(CORPUS / name, out / name)
    width = 2 if runs < 100 else 3
    spec = (CORPUS / TEMPLATE).read_text()
    for i in range(1, runs + 1):
        sample = (i - 1) // 5 + 1
        name = f"{i:0{width}d}_{sample:02d}_ZZ{sample}_acid_after500Cycling_filter10_{100 * ((i - 1) % 5 + 1)}mV"
        (out / name).write_text(spec.replace(TEMPLATE.replace("after500", "before"), name))
        scans = out / (name + "_dir")
        scans.mkdir()
        for k in ("001", "002"):
            (scans / f"{name}_{k}.dat").write_text((CORPUS / f"{TEMPLATE}_dir" / f"{TEMPLATE}_{k}.dat").read_text())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--work", required=True)
    p.add_argument("--runs", type=int, default=99)
    p.add_argument("--answers", type=int, default=10)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    work = Path(args.work).expanduser()
    if work.exists() and any(work.iterdir()):
        print(f"--work {work} is not empty; nothing was done.", file=sys.stderr)
        return 2
    from isaac_api.local_import import cli
    from isaac_api.local_import import mutations as M

    scale(work / "src" / "SYN_BL00_2100-01_Zzbench_scale", args.runs)
    base = work / "bundle"
    if cli.main(["import", str(work / "src" / "SYN_BL00_2100-01_Zzbench_scale"), "--out", str(base)]) != 0:
        return 2
    M.group(base)
    one, batch = work / "one-by-one", work / "one-write"
    for d in (one, batch):
        shutil.copytree(base, d)
    b = M.load(base)
    first_run = {}
    for r in b["runs"]:
        first_run.setdefault(r.get("sample_id"), r["run_id"])
    targets = [m["value_id"] for m in b["missing_values"] if m["target_field_path"] == "sample.material.formula"
               and m["run_id"] in set(first_run.values())][: args.answers]

    def step(d: Path, tid: str):
        return lambda: M.decide(d, target_ids=[tid], decision="correct", value="ZzTestCatO2", by="SYN Bench", orcid=None)

    t0 = time.perf_counter()
    for tid in targets:
        step(one, tid)()
    t1 = time.perf_counter()
    M.one_write(batch, [step(batch, tid) for tid in targets])
    t2 = time.perf_counter()
    same = (_TIMES.sub('"T"', (one / "bundle.json").read_text())
            == _TIMES.sub('"T"', (batch / "bundle.json").read_text()))
    out = {"runs": args.runs, "answers": len(targets), "bundle_bytes": (base / "bundle.json").stat().st_size,
           "one_by_one_s": round(t1 - t0, 2), "one_write_s": round(t2 - t1, 2),
           "per_answer_one_by_one_s": round((t1 - t0) / max(len(targets), 1), 2),
           "per_answer_one_write_s": round((t2 - t1) / max(len(targets), 1), 2),
           "same_bundle_times_aside": same}
    print(json.dumps(out, indent=1) if args.json else
          f"{out['runs']} runs, {out['bundle_bytes'] / 1e6:.1f} MB bundle, {out['answers']} answers: one write each "
          f"{out['one_by_one_s']} s ({out['per_answer_one_by_one_s']} s/answer); one write {out['one_write_s']} s "
          f"({out['per_answer_one_write_s']} s/answer); same bundle (times aside): {same}")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
