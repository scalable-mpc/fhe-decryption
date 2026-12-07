#!/usr/bin/env python3
"""Benchmark fhe_decrypt on the local 10-party configuration.

For every (method, number of ciphertexts) point and repetition this

  1. writes a key and ciphertexts with testdata/fhe/gen_lwe.py (the seed is
     the repetition number + 1);
  2. runs scripts/test_fhe_decrypt.sh, and reads the phase latencies from the
     syncer log and the application's online latency from party 0's log;
  3. checks every party's decrypted bits against testdata/fhe/plaintexts.txt;

and appends one row per run to a CSV.

    scripts/bench_fhe_decrypt.py run    [--reps 3] [--nums 64,256,1024] [--methods carry,table]
    scripts/bench_fhe_decrypt.py report

Note: each run overwrites testdata/fhe/{key,ciphertexts,plaintexts}.txt.
"""

import argparse
import csv
import os
import re
import statistics
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
N = 10
COMP = 10
FHE = os.path.join(ROOT, "testdata/fhe")


def kill_all():
    subprocess.run(["killall", "-9", "fhe_decrypt"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def log_path(party, method):
    return os.path.join(ROOT, "logs", f"party-{party}-fhe_{method}_n_{N}_{COMP}.log")


def phase_latencies(method):
    """Cumulative latency (ms) at the (n−t)-th party, per phase, from the
    syncer log."""
    out = {}
    try:
        text = open(os.path.join(ROOT, "logs", f"syncer_fhe_{method}_n_{N}_{COMP}.log")).read()
    except FileNotFoundError:
        return out
    for m in re.finditer(r'latency \[([0-9, ]+)\], status \{"(\w+)"\}', text):
        out[m.group(2)] = max(int(x) for x in m.group(1).split(","))
    return out


def run_point(method, num, rep, timeout, grace):
    subprocess.run([sys.executable, os.path.join(FHE, "gen_lwe.py"), "--num", str(num), "--seed", str(rep + 1)],
                   check=True, stdout=subprocess.DEVNULL)
    want = "".join(open(os.path.join(FHE, "plaintexts.txt")).read().split())
    kill_all()
    time.sleep(20)
    for party in range(N):
        if os.path.exists(log_path(party, method)):
            os.remove(log_path(party, method))
    subprocess.run(["bash", "scripts/test_fhe_decrypt.sh", str(N), str(COMP), method], cwd=ROOT,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    start = time.time()
    phases = {}
    while time.time() - start < timeout:
        time.sleep(2)
        phases = phase_latencies(method)
        if "output" in phases:
            break
    time.sleep(grace)
    kill_all()

    row = {"method": method, "ciphertexts": num, "rep": rep}
    prev = 0
    for name, key in (("Preprocessing", "preprocessing_ms"), ("Online", "online_ms"),
                      ("verification", "verification_ms"), ("output", "output_ms")):
        row[key] = phases[name] - prev if name in phases else ""
        prev = phases.get(name, prev)
    row["total_ms"] = phases.get("output", "")
    p0 = open(log_path(0, method)).read() if os.path.exists(log_path(0, method)) else ""
    m = re.search(r"FheDecrypt: online latency (\d+) ms", p0)
    row["app_online_ms"] = int(m.group(1)) if m else ""
    parties_out, mismatches = 0, 0
    for party in range(N):
        if not os.path.exists(log_path(party, method)):
            continue
        m = re.search(r"FheDecrypt: plaintexts ([01 ]*)", open(log_path(party, method)).read())
        if not m:
            continue
        parties_out += 1
        got = "".join(m.group(1).split())
        mismatches += sum(1 for g, w in zip(got, want) if g != w) + abs(len(got) - len(want))
    row.update(parties_with_output=parties_out, mismatches=mismatches)
    return row


FIELDS = ["method", "ciphertexts", "rep", "preprocessing_ms", "online_ms", "verification_ms", "output_ms",
          "total_ms", "app_online_ms", "parties_with_output", "mismatches"]


def cmd_run(args):
    out = os.path.join(ROOT, args.out)
    new = not os.path.exists(out)
    with open(out, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        for method in args.methods.split(","):
            for num in (int(x) for x in args.nums.split(",")):
                for rep in range(args.reps):
                    row = run_point(method, num, rep, args.timeout, args.grace)
                    w.writerow(row)
                    f.flush()
                    print(" ".join(f"{k}={row.get(k, '')}" for k in FIELDS), flush=True)


def cmd_report(args):
    rows = list(csv.DictReader(open(os.path.join(ROOT, args.out))))
    groups = {}
    for r in rows:
        groups.setdefault((r["method"], int(r["ciphertexts"])), []).append(r)
    med = lambda rs, k: statistics.median(int(r[k]) for r in rs if r[k]) if any(r[k] for r in rs) else None
    print("| method | ciphertexts | preprocessing | online | verification | output | total | app online | runs ok |")
    print("|---|---|---|---|---|---|---|---|---|")
    for (method, num), rs in sorted(groups.items()):
        ok = sum(1 for r in rs if r["parties_with_output"] == str(N) and r["mismatches"] == "0")
        cell = lambda k: "—" if med(rs, k) is None else f"{med(rs, k):,.0f}"
        print(f"| {method} | {num} | {cell('preprocessing_ms')} | {cell('online_ms')} | {cell('verification_ms')} | "
              f"{cell('output_ms')} | {cell('total_ms')} | {cell('app_online_ms')} | {ok}/{len(rs)} |")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--reps", type=int, default=3)
    r.add_argument("--nums", default="64,256,1024", help="numbers of ciphertexts")
    r.add_argument("--methods", default="carry,table")
    r.add_argument("--timeout", type=int, default=900)
    r.add_argument("--grace", type=int, default=10)
    r.add_argument("--out", default="logs/bench_fhe_decrypt.csv")
    q = sub.add_parser("report")
    q.add_argument("--out", default="logs/bench_fhe_decrypt.csv")
    args = p.parse_args()
    {"run": cmd_run, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
