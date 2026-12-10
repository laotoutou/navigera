"""Does defining the snapshot reader at load shrink the first ax per document?
(experiment-66, part 6).

One fresh session per (arm, rep). Legs as snapdoc.py: page_a rest 3 s, 20
calls; page_b rest 3 s, 5 calls; page_a again rest 3 s, 3 calls. Each goto
is timed too (a preload may move cost onto the load). Arms: navigera on the
runner's Firefox with NAVIGERA_SNAP_PRELOAD 0 (as released), 1 (reader
defined by the preload's own function), 2 (by an indirect eval in the
preload), and Vibium's a11yTree as the yardstick. Each navigera arm's ax
output per leg is hashed: every mode must print the same tree.
"""
import hashlib, json, os, statistics, subprocess, sys, time

exe, base, repeats = sys.argv[1], sys.argv[2], int(sys.argv[3])
here = os.path.dirname(os.path.abspath(__file__))
base_env = {k: v for k, v in os.environ.items() if k != "NAVIGERA_OUTPUT"}


class Nav:
    def __init__(self, mode):
        self.env = dict(base_env, NAVIGERA_SNAP_PRELOAD=str(mode))
        self.s = f"sp{mode}-{time.monotonic_ns()}"
        self.run("start", "--engine", "firefox", "--executable", os.environ["NAVIGERA_FIREFOX"])

    def run(self, *a):
        t = time.perf_counter()
        r = subprocess.run([exe, "--session", self.s, *a], capture_output=True, text=True, env=self.env)
        ms = (time.perf_counter() - t) * 1000
        if r.returncode != 0:
            raise SystemExit(f"{a[0]} failed: {r.stdout[-300:]} {r.stderr[-300:]}")
        return ms, r.stdout

    def goto(self, url):
        return self.run("goto", url)[0]

    def ax(self):
        return self.run("ax")

    def close(self):
        subprocess.run([exe, "--session", self.s, "quit"], capture_output=True, env=self.env)


class Vib:
    def __init__(self):
        lib = os.path.join(here, "..", "ladder", "contenders", "firefox_library.mjs")
        self.p = subprocess.Popen(["node", lib, "vibium"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, cwd=os.path.dirname(lib))
        first = json.loads(self.p.stdout.readline())
        if not first.get("ok"):
            raise SystemExit(f"vibium start failed: {first}")

    def req(self, **r):
        t = time.perf_counter()
        self.p.stdin.write(json.dumps(r) + "\n")
        self.p.stdin.flush()
        ans = json.loads(self.p.stdout.readline())
        ms = (time.perf_counter() - t) * 1000
        if not ans.get("ok"):
            raise SystemExit(f"vibium {r['op']} failed: {ans}")
        return ms, ""

    def goto(self, url):
        return self.req(op="goto", url=url)[0]

    def ax(self):
        return self.req(op="snapshot")

    def close(self):
        try:
            self.req(op="close")
        finally:
            self.p.wait(timeout=30)


arms = {"nv0": lambda: Nav(0), "nv1": lambda: Nav(1), "nv2": lambda: Nav(2), "vibium": Vib}
LEGS = [("a", f"{base}/page_a.html", 20), ("b", f"{base}/page_b.html", 5), ("a2", f"{base}/page_a.html", 3)]
cells, gotos, trees = {}, {}, {}
for rep in range(repeats):
    for arm, make in arms.items():
        b = make()
        row = {"arm": arm, "rep": rep}
        try:
            for leg, url, n in LEGS:
                g = b.goto(url)
                gotos.setdefault((arm, leg), []).append(g)
                time.sleep(3.0)
                xs = []
                for i in range(n):
                    ms, out = b.ax()
                    xs.append(ms)
                    if i == 0 and arm != "vibium":
                        trees.setdefault(leg, {}).setdefault(arm, set()).add(hashlib.sha256(out.encode()).hexdigest()[:12])
                    time.sleep(0.05)
                row[leg] = [round(x, 2) for x in xs]
                row["goto_" + leg] = round(g, 2)
                cells.setdefault((arm, leg), []).append(xs)
        finally:
            b.close()
        print(json.dumps(row), flush=True)
for arm in arms:
    parts = []
    for leg, _, n in LEGS:
        rows = cells[(arm, leg)]
        idx = {20: [0, 1, 4, 19], 5: [0, 1, 4], 3: [0, 1, 2]}[n]
        parts.append(f"{leg}: goto {statistics.median(gotos[(arm, leg)]):.1f} ax " +
                     " ".join(f"#{i + 1} {statistics.median(r[i] for r in rows):.1f}" for i in idx))
    print(f"::notice title=snappre {arm} medians ms n={repeats}::" + "; ".join(parts))
same = all(len(set().union(*by.values())) == 1 for by in trees.values())
print(f"::notice title=snappre trees::{'SAME in every mode' if same else 'DIFFER: ' + json.dumps({l: {a: sorted(h) for a, h in by.items()} for l, by in trees.items()})}")
