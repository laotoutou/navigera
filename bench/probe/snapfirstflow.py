"""Does the bench's op sequence make navigera's first Firefox snapshot slow?

Runs contenders/ops_agent.py (--tool nv --engine firefox, 5 reps an op)
with NV_EXP_OPS limiting which ops run, each config in a fresh session,
configs alternating, `repeats` times each. Reports the snapshot-first and
snapshot medians per config (ms) in one ::notice line.

  all       every op, bench order (what the bench measures)
  snap      snapshot, snapshot-first
  first     snapshot-first alone
  shot720   screenshot-720, snapshot-first (screenshot-720 sets a viewport)
  before    form-batch, click-first, snapshot-first (the ops right before it)
"""
import json, os, statistics, subprocess, sys, tempfile
from pathlib import Path

repeats = int(sys.argv[1])
here = Path(__file__).resolve().parent
agent = here.parent / "ladder" / "contenders" / "ops_agent.py"
CONFIGS = {
    "all": "",
    "snap": "snapshot,snapshot-first",
    "first": "snapshot-first",
    "shot720": "screenshot-720,snapshot-first",
    "before": "form-batch,click-first,snapshot-first",
}
cells = {c: {"snapshot-first": [], "snapshot": []} for c in CONFIGS}
for r in range(repeats):
    names = list(CONFIGS) if r % 2 == 0 else list(reversed(list(CONFIGS)))
    for c in names:
        out = Path(tempfile.mkdtemp())
        env = dict(os.environ)
        if CONFIGS[c]:
            env["NV_EXP_OPS"] = CONFIGS[c]
        else:
            env.pop("NV_EXP_OPS", None)
        p = subprocess.run([sys.executable, str(agent), "--tool", "nv", "--engine", "firefox", "--reps", "5",
                            "--out", str(out), "--tag", f"x{r}{c}", "--session", f"sff-{r}-{c}",
                            "--rest-seed", "66", "--rep-offset", "0"], env=env, capture_output=True, text=True, timeout=900)
        doc = json.loads((out / f"ops-x{r}{c}.json").read_text())
        row = {"repeat": r, "config": c, "error": doc.get("error")}
        for op in ("snapshot-first", "snapshot"):
            runs = (doc["ops"].get(op) or {}).get("runs_ms") or []
            cells[c][op] += runs
            row[op] = [round(x, 2) for x in runs]
        print(json.dumps(row), flush=True)
parts = []
for c, v in cells.items():
    f = f"{statistics.median(v['snapshot-first']):.1f}" if v["snapshot-first"] else "-"
    s = f"{statistics.median(v['snapshot']):.1f}" if v["snapshot"] else "-"
    parts.append(f"{c}: first {f} (n={len(v['snapshot-first'])}) repeat {s}")
print("::notice title=snapfirstflow medians ms::" + "; ".join(parts))
