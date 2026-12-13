# Security

## Attackers and scope

Attackers and invariants are on the [product page](../README.md#attackers). Invariant numbers below
refer to that page.

This pass covers the [remove phase](03-remove.md) and four hops: user account to root through the
dispatcher, job definition to the running daemon, authority files to the proxy and the trust store,
and daemon to proxy. The install and start steps and the other hops are not analysed.

Everything is from reading the code. Nothing was run, so every statement about how macOS, launchd,
`security`, the filesystem or a browser behaves is untested, including where a finding is labelled
`code-read` for the code that relies on it. The web references for the platform checklists were not
consulted; the checks used are `adversarial-review` `references/macos.md` and the "Privilege
boundaries" and "TLS interception and the local CA" rules of `holy-blocker-security`.

Threats that are the same defect as a [failure finding](03-remove.md) or a [data finding](data.md)
of the same step are recorded there only, and the grid cell names that finding.

## Findings

### Another program can take the proxy port if removal leaves the services pointing at it

- Step: Stop the daemon
- Stride: spoofing
- Attacker: another program on the device
- Breaks: 6
- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided

If the daemon ends without restoring, every service still points at `127.0.0.1:8080`. The port is
unprivileged, so any local program can listen on it and receive the web requests. Nothing in the
remove phase checks that the settings were put back after the unload.

### Other accounts can read the earlier proxy settings in the snapshot

- Step: Put the network settings back
- Stride: information-disclosure
- Attacker: the protected person on a standard account, or another program
- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided

The snapshot holds each service's proxy host, port and bypass list and is written with no file mode
set. The resulting mode is untested. A failed `networksetup` call also carries its arguments,
including the bypass list, into the error the daemon prints.

### Restoring after a change of network location leaves the earlier location routed

- Step: Put the network settings back
- Stride: denial-of-service
- Attacker: anyone who can switch the network location
- Breaks: 2, 6
- Handling: not handled
- Evidence: untested
- Detection: none
- Verdict: undecided

Install in one location, switch to another, remove. The snapshot has no notion of location, so it is
written into the current one and deleted, and the first location still points at the proxy. That
`networksetup` acts only on the current location has not been observed.

### Restoring by hand runs a possibly replaced binary as root

- Step: Put the network settings back
- Stride: elevation-of-privilege
- Attacker: another program on the device
- Breaks: 4
- Handling: not handled
- Evidence: code-read
- Detection: none
- Same defect as: Nothing checks that the program a hand-installed root job runs is ours
- Verdict: undecided

On the manual route the person runs `proxy-restore` with `sudo` from the copy in `/Applications`.
Nothing checks that copy's signature or ownership. If the copy is writable by the account that put
it there (untested), a program can replace the executable and wait for the removal.

### Resetting a permission turns off screen protection and only writes a log line

- Step: Stop the agent
- Stride: tampering
- Attacker: another program running as the user, or the administrator in solo use
- Breaks: 3
- Handling: not handled
- Evidence: untested
- Detection: a `tamper:` line in the agent log
- Verdict: undecided

The agent polls its grants and prints the change. Whether `tccutil reset` of our grants needs no
administrator rights has not been observed. No step of this phase is about withdrawing a
permission; it is filed here because it switches the agent's work off.

### Removing the Firefox policy by hand runs a possibly replaced binary as root

- Step: Remove the Firefox policy
- Stride: elevation-of-privilege
- Attacker: another program on the device
- Breaks: 4
- Handling: not handled
- Evidence: code-read
- Detection: none
- Same defect as: Nothing checks that the program a hand-installed root job runs is ours
- Verdict: undecided

`firefox-untrust` needs root and runs from the hand-copied app, with the same exposure as
`proxy-restore`.

### Removing the trust by hand runs a possibly replaced binary as root

- Step: Stop trusting the certificate authority
- Stride: elevation-of-privilege
- Attacker: another program on the device
- Breaks: 4
- Handling: not handled
- Evidence: code-read
- Detection: none
- Same defect as: Nothing checks that the program a hand-installed root job runs is ours
- Verdict: undecided

`ca-uninstall` needs root and runs from the hand-copied app, with the same exposure as
`proxy-restore`.

### Deleting the certificate by hand first leaves its trust setting, which ca-uninstall then skips

- Step: Stop trusting the certificate authority
- Stride: tampering
- Attacker: the administrator in solo use
- Breaks: 5, 6
- Handling: not handled
- Evidence: untested
- Detection: none
- Verdict: undecided

With the certificate gone, the state reads as absent and `ca-uninstall` returns without
`remove-trusted-cert` (code-read). Whether a trust entry survives deletion in Keychain Access has
not been observed.

### A dispatcher left in place after removal still gives a signing program root with no password

- Step: Withdraw the development dispatcher
- Stride: elevation-of-privilege
- Attacker: another program on the device, running as the developer
- Breaks: 4, 6
- Handling: not handled
- Evidence: code-read
- Detection: the dispatcher log, which nothing reads
- Verdict: undecided

`daemon-bootout` and `ca-remove` leave the sudoers rule, the dispatcher and the pin. Until someone
runs `revoke`, a program that can sign with the development certificate can stage its own app and
proxy and have `daemon-bootstrap` run them as root. Whether the key signs without a prompt is
untested.

### A later program can take up the permission grants left behind

- Step: Clear what is left behind
- Stride: elevation-of-privilege
- Attacker: another program on the device, with use of the leftover signing identity
- Breaks: 6
- Handling: not handled
- Evidence: untested
- Detection: none
- Verdict: undecided

No code removes the Accessibility and Screen Recording grants or the signing identity. macOS ties a
grant to a code identity, so a bundle with the same identifier signed with that identity may receive
screen access without a prompt. Whether the key can be used without a prompt is also untested.

### A job left behind runs whatever is later put at its program path as root

- Step: Clear what is left behind
- Stride: elevation-of-privilege
- Attacker: another program on the device
- Breaks: 4, 6
- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided

Deleting the app is the obvious action and does not remove the daemon's job file. The job names
paths in `/Applications` and `/usr/local/bin`, runs as root and is kept alive. If either folder is
writable without a password (untested), a program can create a file at the missing path. Manual
route only; on the development route the job's paths are root-owned.

### Creating the development signing identity changes access to other signing keys for good

- Step: Clear what is left behind
- Stride: tampering
- Attacker: none needed
- Breaks: 6
- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided

`create-dev-signing-identity.sh` applies a partition-list change to every signing key in the login
keychain, not only ours, and nothing records or reverses it.

### Whatever can sign with the development certificate becomes root

- Step: User account to root through the dispatcher
- Stride: elevation-of-privilege
- Attacker: another program on the device, running as the developer
- Breaks: 4
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: the dispatcher log records the staging, not what was staged
- Verdict: undecided

`stage-app` and `stage-proxy` accept anything carrying the pinned leaf certificate, and
`daemon-bootstrap` runs the staged app as root. An older build passes too. The key is in the login
keychain. The privilege boundary decision records this limit for the development machine.

### A staged file swapped for a link after the check may change another file's mode

- Step: User account to root through the dispatcher
- Stride: tampering
- Attacker: another program on the device, running as the developer
- Breaks: 4
- Handling: partially handled
- Test: unchecked
- Evidence: untested
- Detection: the dispatcher log shows a rejected `stage-proxy`
- Verdict: undecided

`stage-proxy` checks the source for a link, then copies it by path from a folder the caller owns. If
`ditto` reproduces a link swapped in between, the following `chmod 755` in `verb_stage_proxy` acts
on the link's target before the signature check rejects it. How `ditto` treats this is not known
here.

### Repeated rejected calls push earlier records out of the dispatcher log

- Step: User account to root through the dispatcher
- Stride: repudiation
- Attacker: another program on the device, running as the developer
- Handling: not handled
- Evidence: code-read
- Detection: the surviving log holds only the repeated lines
- Verdict: undecided

Every call, including one with an unknown verb, writes a line. Rotation keeps one older file of
256 KiB, so two rotations erase the record of an earlier `daemon-bootout` or `ca-remove`.

### A program running as the developer can switch protection off through the dispatcher

- Step: User account to root through the dispatcher
- Stride: denial-of-service
- Attacker: another program on the device, running as the developer
- Breaks: 3
- Handling: not handled
- Evidence: code-read
- Detection: the dispatcher log, which nothing reads
- Same defect as: On a development machine any program of the developer's account can unload the daemon without a password
- Verdict: undecided

`daemon-bootout` and `ca-remove` need no password. The first stops protection and the second breaks
HTTPS while traffic is routed.

### Nothing checks that the program a hand-installed root job runs is ours

- Step: Job definition to the running daemon
- Stride: elevation-of-privilege
- Attacker: another program on the device, or whoever tampers with the shipped app or proxy
- Breaks: 4
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: none
- Verdict: undecided

The job runs the app in `/Applications`, which launches `/usr/local/bin/mitm-proxy`, both as root.
The daemon checks only that the proxy is executable. The development route verifies signatures and
uses root-owned copies, at bootstrap time. Ownership of hand-copied files and of those folders is
untested. The job file itself is also generated as text that the person saves and copies, with no
check between.

### A job whose proxy cannot launch restarts forever without restoring earlier routing

- Step: Job definition to the running daemon
- Stride: denial-of-service
- Attacker: whoever can remove or break the proxy file
- Breaks: 2
- Handling: not handled
- Evidence: code-read
- Detection: a launch error repeated in the daemon log
- Same defect as: Deleting the proxy before the daemon is stopped can leave the network pointed at nothing
- Verdict: undecided

A launch error leaves `run` before any restore, and a run that has not routed anything does not
restore by design. If an earlier run was killed while routed, each restart exits and the services
stay pointed at the dead port.

### The daemon's own log lines carry no time

- Step: Job definition to the running daemon
- Stride: repudiation
- Attacker: the administrator in solo use
- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided

Start, "blocklist off" and "restored network settings" are plain prints, so the log cannot show when
protection started or stopped.

### The manual trust command trusts whatever certificate is at the given path

- Step: Authority files to the proxy and the trust store
- Stride: tampering
- Attacker: another program on the device
- Breaks: 5
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: none
- Verdict: undecided

`ca-install <cert-path> <name>` passes the file to `add-trusted-cert` without checking its subject,
owner or that it matches the proxy's key. No code creates the authority on the manual route, so the
file may sit where a program can replace it before the person runs the command with `sudo`. The
result is a root trusted by every user. The dispatcher checks a copy of a root-owned file.

### Trust is recognised by name, so another certificate of that name passes for ours

- Step: Authority files to the proxy and the trust store
- Stride: spoofing
- Attacker: none needed
- Breaks: 1
- Handling: not handled
- Evidence: code-read
- Detection: certificate errors in the browser
- Verdict: undecided

`state` looks the certificate up by common name, and `ca-install` does nothing if that reads as
trusted. A newly generated authority is then left untrusted while the old one stays, and `ca-status`
reports trusted.

### Nothing on the manual route keeps the authority's private key unreadable

- Step: Authority files to the proxy and the trust store
- Stride: information-disclosure
- Attacker: another program, or the protected person on a standard account
- Breaks: 5
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: none
- Verdict: undecided

`TlsState::load` reads `ca.key` whatever its owner and mode. Only the dispatcher sets them. Anyone
who can read the key can sign certificates this machine trusts.

### The development authority expires after thirty days and nothing says so

- Step: Authority files to the proxy and the trust store
- Stride: denial-of-service
- Attacker: none needed
- Breaks: 1, 2
- Handling: partially handled
- Test: unchecked
- Evidence: untested
- Detection: certificate errors in the browser
- Verdict: undecided

The proxy does not check expiry and the daemon does not check trust, so routing continues. That
clients then reject every site is expected and not observed. `ca-generate` replaces the pair only
when someone runs it.

### Another program on the proxy port receives all routed traffic and the daemon accepts it

- Step: Daemon to proxy
- Stride: spoofing
- Attacker: another program on the device
- Breaks: 1, 3
- Handling: not handled
- Evidence: code-read
- Detection: bind errors from the proxy in the daemon log, beside "routing traffic"
- Verdict: undecided

If a program already listens on `127.0.0.1:8080`, the first health probe connects to it and the
daemon routes every service there. The real proxy fails to bind and exits, the daemon restarts it,
the probe succeeds again, and each success resets the attempt count, so it never gives up. The
listener can pass traffic through unfiltered. It cannot decrypt HTTPS without the authority key.
Fails open.

A program need not be there first: it can hold connections until the proxy's `accept` fails and the
proxy exits, then bind the port during the restart delay (the exhaustion is untested).

### The domain list is verified with keys taken from the same folder

- Step: Daemon to proxy
- Stride: tampering
- Attacker: whoever can write the installed app
- Breaks: 3
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: none
- Verdict: undecided

`ProxyBlocklist.resolve` reads whichever 32-byte keys are in the bundle's `keys` folder and passes
them to the proxy as trusted. Replacing list and keys together passes verification. Nothing checks
the app's signature when the daemon runs.

### The proxy writes the host of each plain HTTP request into the daemon log

- Step: Daemon to proxy
- Stride: information-disclosure
- Attacker: another program, or another account on the device
- Handling: not handled
- Evidence: code-read
- Detection: none
- Same defect as: The daemon log keeps hosts the person visited after protection is removed
- Verdict: undecided

The default log filter is `mitm_proxy=debug`, `forward_http` logs method, host and port at that
level, and the daemon starts the proxy with its own output. Failed HTTPS connections name the host
too. That the log file is readable by other accounts is untested.

### Any local program can exhaust the proxy, which exits on one failed accept

- Step: Daemon to proxy
- Stride: denial-of-service
- Attacker: another program on the device
- Breaks: 2
- Handling: partially handled
- Test: unchecked
- Evidence: code-read
- Detection: restart lines in the daemon log
- Verdict: undecided

The proxy takes connections from any local process with no limit, keeps a certificate
configuration for every name asked for, and returns from `main` on any `accept` error. The daemon
restarts it, which cuts open connections. The load needed is untested.

### The proxy runs as root while handling input from every program and site

- Step: Daemon to proxy
- Stride: elevation-of-privilege
- Attacker: another program on the device
- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided

The daemon starts the proxy as its own child with no change of user. The proxy listens above port
1024 and needs root only to read the authority key, yet it parses HTTP, TLS and images. A flaw in
that parsing is a flaw as root.
