# Data touched by removal

Covers the [remove phase](03-remove.md): what removal creates, reads and deletes, and what earlier
data outlives it. Paths are the release build's. Everything is `code-read` unless marked
`untested`; nothing was run. No code path in what was read sends any of this off the device. Copies
the system itself may send or back up are marked `untested`.

## Stop the daemon

| Data | Created at step | Stored where | Kept how long | Who can read it | Leaves the device |
| ---- | --------------- | ------------ | ------------- | --------------- | ----------------- |
| Daemon job file: program, proxy and state folder paths, log path | Register the daemon | `/Library/LaunchDaemons/com.holyblocker.daemon.plist` | deleted by hand or by `daemon-bootout` | any local account (mode 644 on the development route; manual route untested) | no |
| Proxy arguments: blocklist folder, public key ids and keys (hop "Daemon to proxy") | Start the proxy | process arguments | until the proxy exits | local process listings (untested) | no |
| Proxy's in-memory data: leaf certificates keyed by host name, leaf key, authority key | Start the proxy | memory of `mitm-proxy` | until the proxy exits | root | no; swap and core files untested |
| Daemon's own lines: proxy path and address, blocklist on or off, `restored network settings`, error text | Start the proxy, Put the network settings back | `/var/log/holy-blocker-daemon.log` | no rotation or deletion in our code | any local account (file mode set by launchd, untested) | no |
| Proxy's lines, inherited from the daemon's stdout and stderr: default filter is `mitm_proxy=debug,warn`, so method, host and port of each plain-HTTP request it forwards, and connection errors that can name a host, server name or request target | Start the proxy | the same log | the same | the same | no |
| `launchctl` output on the development route | Stop the daemon | discarded to `/dev/null` | not kept | nobody | no |

## Put the network settings back

| Data | Created at step | Stored where | Kept how long | Who can read it | Leaves the device |
| ---- | --------------- | ------------ | ------------- | --------------- | ----------------- |
| Snapshot of each enabled service: service name, web and secure proxy server, port and state, bypass list | Route traffic through the proxy | `proxy-snapshot.json` in the state folder | deleted after a restore that gets through every service; otherwise kept | any local account (atomic write by root with the default umask, untested) | no; backups untested |
| The same values passed back to the system | Put the network settings back | `networksetup` arguments, then the system's network preferences | the person's settings | process listings while the command runs (untested) | no |
| Failed command: full arguments, exit code and `networksetup` error text | Put the network settings back | the daemon log, or the terminal for `proxy-restore` | as the log | as the log | no |
| `proxy-status` output, if used to check the result: service names, proxies, bypass lists | Put the network settings back | terminal | scrollback | whoever sees the terminal | no |

## Stop the agent

| Data | Created at step | Stored where | Kept how long | Who can read it | Leaves the device |
| ---- | --------------- | ------------ | ------------- | --------------- | ----------------- |
| Agent job file: executable path, log path under the home folder, image thresholds if set | Register the agent | `~/Library/LaunchAgents/com.holyblocker.agent.plist` | deleted by hand | that user and root | no; backups untested |
| `launchd-plist agent` output, used to get the unload command: the whole job file | Stop the agent | terminal | scrollback | whoever sees the terminal | no |
| Agent log: a status line on each change and at least every 10 s (frame size, grant state, count of on-screen characters, verdict and score, overlay state), `hiding: <bundle id>` for a blocked app, `tamper:` events that include local account names | Register the agent | `~/Library/Logs/holy-blocker-agent.log` | no rotation or deletion in our code | that user and root | no; backups untested |
| Latest capture buffer (the last captured frame), extracted text, last verdict, permission snapshot with account names | Register the agent | agent memory | until the agent exits | root, that user | no |

## Remove the Firefox policy

| Data | Created at step | Stored where | Kept how long | Who can read it | Leaves the device |
| ---- | --------------- | ------------ | ------------- | --------------- | ----------------- |
| Every key of the managed Firefox domain, other administrators' policies included, read and rewritten | Trust the authority in Firefox | memory, then `/Library/Preferences/org.mozilla.firefox.plist` | other keys stay; the file is deleted when empty. No record of the earlier value of our key is kept | any local account (untested) | no |
| Printed state or `writeFailed` with the domain name | Remove the Firefox policy | terminal | scrollback | whoever sees the terminal | no |

## Stop trusting the certificate authority

| Data | Created at step | Stored where | Kept how long | Who can read it | Leaves the device |
| ---- | --------------- | ------------ | ------------- | --------------- | ----------------- |
| Certificate `Holy Blocker Local CA` and its trust setting | Trust the certificate authority | System keychain, admin trust settings | removed by `ca-uninstall` or `ca-remove`; whether `ca-remove` also clears the admin trust record is untested | any local account | no |
| Authority private key (`ca.key`, mode 600 root) and certificate (`ca.crt`, 644) on the development route | Create the certificate authority | `data/ca` under the state folder | neither removal command touches them | key: root; certificate: any account | no; backups untested |
| Certificate path and `security` error text on failure | Stop trusting the certificate authority | terminal | scrollback | whoever sees the terminal | no |
| Count of removed certificates | Stop trusting the certificate authority | terminal | scrollback | whoever sees the terminal | no |

## Withdraw the development dispatcher

| Data | Created at step | Stored where | Kept how long | Who can read it | Leaves the device |
| ---- | --------------- | ------------ | ------------- | --------------- | ----------------- |
| Sudoers rule naming the user | Set up the development dispatcher | `/etc/sudoers.d/holy-blocker` | deleted by `revoke` | root | no |
| Dispatch log: UTC time, caller name, verb, arguments (cut at 300 characters, home paths for stage commands), exit code; every removal verb adds two lines | Set up the development dispatcher, and every dispatcher command | `/var/log/holy-blocker-dispatch.log` and `.1` | rotates past 256 KiB into one backup; survives `revoke` | root | no |
| `sudo`'s own record of each call: user, working folder, command (untested) | every dispatcher command | system log | set by macOS (untested) | administrators (untested) | untested |
| Dispatcher script, pinned certificate hash, staged app and proxy | Set up the development dispatcher, Put the app and proxy in place | `/usr/local/libexec/holy-blocker` | survive `revoke` | any local account (untested for the app's contents) | no |
| Scratch folders: authority key and certificate (`ca-generate`), certificate copies, job file | Create the certificate authority and later commands | `stage.*` and `cert.*` in the same folder | deleted on exit; left behind if the process is killed outright (untested) | root for `stage.*` (`mktemp -d`) | no |

## Clear what is left behind

| Data | Created at step | Stored where | Kept how long | Who can read it | Leaves the device |
| ---- | --------------- | ------------ | ------------- | --------------- | ----------------- |
| App bundle with the domain list, keys and model; proxy binary | Put the app and proxy in place | `/Applications`, `/usr/local/bin/mitm-proxy` | until deleted by hand | any local account | no |
| State folder: `data/ca`, any snapshot | Create the certificate authority, Route traffic through the proxy | `/Library/Application Support/HolyBlocker` | until deleted by hand | as per file above | no; backups untested |
| Daemon and agent logs | Register the daemon, Register the agent | `/var/log`, `~/Library/Logs` | until deleted by hand | as above | no; backups untested |
| Permission grants for our bundle identifier and signature | Grant the agent its permissions | the system's permission database | until the person removes them | the system, System Settings | no |
| Code-signing private key, certificate and its code-signing trust | before Set up the development dispatcher | login keychain | until deleted by hand | that user | no; backups untested |
| Crash reports of the daemon, proxy or agent, if one crashed (untested) | any run | `/Library/Logs/DiagnosticReports`, `~/Library/Logs/DiagnosticReports` | set by macOS (untested) | untested | untested; depends on the Mac's analytics setting |

## Findings

The authority key, a saved but disabled proxy, and the grants and signing key that outlive removal
are recorded as [failure findings](03-remove.md) only.

### The daemon log keeps hosts the person visited after protection is removed

The job sends the daemon's output to a file, the proxy inherits it, and the proxy logs at `debug` by
default, which records the host of each plain-HTTP request and can record hosts of failed
connections. No removal step deletes or trims the file. The planned root policy store step sends this
output to `/dev/null`; it is not built.

- Step: Clear what is left behind
- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided

### The agent log keeps a record of blocked content after protection is removed

It holds times, verdicts and scores, the identifiers of apps that were hidden, and local account
names. The privacy inventory describes macOS verdicts as held in memory only.

- Step: Clear what is left behind
- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided

### The settings snapshot stays on disk when no restore completes

It stays after a daemon killed outright, after a failed `networksetup` call, and when a later run
stops before it has routed traffic; nothing else removes the state folder. It records the person's proxy servers and
bypass list, which can name internal hosts.

- Step: Put the network settings back
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: none
- Verdict: undecided

### A failed restore copies the person's network settings into the log

The error carries every argument of the failed command, so a bypass list or proxy address lands in
the daemon log, which outlives removal.

- Step: Put the network settings back
- Handling: not handled
- Evidence: code-read
- Detection: the error line itself, if someone reads the log
- Verdict: undecided

### Withdrawing the dispatcher leaves its log, pinned certificate and staged copies

`revoke` deletes only the sudoers rule. The log names who ran what and when, with home paths; it is
bounded in size and not in time.

- Step: Withdraw the development dispatcher
- Handling: not handled
- Evidence: code-read
- Detection: none
- Same defect as: The authority's private key and other files stay unless the person knows to delete them
- Verdict: undecided

### Backups and crash reports can keep our data where removal does not reach

Our code excludes neither the state folder nor the logs from backup, so copies of the authority
key, snapshot and logs may exist in Time Machine. Whether macOS backs these paths up, writes crash
reports for these processes or shares them was not checked.

- Step: Clear what is left behind
- Handling: not handled
- Evidence: untested
- Detection: none
- Verdict: undecided
