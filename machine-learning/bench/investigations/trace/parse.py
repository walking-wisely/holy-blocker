import sys, statistics, collections, xml.etree.ElementTree as ET
from pathlib import Path
def rows(path):
    root = ET.parse(path).getroot()
    ids = {e.get("id"): e for e in root.iter() if e.get("id")}
    cols = [c.findtext("mnemonic") for c in root.find(".//schema").findall("col")]
    for r in root.iter("row"):
        yield {c: ids.get(e.get("ref"), e) for c, e in zip(cols, list(r))}
d = str(Path(__file__).resolve().parent) + "/"
for u in ("CPU_AND_NE", "CPU_AND_GPU"):
    ane = collections.defaultdict(list)
    for r in rows(d + f"{u}.ane-hw-intervals.xml"):
        ane[r["event-label"].get("fmt")].append(int(r["duration"].text) / 1e6)
    print(u, "ANE:", {k: (len(v), round(statistics.median(v), 2)) for k, v in ane.items()})
    g = list(rows(d + f"{u}.metal-gpu-intervals.xml"))
    print(" gpu cols", list(g[0]) if g else None)
    by = collections.defaultdict(float); n = collections.Counter()
    for r in g:
        p = r.get("process"); k = p.get("fmt").split(" (")[0] if p is not None and p.get("fmt") else "?"
        by[k] += int(r["duration"].text) / 1e6; n[k] += 1
    print(" GPU total ms by process", {k: (n[k], round(v)) for k, v in sorted(by.items(), key=lambda x: -x[1])[:5]})
