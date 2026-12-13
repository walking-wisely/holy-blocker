# Runtime flows

One folder per product flow, with one subfolder per OS that realizes it: its steps, states, hops,
failure modes, threats, data handling and assumptions. Written and re-verified with the
`flow-docs` skill ([why](../decisions/flow-documentation.md)). Devices and OS versions are in
[environment.md](environment.md).

No flow is documented yet. Until one is, [`product/flows/`](../product/flows/) holds the older
descriptions, parts of which predate the current code.

## The flows

Derived from the code on 2026-12-10 by reading it; nothing was built or run for this list. `built`
means a call chain exists in source, not that it was observed working. `planned` is wanted by the
owner and not built.

| Flow                                    | macOS                                           | Android                                               |
| --------------------------------------- | ----------------------------------------------- | ----------------------------------------------------- |
| A listed site is refused                | built                                           | built                                                 |
| A web page's content is filtered        | partly: URL and HTML on HTTPS; images unscanned | not possible [1]; given up                            |
| Text on screen is covered               | partly: nothing installs the agent              | built                                                 |
| Imagery on screen is covered            | partly: needs a model and thresholds            | planned: frames are captured, nothing classifies them |
| A chosen app and its sites are blocked  | planned                                         | partly: enforced, but nothing can add an app          |
| Protection is installed and removed     | partly: manual commands and the dev installer   | built                                                 |
| Protection survives reboot and crashes  | partly: the daemon returns, the agent does not  | partly: screen capture needs consent again            |
| Turning protection off takes a delay    | not built                                       | built                                                 |
| Removal attempts are resisted           | planned                                         | partly: only for manufacturers with a profile         |
| Loss of protection is noticed and shown | partly: written to the log only                 | partly: nothing shows the tamper log                  |
| The domain list is built and shipped    | built, run by hand on the build machine         | built, run by hand on the build machine               |

[1] Apps targeting API 24 and later do not trust a user-added certificate, so there is no general
HTTPS interception on stock Android ([content interception](../decisions/content-interception.md)).

Windows has parts that are not connected into any flow. The desktop panel is not connected to a
daemon.

### Feasibility not yet checked

A `planned` cell assumes the platform allows it. Check these before planning the work in detail:

- removal attempts can be resisted on macOS against a standard account;
- imagery classification on Android keeps up with captured frames on a supported device;
- screen-based imagery detection stays useful when capture needs consent after every reboot;
- a chosen app can be identified and blocked on macOS.

### Older pages

`block.md` is replaced by the filtering and covering flows, and `override-gate.md` by the turn-off
delay. No flow in code matches `warn-interstitial.md`, `protection-mode-change.md` or
`partner-setup.md`; they stay until their content is moved or dropped.

```
python -m tools.plan.flowdoc check   # grids complete, findings well formed
python -m tools.plan.flowdoc queue   # findings waiting for the owner's verdict
```
