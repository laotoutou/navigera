"""What makes navigera's Firefox `ax` slow or fast (experiment-66, part 3).

The ops bench: `snapshot` after goto/fill/click/read-text ~12.7 ms, but with
no earlier op every `ax` (repeats too) ~23.5 ms, as is snapshot-first.
Here, one fresh session per sequence, CLI walls (ms) per step:
  seqA: goto, rest, ax x5, eval 1 x5, ax x5, fill #q x1, ax x5, click #search, ax x5
  seqB: goto, rest, walk x5 (the snapshot function by `eval`, its JSON back), ax x5
  seqC: goto, rest, eval 1 x5, ax x5
Medians per (sequence, step) in one ::notice line per sequence.
"""
import json, os, statistics, subprocess, sys, time

exe, base, repeats = sys.argv[1], sys.argv[2], int(sys.argv[3])
src = open(os.path.join(os.path.dirname(__file__), "..", "..", "src", "wd", "snapshot.js")).read().strip()
WALK = "() => JSON.stringify((" + src + ")(400000)).length"
env = {k: v for k, v in os.environ.items() if k != "NAVIGERA_OUTPUT"}
page = f"{base}/page_a.html"


def nv(s, *a):
    t = time.perf_counter()
    r = subprocess.run([exe, "--session", s, *a], capture_output=True, text=True, env=env)
    ms = (time.perf_counter() - t) * 1000
    if r.returncode != 0:
        raise SystemExit(f"{a[0]} failed: {r.stdout[-300:]} {r.stderr[-300:]}")
    return ms


SEQS = {
    "seqA": [("ax0", ["ax"], 5), ("eval1", ["eval", "1"], 5), ("ax_after_eval", ["ax"], 5),
             ("fill", ["fill", "#q", "x"], 1), ("ax_after_fill", ["ax"], 5),
             ("click", ["click", "#search"], 1), ("ax_after_click", ["ax"], 5)],
    "seqB": [("walk_eval", ["eval", WALK], 5), ("ax_after_walk", ["ax"], 5)],
    "seqC": [("eval1", ["eval", "1"], 5), ("ax_after_eval", ["ax"], 5)],
}
cells = {}
for r in range(repeats):
    for name, steps in SEQS.items():
        s = f"st-{name}-{r}"
        nv(s, "start", "--engine", "firefox", "--executable", os.environ["NAVIGERA_FIREFOX"])
        try:
            nv(s, "goto", page)
            nv(s, "goto", page)
            time.sleep(0.3)
            row = {"seq": name, "repeat": r}
            for label, args, n in steps:
                xs = []
                for _ in range(n):
                    xs.append(nv(s, *args))
                    time.sleep(0.05)
                row[label] = [round(x, 2) for x in xs]
                cells.setdefault((name, label), []).extend(xs)
            print(json.dumps(row), flush=True)
        finally:
            subprocess.run([exe, "--session", s, "quit"], capture_output=True, env=env)
for name, steps in SEQS.items():
    parts = [f"{label} {statistics.median(cells[(name, label)]):.1f}" for label, _, _ in steps]
    print(f"::notice title=snapstate {name} medians ms n={repeats}x::" + ", ".join(parts))
