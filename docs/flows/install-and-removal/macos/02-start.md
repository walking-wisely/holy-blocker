---
covers:
  - native-modules/mac-daemon/Sources/MacDaemon/LaunchdJob.swift
  - native-modules/mac-daemon/Sources/MacDaemon/ProxySupervisor.swift
  - native-modules/mac-daemon/Sources/MacDaemon/ProxyProcess.swift
  - native-modules/mac-daemon/Sources/MacDaemon/ProxyConfiguration.swift
  - native-modules/mac-daemon/Sources/MacDaemon/NetworkServices.swift
  - native-modules/mac-daemon/Sources/MacDaemon/ProxyBlocklist.swift
  - native-modules/mac-daemon/Sources/MacDaemon/PermissionGate.swift
  - native-modules/mac-daemon/Sources/holy-blocker-macd/main.swift
  - tools/dev-dispatch/dispatch
  - packages/mitm-proxy/src/main.rs
---

# Start

This phase ends the first time protection runs. What happens at later boots and after crashes
belongs to the flow "Protection survives reboot and crashes".

## Register the daemon

- Comes after: the app and proxy are in place
- Does: `launchd-plist daemon` prints a job that runs `run` at boot and keeps it alive. Manual route: the person saves it to `/Library/LaunchDaemons` and runs `launchctl bootstrap`. Development route: `daemon-bootstrap` re-checks both signatures, rewrites the two paths to the root-owned copies, installs the job and loads it.
- Runs as: root
- Reads / writes: writes `/Library/LaunchDaemons/com.holyblocker.daemon.plist`; the job logs to `/var/log/holy-blocker-daemon.log`
- State move: no job to job loaded, starting `run`

## Start the proxy

- Comes after: the daemon job is loaded; the certificate authority exists
- Does: `run` checks the bundled domain list, refusing to go on without a usable one, launches the proxy in the state folder with the list and its keys, and waits up to about five seconds for the port to answer, retrying with growing delays. The proxy loads the authority and the list, then listens on `127.0.0.1:8080`.
- Runs as: root, the daemon and its child
- Reads / writes: reads the app's resources and `data/ca`
- State move: not listening to listening, or the daemon gives up and exits

## Route traffic through the proxy

- Comes after: the proxy answers; enforced by the supervisor
- Does: records each enabled network service's web proxy, secure web proxy and bypass list in a snapshot file, then points both proxies at the local port and sets the daemon's bypass list.
- Runs as: root
- Reads / writes: `networksetup`; writes `proxy-snapshot.json` in the state folder
- State move: the person's settings to routed through the proxy

## Register the agent

- Comes after: the app is in place; nothing enforced
- Does: the person runs `launchd-plist agent` in their own session, saves the job to their `LaunchAgents` folder and loads it. Image thresholds set in that shell are written into the job. No script or dispatcher command does this.
- Runs as: the protected user
- Reads / writes: writes `~/Library/LaunchAgents/com.holyblocker.agent.plist`; the job logs to `~/Library/Logs/holy-blocker-agent.log`
- State move: no job to agent running in the graphical session

## Grant the agent its permissions

- Comes after: the agent is running from the app
- Does: at start the agent asks for Accessibility if it lacks it. Screen Recording is granted by hand in System Settings; without it the agent runs on text only and never asks.
- Runs as: the person, in System Settings
- Reads / writes: the system's permission database, which our code only queries
- State move: agent blind to agent able to read, and optionally capture, the screen
