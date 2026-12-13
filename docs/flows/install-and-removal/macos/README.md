# Protection is installed and removed, on macOS

How Holy Blocker gets onto a Mac and starts protecting, and how it is taken off again. Invariants
and attackers are on the [product page](../README.md). Traced by reading the code on 2026-12-10;
nothing was built or run. Evidence for everything here is `code-read`.

## Order

```
install:  [dispatcher] -> files in place -> authority -> trust -> Firefox trust
start:    daemon job -> proxy up -> traffic routed
          agent job -> permissions
remove:   daemon stopped -> settings restored    agent stopped
          Firefox policy    authority trust    [dispatcher withdrawn]    leftovers
```

Arrows are the intended order. Which of it the code enforces is in each step's "Comes after".

## Steps

- [Install](01-install.md): Set up the development dispatcher; Put the app and proxy in place;
  Create the certificate authority; Trust the certificate authority; Trust the authority in Firefox
- [Start](02-start.md): Register the daemon; Start the proxy; Route traffic through the proxy;
  Register the agent; Grant the agent its permissions
- [Remove](03-remove.md): Stop the daemon; Put the network settings back; Stop the agent; Remove the
  Firefox policy; Stop trusting the certificate authority; Withdraw the development dispatcher;
  Clear what is left behind

Also: [states](states.md), [hops](hops.md).

## Out of scope

- Building, signing and packaging. CI is to produce the package, which is not built yet, so today
  the software has to be built from source before any step here.
- Restart after a crash or reboot, and the daemon giving up on a failing proxy while running.
- Resisting or delaying removal.
- Building the domain list and the classifier model.
- What the proxy and the agent do with traffic and the screen once running.
- The development kill switch, which stops a development build's jobs and removes nothing.
- The planned installer (`mac-daemon.install`: a notarized app registered through SMAppService),
  which is not built.

## Not read

- `PermissionGate.swift` beyond its declarations.
- `packages/mitm-proxy` beyond `main.rs` and certificate loading; its argument parser by search only.
- `packages/domain-blocklist`, `packages/text-policy-ffi`, `packages/image-sandbox-ffi`,
  `build-ffi.sh`, `test.sh`, `Package.swift`.
- Test bodies. Test names only.
- `docs/status/native-modules-mac-daemon.md` and the mac-daemon plan, beyond searches and step files.

## Not analysed yet

- `01-install.md`
- `02-start.md`
- `hops.md`
