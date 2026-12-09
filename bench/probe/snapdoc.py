"""Does a warm snapshot carry to the next document? (experiment-66, part 5).

One session per (arm, kind): page_a, rest 3 s, 20 calls; goto page_b, rest
3 s, 5 calls; goto page_a, rest 3 s, 3 calls. Same arms and kinds as
snaprest.py (part 4, below its own docstring).

Part 4:

snapstate showed navigera's Firefox `ax` speeding up over a session
(29 -> 13 ms over 20 calls with ops between). Two readings: Firefox does
post-load work for a while (time), or the page's JIT warms over calls
(count). Here, one fresh session per (arm, rest, kind), page_a, one goto:
  rest 0.3 s then 20 calls; rest 3 s then 5 calls; rest 10 s then 5 calls.
kind `ax`: navigera's `ax` / Vibium's a11yTree (wall per call, as the bench
times it). kind `walk`: navigera's snapshot walk by eval, timed in the page
with performance.now (the same function on both tools: Firefox's own cost).
Arms: navigera on Vibium's Firefox (the bench's pairing), navigera on the
runner's Firefox, Vibium. One ::notice line per (arm, kind).
"""
import json, os, statistics, subprocess, sys, time

exe, base, repeats = sys.argv[1], sys.argv[2], int(sys.argv[3])
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, "..", "..", "src", "wd", "snapshot.js")).read().strip()
WALK = ("() => { const t = performance.now(); JSON.stringify((" + src +
        ")(400000)).length; return Math.round((performance.now() - t) * 100) / 100; }")
env = {k: v for k, v in os.environ.items() if k != "NAVIGERA_OUTPUT"}
page = f"{base}/page_a.html"
PLAN = [(0.3, 20), (3.0, 5), (10.0, 5)]


class Nav:
    def __init__(self, ff, tag):
        self.s = f"sr-{tag}-{time.monotonic_ns()}"
        self.run("start", "--engine", "firefox", "--executable", ff)

    def run(self, *a):
        t = time.perf_counter()
        r = subprocess.run([exe, "--session", self.s, *a], capture_output=True, text=True, env=env)
        ms = (time.perf_counter() - t) * 1000
        if r.returncode != 0:
            raise SystemExit(f"{a[0]} failed: {r.stdout[-300:]} {r.stderr[-300:]}")
        return ms, r.stdout

    def goto(self, url=None):
        self.run("goto", url or page)

    def ax(self):
        return self.run("ax")[0]

    def walk(self):
        out = self.run("eval", WALK)[1].strip()
        try:
            v = json.loads(out)
        except ValueError:
            return float(out.splitlines()[-1].strip('"'))
        return float(v.get("result", v) if isinstance(v, dict) else v)

    def close(self):
        subprocess.run([exe, "--session", self.s, "quit"], capture_output=True, env=env)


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
        return ms, ans.get("value")

    def goto(self, url=None):
        self.req(op="goto", url=url or page)

    def ax(self):
        return self.req(op="snapshot")[0]

    def walk(self):
        return float(self.req(op="eval", expr="(" + WALK + ")()")[1])

    def close(self):
        try:
            self.req(op="close")
        finally:
            self.p.wait(timeout=30)


arms = {"nv-vibff": lambda: Nav(os.environ["VIBIUM_FIREFOX"], "v"),
        "nv-runnerff": lambda: Nav(os.environ["NAVIGERA_FIREFOX"], "r"),
        "vibium": Vib}
LEGS = [("a", f"{base}/page_a.html", 20), ("b", f"{base}/page_b.html", 5), ("a2", f"{base}/page_a.html", 3)]
cells = {}
for rep in range(repeats):
    for arm, make in arms.items():
        for kind in ("ax", "walk"):
            b = make()
            row = {"arm": arm, "kind": kind, "rep": rep}
            try:
                for leg, url, n in LEGS:
                    b.goto(url)
                    time.sleep(3.0)
                    xs = []
                    for _ in range(n):
                        xs.append(getattr(b, kind)())
                        time.sleep(0.05)
                    row[leg] = [round(x, 2) for x in xs]
                    cells.setdefault((arm, kind, leg), []).append(xs)
            finally:
                b.close()
            print(json.dumps(row), flush=True)
for arm in arms:
    for kind in ("ax", "walk"):
        parts = []
        for leg, _, n in LEGS:
            rows = cells[(arm, kind, leg)]
            idx = [0, 1, 4, 19][: 4 if n == 20 else (3 if n == 5 else 2)] if n > 3 else [0, 1, 2]
            parts.append(f"{leg}: " + " ".join(f"#{i + 1} {statistics.median(r[i] for r in rows):.1f}" for i in idx))
        print(f"::notice title=snapdoc {arm} {kind} medians ms n={repeats}::" + "; ".join(parts))
