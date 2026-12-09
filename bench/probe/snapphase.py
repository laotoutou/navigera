"""Where the WebDriver engines' snapshot walk (src/wd/snapshot.js) spends its time.

Each variant is snapshot.js with one part taken out (or done another way),
run in the page on a fresh load of page_a: once (first: compile, first ids,
first style reads of the document), then four more times (repeat: the mean
of the four, which also gets under Firefox's 1 ms timer clamp). The variants
rotate order per round. `same` says whether a variant's JSON equals the
full walk's (the ones meant to give the same answer must).

  full        snapshot.js as it is
  two_props   only display + text-transform read from the computed style
  no_cs       no getComputedStyle at all (constants)
  no_box      no getBoundingClientRect (zeros)
  no_attrs    no attribute loop
  attr_names  attributes by getAttributeNames + getAttribute (same answer)
  attr_guard  attr_names with the guards that make it exact
  no_intern   strings not interned (every str() is 0)
  no_ids      no node ids (every id 0)
  stringify   JSON.stringify of the full walk's answer (timed alone)

Numbers as JSON lines on stdout; medians in one ::notice line per page.
"""
import json, os, statistics, subprocess, sys, time

exe, base, rounds = sys.argv[1], sys.argv[2], int(sys.argv[3])
pages = sys.argv[4].split(",") if len(sys.argv) > 4 else ["page_a"]
src = open(os.path.join(os.path.dirname(__file__), "..", "..", "src", "wd", "snapshot.js")).read().strip()
env = {k: v for k, v in os.environ.items() if k != "NAVIGERA_OUTPUT"}
S = "snapphase"


def sub(text, old, new):
    if text.count(old) != 1:
        raise SystemExit(f"variant edit not found once: {old[:60]!r}")
    return text.replace(old, new)


STYLE6 = "const cursor = cs.cursor, pe = cs.pointerEvents, op = cs.opacity, vis = cs.visibility, content = cs.content, cv = cs.contentVisibility;"
ATTRS = "const at = n.attributes;\n                for (let k = 0; k < at.length; k++) { const a = at[k]; attrs.push(str(a.name), str(a.value)); }"
VARIANTS = {
    "full": src,
    "two_props": sub(src, STYLE6, "const cursor = 'auto', pe = 'auto', op = '1', vis = 'visible', content = 'normal', cv = 'visible';"),
    "no_cs": sub(src, "const cs = view.getComputedStyle(n);",
                 "const cs = { display: 'block', textTransform: 'none', cursor: 'auto', pointerEvents: 'auto', opacity: '1', visibility: 'visible', content: 'normal', contentVisibility: 'visible' };"),
    "no_box": sub(src, "const r = n.getBoundingClientRect();", "const r = { left: 0, top: 0, width: 0, height: 0 };"),
    "no_attrs": sub(src, ATTRS, ""),
    "attr_names": sub(src, ATTRS, "const an = n.getAttributeNames();\n                for (let k = 0; k < an.length; k++) { const nm = an[k]; attrs.push(str(nm), str(n.getAttribute(nm))); }"),
    # attr_names made exact: an element whose names are not all lowercase
    # (getAttribute lowercases on HTML elements) or not unique (setAttributeNS
    # can give two attributes one qualified name), or has more than 16, reads
    # them as Attr nodes as before.
    "attr_guard": sub(src, ATTRS, "const an = n.getAttributeNames(), na = an.length;\n                let fast = na <= 16;\n                for (let k = 0; fast && k < na; k++) { const nm = an[k]; if (/[A-Z]/.test(nm)) fast = false; else for (let b = 0; b < k; b++) if (an[b] === nm) { fast = false; break; } }\n                if (fast) for (let k = 0; k < na; k++) { const nm = an[k]; attrs.push(str(nm), str(n.getAttribute(nm))); }\n                else { const at = n.attributes; for (let k = 0; k < at.length; k++) { const a = at[k]; attrs.push(str(a.name), str(a.value)); } }"),
    "no_intern": sub(src, "s = String(s);\n        let i = index.get(s);\n        if (i === undefined) { i = strings.length; strings.push(s); index.set(s, i); }\n        return i;", "return 0;"),
    "no_ids": sub(src, "N.backendNodeId.push(idOf(n));", "N.backendNodeId.push(0);"),
}


def nv(*a):
    t = time.perf_counter()
    r = subprocess.run([exe, "--session", S, *a], capture_output=True, text=True, env=env)
    ms = (time.perf_counter() - t) * 1000
    if r.returncode != 0:
        raise SystemExit(f"{a[0]} failed: {r.stdout[-400:]} {r.stderr[-400:]}")
    return ms, r.stdout.strip()


def val(out):
    try:
        v = json.loads(out)
    except ValueError:
        return out
    return v.get("result", v) if isinstance(v, dict) else v


def timed(fn_src):
    # first run, then the mean of four; the answer's length and a hash of it
    # (FNV-1a over the JSON) to tell whether it is the full walk's.
    return ("() => { const f = (" + fn_src + "); const t0 = performance.now(); const a = f(400000);"
            " const t1 = performance.now(); for (let k = 0; k < 4; k++) f(400000); const t2 = performance.now();"
            " const j = JSON.stringify(a); let h = 2166136261; for (let k = 0; k < j.length; k++) { h ^= j.charCodeAt(k); h = Math.imul(h, 16777619) >>> 0; }"
            " return [t1 - t0, (t2 - t1) / 4, j.length, h]; }")


STRINGIFY = ("() => { const f = (" + src + "); const a = f(400000); const t0 = performance.now();"
             " for (let k = 0; k < 5; k++) JSON.stringify(f === null ? 0 : a); return (performance.now() - t0) / 5; }")

if os.environ.get("NAVIGERA_FIREFOX"):
    nv("start", "--engine", "firefox", "--executable", os.environ["NAVIGERA_FIREFOX"])
else:  # a dry run of the probe itself on Chrome
    nv("start", "--chromium", os.environ["CHROME_BIN"])
try:
    for page in pages:
        url = f"{base}/{page}.html"
        nv("goto", url)  # the browser's first document: not counted
        rows = []
        names = list(VARIANTS)
        for i in range(rounds):
            # Rotated: over a multiple of 8 rounds every variant runs in
            # every slot equally often (times can drift along a round).
            order = names[i % len(names):] + names[:i % len(names)]
            row = {"page": page, "round": i, "order": " ".join(order)}
            full_hash = None
            res = {}
            for name in order:
                nv("goto", url)
                time.sleep(0.15)
                _, out = nv("eval", timed(VARIANTS[name]))
                first, rep, length, h = val(out)
                res[name] = (first, rep, length, h)
            full_hash = res["full"][3]
            for name, (first, rep, length, h) in res.items():
                row[f"{name}_first"] = first
                row[f"{name}_rep"] = rep
                row[f"{name}_bytes"] = length
                row[f"{name}_same"] = h == full_hash
            nv("goto", url)
            time.sleep(0.15)
            _, out = nv("eval", STRINGIFY)
            row["stringify"] = val(out)
            rows.append(row)
            print(json.dumps(row), flush=True)
        parts = []
        for k in rows[0]:
            xs = [r[k] for r in rows if isinstance(r[k], (int, float)) and not isinstance(r[k], bool) and k != "round"]
            if xs and not k.endswith("_bytes"):
                parts.append(f"{k} {statistics.median(xs):.2f}/{statistics.mean(xs):.2f}")
        same = [k[:-5] for k in rows[0] if k.endswith("_same") and all(r[k] for r in rows)]
        print(f"::notice title=snapphase {page} median/mean ms n={len(rows)}::" + ", ".join(parts)
              + " | same as full: " + " ".join(same) + f" | full bytes {rows[0]['full_bytes']}")
finally:
    subprocess.run([exe, "--session", S, "quit"], capture_output=True, env=env)
