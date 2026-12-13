---
covers:
  - tools/dev-dispatch/dispatch
  - native-modules/mac-daemon/Sources/MacDaemon/ProxyConfiguration.swift
  - native-modules/mac-daemon/Sources/MacDaemon/ProxySupervisor.swift
  - native-modules/mac-daemon/Sources/MacDaemon/LaunchdJob.swift
  - native-modules/mac-daemon/Sources/MacDaemon/CATrust.swift
  - native-modules/mac-daemon/Sources/MacDaemon/FirefoxTrust.swift
  - native-modules/mac-daemon/Sources/holy-blocker-macd/main.swift
---

# Remove

No uninstaller exists. Removal is a set of separate commands and manual work, and no code sets
their order. This is removal by someone entitled to remove; resisting it and delaying it are other
flows.

## Stop the daemon

- Comes after: nothing enforced
- Does: `launchctl bootout` unloads the job. Manual route: the person also deletes the job file. Development route: `daemon-bootout` does both.
- Runs as: root
- Reads / writes: removes `/Library/LaunchDaemons/com.holyblocker.daemon.plist`
- State move: daemon running to not loaded

### The dispatcher reports success when the unload fails and still deletes the job file

- Class: fails
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: `dispatch status`, run by hand, still prints `daemon: loaded`. `daemon-bootout` discards the output and exit status of `launchctl bootout` and exits 0.
- Verdict: undecided

### A stop during a proxy restart can outlast launchd's patience and leave the settings unrestored

- Class: slow-or-hangs
- Fails: closed
- Handling: not handled
- Evidence: untested
- Detection: none. The stop flag is read only between liveness checks. A proxy that keeps dying holds one check for up to about 39 s (backoff 0.5 to 8 s plus five 4.75 s health polls). The job sets no `ExitTimeOut`, and whether launchd's default kills the daemon before the restore runs has not been observed. The 39 s is the worst case, after which the daemon gives up and restores by itself. After a kill the snapshot remains until another start overwrites it.
- Breaks: 2
- Verdict: undecided

### A job file left behind loads the daemon again at the next boot and routes the device again

- Class: crashes-midway
- Fails: closed
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: none. `daemon-bootout` deletes the file after unloading, but an interruption between the two, or a manual `bootout` alone, leaves a `RunAtLoad` job. `launchd-plist` prints the unload command and says nothing about the file. If the certificate has been removed by then, HTTPS fails.
- Verdict: undecided

### A proxy process may outlive a daemon that is killed

- Class: crashes-midway
- Fails: neither
- Handling: not handled
- Evidence: untested
- Detection: none. The daemon terminates its child only on its own shutdown path. Whether launchd also kills the child has not been observed; a survivor would keep the port and the authority key in use after removal.
- Verdict: undecided

### Nothing says that network filtering has stopped

- Class: fails-open-silently
- Fails: open
- Handling: not handled
- Evidence: code-read
- Detection: none. The agent watches permissions and does not look at the daemon job or the proxy settings; its screen layer keeps running, so protection still looks present. The only records are the dispatcher log, which logs `exit=0` whether or not anything was unloaded, and an undated "restored network settings" line in the daemon log.
- Breaks: 1
- Verdict: undecided

### A switch in System Settings may turn the daemon off with one action

- Class: user-bypasses
- Fails: open
- Handling: not handled
- Evidence: untested
- Detection: none in our code. Whether the Login Items background list offers a switch for this job, and what it does to a loaded daemon, has not been observed.
- Verdict: undecided

### On a development machine any program of the developer's account can unload the daemon without a password

- Class: user-bypasses
- Fails: open
- Handling: not handled
- Evidence: code-read
- Detection: a line in the dispatcher's log, which only root can read.
- Attacker: another program on the device, on the development route
- Breaks: 3
- Verdict: undecided

## Put the network settings back

- Comes after: the daemon is told to stop, or a person runs the command
- Does: on SIGINT or SIGTERM the daemon replays the snapshot, deletes it and then stops the proxy. `proxy-restore` replays it by hand. With no snapshot it does nothing. A service that had no proxy gets blank fields and the proxy switched off.
- Runs as: root
- Reads / writes: `proxy-snapshot.json`; `networksetup`
- State move: routed through the proxy to the settings recorded at routing time

### One service that cannot be restored stops the restore for all the services after it

- Class: fails
- Fails: closed
- Handling: not handled
- Evidence: code-read
- Detection: an error in the daemon log or on the terminal. The first failing `networksetup` call, for example for a service renamed or removed since routing, throws out of the loop. The snapshot stays, so every retry stops at the same place. An unreadable JSON snapshot throws too. The daemon then exits without reaching the step that stops the proxy.
- Breaks: 2, 6
- Verdict: undecided

### A networksetup call that never returns holds the restore for ever

- Class: slow-or-hangs
- Fails: closed
- Handling: not handled
- Evidence: code-read
- Detection: none. The command runner has no timeout, so `proxy-restore` or the stopping daemon waits until someone kills it, with some services restored and some not.
- Verdict: undecided

### A snapshot that was not deleted is replayed again later

- Class: runs-twice
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: none. Deletion failure is ignored. An administrator running `proxy-restore` without root may be able to set the proxies but not delete the root-owned file (untested), and a later run would write the old settings over newer ones.
- Verdict: undecided

### A restart after an unclean stop records our own proxy as the person's settings

- Class: crashes-midway
- Fails: closed
- Handling: not handled
- Evidence: code-read
- Detection: none. After a kill, power cut or failure part way through routing or restoring, the next daemon start snapshots the current settings and overwrites the file. Restore then writes our proxy back, and the device points at a port with nothing behind it once the daemon is gone.
- Breaks: 2, 6
- Verdict: undecided

### Restore reports success when it found no snapshot

- Class: dependency-down
- Fails: closed
- Handling: not handled
- Evidence: code-read
- Detection: none. A missing or unreadable file returns without doing anything, and `proxy-restore` prints `restored from snapshot` while the daemon prints `restored network settings`. A binary using another state folder gets the same answer. A file that opens but does not decode is reported as a failure.
- Breaks: 2, 6
- Verdict: undecided

### A saved proxy that was switched off or could not be parsed comes back blank

- Class: bad-input
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: none. Any setting that was not enabled, or that the parser returned nothing for, is restored as an empty server and port 0, so a server the person had saved is lost. The snapshot, the only copy, is then deleted.
- Breaks: 6
- Verdict: undecided

### Proxy authentication is not part of the snapshot

- Class: bad-input
- Fails: neither
- Handling: not handled
- Evidence: untested
- Detection: none. Only enabled, server and port are recorded. What `networksetup` does to a stored username and password across routing and restore has not been observed.
- Verdict: undecided

### Restore overwrites settings changed since routing

- Class: bad-input
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: none. The current settings are not compared with what the daemon wrote, so a change made since by the person, a VPN or management tooling is replaced.
- Verdict: undecided

### A daemon that dies without restoring leaves the network pointed at nothing and nothing says to restore

- Class: gap-between-steps
- Fails: closed
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: none beyond the network not working. While the job stays loaded `KeepAlive` starts the daemon again; if it is unloaded, disabled or cannot start, someone has to know to run `proxy-restore`. A `run` started in a terminal handles only SIGINT and SIGTERM, so closing the window is one way there.
- Breaks: 2
- Verdict: undecided

### Restoring while the daemon is still running ends network filtering with no sign

- Class: out-of-order
- Fails: open
- Handling: not handled
- Evidence: code-read
- Detection: `proxy-status`, run by hand. The daemon applies the settings once per run and afterwards checks only that the proxy process is alive.
- Verdict: undecided

### Turning the system proxy off by hand ends filtering and the daemon does not put it back

- Class: user-bypasses
- Fails: open
- Handling: not handled
- Evidence: code-read
- Detection: `proxy-status`, run by hand. Invariant 3 names this as an action that must not be enough.
- Attacker: the administrator in solo use, or a program in an administrator's session
- Breaks: 3
- Verdict: undecided

## Stop the agent

- Comes after: nothing enforced
- Does: the person unloads the agent job and deletes its file; `launchd-plist agent` prints the unload command.
- Runs as: the protected user
- Reads / writes: removes `~/Library/LaunchAgents/com.holyblocker.agent.plist`
- State move: agent running to not loaded

### The printed unload command targets whoever asks for it rather than the protected user

- Class: bad-input
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: `launchctl` reports an error, or the agent is still running. The user id and home folder are those of the process printing the command, so running it with `sudo` or from an administrator's account names the wrong job and file.
- Verdict: undecided

### An agent file left behind starts the agent again at the next login

- Class: crashes-midway
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: none until the overlay or the agent log shows it. The printed instructions cover unloading and not deleting the file.
- Verdict: undecided

### Removing the daemon leaves the agent running and reading the screen

- Class: gap-between-steps
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: the agent log keeps growing. Neither `daemon-bootout` nor any other dispatcher command touches the agent, and the agent does not notice the daemon is gone.
- Verdict: undecided

### The protected person can unload the agent and nothing notices

- Class: user-bypasses
- Fails: open
- Handling: not handled
- Evidence: untested
- Detection: none. The job lives in the person's own session and folder, and no other part watches it. The unload by a standard account has not been observed. The same access allows changing the program the job runs or the image thresholds in its environment; the agent's log belongs to the user too.
- Attacker: the protected person on a standard account, or another program
- Breaks: 3
- Verdict: undecided

## Remove the Firefox policy

- Comes after: nothing enforced
- Does: `firefox-untrust` removes the import-roots preference, and the policy engine switch if no other policy needs it, and deletes the file if nothing remains.
- Runs as: root
- Reads / writes: `/Library/Preferences/org.mozilla.firefox.plist`
- State move: Firefox reads system roots to Firefox's earlier behaviour

### Without root the policy removal fails with an error

- Class: fails
- Fails: neither
- Handling: handled
- Test: unchecked
- Evidence: code-read
- Detection: a failed preference synchronise throws, and the command exits with `firefox-untrust failed`.

### A crash during the policy rewrite may drop other administrators' policies

- Class: crashes-midway
- Fails: neither
- Handling: not handled
- Evidence: untested
- Detection: none. The store removes every key and then sets the remaining ones before synchronising. Whether the preference service can persist the state in between has not been observed.
- Verdict: undecided

### Removal does not put back a Firefox policy that existed before installing

- Class: bad-input
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: none. No earlier value is recorded. An import-roots setting an administrator had set is deleted, one they had set to false is not brought back, and an engine switch they had off stays on when other policies exist.
- Verdict: undecided

### Removing the Firefox policy while traffic is still routed breaks HTTPS in Firefox

- Class: out-of-order
- Fails: closed
- Handling: not handled
- Evidence: untested
- Detection: Firefox certificate errors. Nothing checks that routing has ended first.
- Verdict: undecided

### A removal that skips Firefox leaves the policy behind

- Class: gap-between-steps
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: `firefox-status`, run by hand. No other removal command mentions or runs it, and the dispatcher has no command for it.
- Verdict: undecided

### firefox-untrust succeeds without doing anything when the preferences cannot be read

- Class: dependency-down
- Fails: neither
- Handling: not handled
- Evidence: untested
- Detection: `firefox-status`, run by hand. A read that returns nothing is treated as an empty domain, and removal returns with no error (code-read). When the preference service would return nothing has not been observed.
- Verdict: undecided

### A standard account may be able to override the Firefox policy with its own preference

- Class: user-bypasses
- Fails: neither
- Handling: not handled
- Evidence: untested
- Detection: none. Whether a user-level preference takes precedence over the one in `/Library/Preferences`, and whether Firefox then still trusts the system roots, rests on recollection and has not been observed.
- Verdict: undecided

## Stop trusting the certificate authority

- Comes after: nothing enforced
- Does: `ca-uninstall <cert-path> <name>` removes the trust setting, then the certificate. The dispatcher's `ca-remove` deletes every certificate of that name, with its trust, from the System keychain. Neither touches the key and certificate files.
- Runs as: root
- Reads / writes: System keychain and admin trust settings
- State move: trusted to absent from the keychain

### The dispatcher's certificate removal reports success whatever stopped it

- Class: fails
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: `dispatch status`, run by hand, still prints `ca: installed`. Any `delete-certificate` failure ends the loop, its message is discarded, and the command prints a count and exits 0.
- Breaks: 5
- Verdict: undecided

### The admin trust setting may survive the dispatcher's removal

- Class: fails
- Fails: neither
- Handling: not handled
- Evidence: untested
- Detection: none. `ca-install` writes trust in the admin domain, while `ca-remove` relies on `delete-certificate -t`, which may remove only user-domain trust. `dispatch status` looks for the certificate and not for the setting.
- Breaks: 5, 6
- Verdict: undecided

### A removal interrupted after untrusting may not be finishable by ca-uninstall

- Class: crashes-midway
- Fails: neither
- Handling: not handled
- Evidence: untested
- Detection: the command fails. A certificate present without a trust setting is not `absent`, so `ca-uninstall` calls `remove-trusted-cert` again; if that errors for a missing setting, the delete is never reached.
- Verdict: undecided

### Changing admin trust settings may wait for an authorization nobody can give

- Class: slow-or-hangs
- Fails: neither
- Handling: not handled
- Evidence: untested
- Detection: none from our side. The command runner has no timeout. Whether `remove-trusted-cert` as root prompts, or fails in a session with no screen, has not been observed.
- Verdict: undecided

### ca-uninstall removes nothing without the matching certificate file

- Class: dependency-down
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: the command fails. Untrusting needs the file and comes first, so a state folder already deleted, or a certificate regenerated since it was trusted, stops the removal before the delete.
- Verdict: undecided

### ca-uninstall does not cope with several certificates of one name

- Class: bad-input
- Fails: neither
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: the `state:` line printed afterwards, or `ca-status`. It untrusts the certificate in the file and then asks to delete by name once, without checking that both are the same certificate. Older ones can stay trusted. `ca-remove` loops over all of them on the development route.
- Breaks: 5, 6
- Verdict: undecided

### Removing the certificate while traffic is still routed breaks HTTPS everywhere

- Class: out-of-order
- Fails: closed
- Handling: not handled
- Evidence: code-read
- Detection: certificate errors in every client that uses the system proxy and trust store. Neither command checks the daemon or the proxy settings, and nothing installs the certificate again. The same happens when an administrator removes it in Keychain Access. On the development route `ca-remove` needs no password.
- Breaks: 2, 3
- Verdict: undecided

### A removal that stops before the certificate step leaves a trusted authority and its key

- Class: gap-between-steps
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: `ca-status`, run by hand. Stopping the daemon and restoring the network makes the device look clean while the trust stays.
- Verdict: undecided

## Withdraw the development dispatcher

- Comes after: every other dispatcher command that is still wanted. Development route only
- Does: `revoke` deletes the sudoers rule. The dispatcher, the pinned certificate, staged copies and its log stay.
- Runs as: root
- Reads / writes: removes `/etc/sudoers.d/holy-blocker`
- State move: password-free rule present to absent

### Revoking early leaves the remaining cleanup needing a password

- Class: out-of-order
- Fails: neither
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: `sudo` asks for a password. An administrator can still run the dispatcher; an unattended session cannot, and the daemon and certificate stay.
- Verdict: undecided

### A rule that is never revoked stays after removal

- Class: gap-between-steps
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: none. Nothing else removes the password-free rule, including deleting the dispatcher by hand, which leaves the rule naming an empty path. Whether another account could fill that path depends on folder ownership (untested).
- Verdict: undecided

### A revoke that fails leaves the rule and returns the error

- Class: fails
- Fails: neither
- Handling: handled
- Test: unchecked
- Evidence: code-read
- Detection: a non-zero exit. A failing `rm`, or a failing log write before it, stops the command.

## Clear what is left behind

- Comes after: the daemon and agent are stopped
- Does: not built. No code removes the app, the proxy, the state folder with the authority's private key, the logs, the permission grants or the signing identity.
- Runs as: the person, by hand
- Reads / writes: see `states.md`
- State move: leftovers present to gone

### Deleting the state folder before restoring loses the only record of the person's settings

- Class: out-of-order
- Fails: closed
- Handling: not handled
- Evidence: code-read
- Detection: none. The snapshot lives in the same folder as the authority files, and a restore without it reports success.
- Verdict: undecided

### Deleting the app first removes the restore and untrust commands

- Class: out-of-order
- Fails: closed
- Handling: not handled
- Evidence: code-read
- Detection: none. `proxy-restore`, `firefox-untrust` and `ca-uninstall` are all verbs of the app's own binary.
- Verdict: undecided

### Deleting the proxy before the daemon is stopped can leave the network pointed at nothing

- Class: out-of-order
- Fails: closed
- Handling: not handled
- Evidence: code-read
- Detection: a launch error repeating in the daemon log. When the running proxy next exits, relaunching throws and the daemon exits without restoring. Each later start fails at the same launch, before it could restore. This needs the proxy to die or the daemon to be killed first; a clean stop restores without the binary, and `proxy-restore` by hand still works.
- Verdict: undecided

### The authority's private key and other files stay unless the person knows to delete them

- Class: gap-between-steps
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: none. Nothing lists what was installed, so a hand cleanup that is skipped or half done leaves the key, logs, proxy, staged copies and pinned certificate. `ca-uninstall` and `ca-remove` act on the keychain only, a later `ca-generate` reuses a usable key, and a killed `ca-generate` can leave a second copy in a scratch folder (untested).
- Breaks: 5, 6
- Verdict: undecided

### Permission grants and the signing identity stay after the app is gone

- Class: gap-between-steps
- Fails: neither
- Handling: not handled
- Evidence: code-read
- Detection: none. The grants can still show in Privacy & Security (untested), and the signing identity stays in the login keychain.
- Breaks: 6
- Verdict: undecided

### Deleting the app is one action that may end protection at the next restart

- Class: user-bypasses
- Fails: open
- Handling: not handled
- Evidence: untested
- Detection: none. Manual route only; the development route runs a root-owned copy elsewhere. A normal restart sends the stop signal first and the restore needs only the snapshot. The running daemon and agent are not told, and launchd cannot start them again. Whether the shutdown restore completes, leaving the network open, or is cut off, leaving it pointed at nothing, has not been observed.
- Attacker: the administrator in solo use
- Breaks: 2, 3
- Verdict: undecided
