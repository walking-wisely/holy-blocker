# Runtime flows

One folder per product flow, with one subfolder per OS that realizes it: its steps, states, hops,
failure modes, threats, data handling and assumptions. Written and re-verified with the
`flow-docs` skill ([why](../decisions/flow-documentation.md)). Devices and OS versions are in
[environment.md](environment.md).

No flow is documented yet. Until one is, [`product/flows/`](../product/flows/) holds the older
descriptions, parts of which predate the current code.

```
python -m tools.plan.flowdoc check   # grids complete, findings well formed
python -m tools.plan.flowdoc queue   # findings waiting for the owner's verdict
```
