# Crossings between our own parts

What the flow relies on from macOS is an assumption and belongs in `assumptions.md`.

## Domain list into the app

| Contract | Who relies on it | Who guarantees it | Test |
| -------- | ---------------- | ----------------- | ---- |
| The list directory has a `current` slot and the key folder holds raw 32-byte `.pub` keys | `bundle`, then `run` | the `domain-blocklist` tool (not read) | `ProxyBlocklistTests`, with constructed folders |
| The key that signed the list is one of the keys given | the proxy | the person running the build | none found |

## Build output into privileged files

| Contract | Who relies on it | Who guarantees it | Test |
| -------- | ---------------- | ----------------- | ---- |
| What is copied in is what was built and signed | everything that later runs as root | development: signature check against the pin. Manual: nobody | `tools/dev-dispatch/test.sh`, path, name and pin checks |
| The app carries the libraries the daemon links | the daemon at launch | `bundle`, which warns and continues if one is missing | `AppBundleTests` |
| The staged app is the flavor and name the dispatcher expects | `stage-app` | the person running the build | `tools/dev-dispatch/test.sh`, name check |

## User account to root through the dispatcher

| Contract | Who relies on it | Who guarantees it | Test |
| -------- | ---------------- | ----------------- | ---- |
| Only the fixed commands run as root, on paths under the caller's home | the machine's owner | `dispatch` argument and path checks, the sudoers rule | `tools/dev-dispatch/test.sh` |

## Job definition from the app to the dispatcher

| Contract | Who relies on it | Who guarantees it | Test |
| -------- | ---------------- | ----------------- | ---- |
| `launchd-plist daemon` prints the XML after comment lines and names `/Applications/HolyBlockerDaemon.app` and `/usr/local/bin/mitm-proxy` | `daemon-bootstrap`, which rewrites both | `main.swift` and `AppBundle.swift` | none found; the dispatcher checks the result when run |

## Job definition to the running daemon

| Contract | Who relies on it | Who guarantees it | Test |
| -------- | ---------------- | ----------------- | ---- |
| The job's program, proxy path and state folder exist | `run` and `agent` | the person or the dispatcher who installed them | none found |
| The job's content is `run <proxy> <state folder>`, as root, kept alive | the daemon | `LaunchdJob` and `main.swift` | `AppBundleTests` for the job's fields |

## Authority files to the proxy and the trust store

| Contract | Who relies on it | Who guarantees it | Test |
| -------- | ---------------- | ----------------- | ---- |
| `data/ca/ca.crt` and `ca.key` under the state folder are a matching authority the proxy can parse | the proxy | development: `ca-generate`. Manual: nobody | none found across the two |
| The trusted certificate is the one whose key the proxy holds | every client of the proxy | whoever ran `ca-install` | none found |
| The certificate is named `Holy Blocker Local CA` | `ca-remove`, `dispatch status`, `ca_certificate_ok` | `ca-generate` | `tools/dev-dispatch/test.sh`, subject check |

## Daemon to proxy

| Contract | Who relies on it | Who guarantees it | Test |
| -------- | ---------------- | ----------------- | ---- |
| The proxy accepts `--blocklist-dir` and `--blocklist-key id:hex` | `run` | `mitm-proxy` argument parsing | each side tested alone; none found across the two |
| It listens on the port the daemon routes to | the whole network path | the proxy's default `127.0.0.1:8080`; the daemon passes no `--listen` | none found |
| An answering port means our proxy is ready | routing | `TCPListenerProbe`, which checks only that something accepts | `ProxySupervisorTests`, with a fake probe |
