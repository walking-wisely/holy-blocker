# What outlives a process

Paths are the release build's. The development flavor uses its own app name, job labels, state
folder and logs. "Noticed by" names what would report the state without being asked; status
commands a person has to run are given in brackets.

| Thing | State | Moved there by | Noticed by |
| ----- | ----- | -------------- | ---------- |
| Signing identity, login keychain | absent | never created, keychain reset, `--rotate` midway | nothing (`bundle-status`) |
| | present | `create-dev-signing-identity.sh` | nothing |
| | replaced by a new certificate of the same name | `--rotate` | nothing |
| Installed app | absent | never installed, deleted by hand | launchd fails to start it |
| | installed | copy by hand, `stage-app` | nothing (`dispatch status`) |
| | older or differently signed than the job and grants expect | rebuild and copy | the agent warns if its signature is not stable |
| Installed proxy | absent | never copied, deleted | the daemon fails to launch it |
| | installed | copy by hand, `stage-proxy` | nothing (`dispatch status`) |
| | a different version from the app | copying one and not the other | nothing |
| Authority key and certificate files | absent | never created, deleted | the proxy exits at start |
| | usable | `ca-generate`; no manual-route code | nothing |
| | expired or within a day of it | time; the dispatcher issues 30 days | nothing (`ca-generate` replaces it when run) |
| | replaced while an older certificate is still trusted | `ca-generate` run again | nothing |
| System keychain certificate | absent | never added, `ca-uninstall`, `ca-remove`, by hand | nothing (`ca-status`) |
| | present and trusted | `ca-install` | nothing |
| | present, untrusted or denied | interrupted install or removal, by hand | nothing (`ca-status`) |
| | several of the same name | repeated installs of new certificates | nothing (`ca-remove` deletes all) |
| Firefox managed preference | absent | never set, `firefox-untrust` | nothing (`firefox-status`) |
| | enabled | `firefox-trust` | nothing |
| | disabled, or set by another administrator's policy | by hand, management tooling | nothing (`firefox-status`) |
| Daemon launch job | no file | never installed, `daemon-bootout`, by hand | nothing |
| | file present and loaded | bootstrap | nothing (`dispatch status`) |
| | file present, not loaded or disabled | by hand | nothing |
| Agent launch job | no file | never installed, by hand | nothing |
| | loaded | bootstrap by hand | nothing |
| | not loaded | by hand, the protected user can do this | nothing |
| Network proxy settings, per service | the person's own | before install, restore | nothing |
| | pointing at the running proxy | routing | nothing (`proxy-status`) |
| | pointing at a port nothing listens on | the daemon killed without restoring | nothing |
| | changed by someone else after routing | by hand, a VPN, management tooling | nothing (`proxy-status`) |
| | a service added after routing, never routed | new network hardware or VPN | nothing |
| Proxy snapshot file | absent | before routing, after restore | nothing |
| | holds the person's settings | routing | nothing |
| | left from an earlier run | the daemon killed without restoring | nothing |
| Accessibility and Screen Recording grants | not granted | before install, by hand | the agent prints it |
| | granted | the person | the agent, every 30 s, in its log |
| | revoked | the person, `tccutil` | the agent, every 30 s, in its log |
| | granted to an app that is no longer installed | removal | nothing |
| Daemon, agent and dispatcher logs | present, growing | running | nothing; only the dispatcher's log rotates |
| | left after removal | no code deletes them | nothing |
| Dispatcher, pinned certificate, staged copies | present | `install.sh`, stage commands | nothing (`dispatch status`) |
| | left after `revoke` | no code deletes them | nothing |
| Sudoers rule | present | `install.sh` | nothing |
| | absent | `revoke`, by hand, possibly an OS upgrade (untested) | the dispatcher stops being runnable |
