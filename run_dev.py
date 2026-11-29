#!/usr/bin/env python3
"""Dev harness: run main.py fresh per case (as the memeval driver does),
then score each case with the kit's own checker. Prints pass/fail per case
and a summary. Usage: python3 run_dev.py [workdir]"""
import json, os, subprocess, sys, time, glob

KIT = "/home/hatch/workspace/makefun/kits-20261129/kit-memory-systems/u-keen-tapir-59-memory-systems-challenge-beat-the-3eae6ed7-kit"
WORK = sys.argv[1] if len(sys.argv) > 1 else "/home/hatch/workspace/makefun/memory-systems-01"
OUT = "/tmp/dev-out"
os.makedirs(OUT, exist_ok=True)
CHECKER = os.path.join(KIT, "examples/reference/checker/pack/main.ts")

cases = sorted(glob.glob(os.path.join(KIT, "examples/input/dev-*.in")))
ev_pass = ev_tot = em_pass = em_tot = 0
fails = []
slowest = 0.0
for inf in cases:
    cid = os.path.basename(inf)[:-3]
    exp = os.path.join(KIT, "examples/reference", cid + ".out")
    outp = os.path.join(OUT, cid + ".out")
    gold = json.load(open(exp))
    t0 = time.time()
    r = subprocess.run([sys.executable, os.path.join(WORK, "main.py"), inf, outp],
                       capture_output=True, text=True, timeout=10)
    dt = time.time() - t0
    slowest = max(slowest, dt)
    if r.returncode != 0:
        fails.append((cid, "CRASH: " + (r.stderr or "")[:200])); continue
    c = subprocess.run(["node", CHECKER, inf, exp, outp], capture_output=True, text=True)
    ok = c.returncode == 0
    if gold:
        ev_tot += 1
        ev_pass += ok
    else:
        em_tot += 1
        em_pass += ok
    if not ok:
        got = open(outp).read().strip()[:80]
        fails.append((cid, f"gold={len(gold)} got={got} :: {(c.stderr or '').strip()[:100]}"))
print(f"evidence {ev_pass}/{ev_tot}   empty {em_pass}/{em_tot}   TOTAL {ev_pass+em_pass}/{ev_tot+em_tot}")
print(f"slowest single-case run: {slowest:.3f}s (cap 0.9s)")
for cid, why in fails:
    print("FAIL", cid, why)
