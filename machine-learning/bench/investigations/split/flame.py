import json, html
from pathlib import Path
HERE = Path(__file__).resolve().parent
P = {r["stage"]: r for r in json.load(open(HERE / "prefix.json"))}
R = json.load(open(HERE / "results.json"))
def stack(u):
    c = lambda n: P[n][u]
    att = [("norm + q,k,v projections", c("qkv") - c("start")),
           ("2D rotary position embedding", c("rope") - c("qkv")),
           ("attention: q·kᵀ, softmax, ·v", c("attn@v") - c("rope")),
           ("output projection", c("attn out_proj") - c("attn@v"))]
    mlp = c("mlp fc2") - c("attn out_proj")
    block = sum(v for _, v in att) + mlp
    patch = R["patch_embed"][u] - R["test.copy_only"][u]
    return (f"sum of parts", [
        ("patch embed", patch, []),
        ("12 transformer blocks", 12 * block, [
            ("attention", 12 * sum(v for _, v in att), [(n, 12 * v, []) for n, v in att]),
            ("MLP (SwiGLU)", 12 * mlp, [])])]), patch + 12 * block
graphs = [("Neural Engine", "CPU_AND_NE"), ("GPU", "CPU_AND_GPU")]
scale = 1100 / max(stack(u)[1] for _, u in graphs)
H, COL = 34, {"patch": "#8e7cc3", "12": "#b0b7c3", "attention": "#e8743b", "MLP": "#4a90d9", "norm": "#f2a65a",
              "2D": "#f6c453", "output": "#f7d9a8", "sum": "#d9dde3"}
def color(n):
    if n.startswith("attention:"): return "#d9480f"
    return next(v for k, v in COL.items() if n.startswith(k))
out, y = [], 20
def draw(name, val, kids, x, y):
    w = val * scale
    label = f"{name}  {val:.1f} ms"
    out.append(f'<g><title>{html.escape(label)}</title><rect x="{x:.1f}" y="{y}" width="{max(w - 1, 0.5):.1f}" height="{H - 2}" rx="3" fill="{color(name)}"/>')
    text = label if len(label) * 7.2 < w else (f"{val:.1f}" if w > 30 else "")
    out.append(f'<text x="{x + 5:.1f}" y="{y + 21}">{html.escape(text)}</text></g>')
    for n, v, k in kids:
        draw(n, v, k, x, y + H); x += v * scale
for title, u in graphs:
    (name, kids), total = stack(u)
    out.append(f'<text x="10" y="{y}" class="t">{title}: parts sum to {total:.1f} ms, whole model measured {R["whole"][u]:.1f} ms</text>')
    draw("sum of parts", total, kids, 10, y + 10)
    y += 10 + 4 * H + 40
legend = "Width is time; both graphs share one scale. Block parts are one block's measured slices × 12. Hover for names and values."
out.append(f'<text x="10" y="{y}">{legend}</text>')
open(HERE / "flamegraph.svg", "w").write(f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{y + 20}" font-family="Menlo, monospace" font-size="12"><style>.t{{font-size:15px;font-weight:bold}}</style><rect width="100%" height="100%" fill="#fff"/>' + "".join(out) + "</svg>")
for _, u in graphs:
    (_, kids), total = stack(u)
    print(u, round(total, 1))
    def show(ks, d=1):
        for n, v, k in ks:
            print("  " * d + f"{n}: {v:.2f}"); show(k, d + 1)
    show(kids)
