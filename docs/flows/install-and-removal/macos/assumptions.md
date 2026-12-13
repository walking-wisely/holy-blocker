# Assumptions of install and removal on macOS

What the [invariants](../README.md#invariants) rest on that we do not control. This pass covers the
[remove phase](03-remove.md), the [state it leaves](states.md) and four [hops](hops.md): the
dispatcher, the job definition, the authority files and the daemon to the proxy. The install and
start steps are otherwise not covered.

Nothing was run for this page. `observed` below means an observation someone recorded earlier in
this repository, which was not repeated. `code-read` and `untested` are as in the other pages. All
recorded observations are from macOS 26.5; the declared floor of 14.0 has none.

## Assumptions

### The proxy reports of networksetup have the shape the parsers expect

- Status: verified
- Basis: observed, [mac-daemon plan](../../../components/mac-daemon/plan.md): the parser fixtures are verbatim output, and apply then restore returned four services byte-identically. A report the parser cannot read is saved as no proxy and restored as blank (code-read, `ProxyConfiguration.swift`).
- Environment: mac-26
- Breaks: invariant 6

### A blank server with port 0, then state off, leaves a service with no proxy

- Status: verified
- Basis: observed, comment in `ProxyConfiguration.restore` and the mac-daemon plan, "Two bugs the unit tests could not have caught". `networksetup` does not document the blank form.
- Environment: mac-26
- Breaks: invariant 6

### networksetup exits non-zero whenever it did not make a change

- Status: unverified
- Basis: untested. Restore judges each call by its exit code alone and then deletes the snapshot (code-read).
- Breaks: invariant 2

### Every service in the snapshot can still be set by the same name at restore

- Status: unverified
- Basis: untested for a renamed or deleted service, a removed VPN or adapter, and a changed network location. The first failing call ends the restore, leaving later services as they were (code-read).
- Breaks: invariant 2

### What networksetup reports is enough to put back a proxy that needs a password

- Status: unverified
- Basis: untested. The snapshot holds on, server and port; no user name or password is read or written back (code-read). Whether macOS keeps them across our writes is not known.
- Breaks: invariant 6

### Nothing else changes the proxy settings between routing and restore

- Status: unverified
- Basis: document, [Layer 1 limits](../../../components/mac-daemon/layer-1-limits.md): restore writes the old value over a later change, and VPN clients, debugging proxies and management profiles can make one. Which of them do is untested.
- Breaks: invariant 6

### Unloading the daemon signals the daemon and leaves its proxy running until restore is done

- Status: unverified
- Basis: untested. Restore-then-terminate is ordered inside the daemon only (code-read); whether `launchctl bootout` also signals the child at once has not been observed.
- Breaks: invariant 2

### launchd waits long enough for the restore before it kills the daemon

- Status: unverified
- Basis: untested. The job sets no `ExitTimeOut`, and restore runs several `networksetup` calls per service (code-read). Restore on SIGTERM was observed on a daemon run by hand; the [status page](../../../status/native-modules-mac-daemon.md) records the system-domain job as not observed being booted out.
- Breaks: invariant 2

### launchctl bootout returns only after the daemon has exited

- Status: unverified
- Basis: untested. `daemon-bootout` deletes the job file straight after and ignores the result, and a person doing it by hand may go on to delete the state folder (code-read).
- Breaks: invariant 2

### A shutting-down Mac gives the daemon time to restore the settings

- Status: unverified
- Basis: untested. This matters when a removal is half done, for example the app deleted and the Mac then restarted: nothing could restore the settings afterwards.
- Breaks: invariant 2

### Running programs stop using the proxy once the settings are restored

- Status: unverified
- Basis: untested. The daemon stops the proxy right after the restore (code-read), so a program holding the old setting would reach a dead port.
- Breaks: invariant 2

### Removing the trust setting and then the certificate leaves neither

- Status: verified
- Basis: observed, mac-daemon plan: "uninstall leaves neither trust setting nor certificate". This is the `ca-uninstall` route with one certificate of the name and the same certificate file.
- Environment: mac-26
- Breaks: invariant 5

### delete-certificate with -t also removes the machine-wide trust setting

- Status: unverified
- Basis: untested. `ca-install` writes the trust with `-d`, but `ca-remove` only calls `delete-certificate -t`, while `ca-uninstall` removes the `-d` trust separately (code-read). From memory, `security(1)` describes `-t` as deleting user trust settings; the manual was not consulted.
- Breaks: invariant 6

### security can remove machine-wide trust from the session removal is run in

- Status: unverified
- Basis: untested for `sudo -n`, remote and non-graphical sessions. `ca-remove` treats any failure as nothing left to delete and exits successfully (code-read). The [privilege boundary](../../../decisions/agent-privilege-boundary.md) notes that prompts need a graphical session.
- Breaks: invariant 5

### Removal by name still works when several certificates share the name

- Status: unverified
- Basis: untested. `ca-uninstall` removes trust for the certificate in the given file, then deletes by name; `ca-remove` repeats delete-by-name until it fails (code-read).
- Breaks: invariant 5

### Running programs stop trusting the authority as soon as it is removed

- Status: unverified
- Basis: untested for browsers and other long-running clients that cache trust decisions.
- Breaks: invariant 5

### No program keeps its own copy of the authority

- Status: unverified
- Basis: untested. Removal touches the System keychain only (code-read). The recorded Firefox finding is that it reads system roots; whether it or any other program keeps a copy has not been checked.
- Breaks: invariant 5

### The authority's private key has no copy outside the state folder

- Status: unverified
- Basis: untested for Time Machine backups, local snapshots, Migration Assistant and third-party backup tools. Nothing marks the key as excluded (code-read, `ca-generate`).
- Breaks: invariant 6

### The deleted Firefox preference file stays deleted

- Status: unverified
- Basis: untested. The keys are cleared through `CFPreferences` and the file is then removed directly (code-read); the [module note](../../../components/mac-daemon/modules/06-firefox-trust.md) says writing the file directly races `cfprefsd`.
- Breaks: invariant 6

### Unloading a job and deleting its file leaves no record of it in macOS

- Status: unverified
- Basis: untested for Login Items and the background task records of macOS 14 and later.
- Breaks: invariant 6

### A permission can be reset after the app is gone

- Status: does not hold
- Basis: observed, mac-daemon plan and [backlog](../../../components/mac-daemon/backlog.md): `tccutil reset` failed with `OSStatus -10814` when macOS had no bundle to resolve for the identifier. The case seen was an app not yet in `/Applications`, not one deleted afterwards. No step sets an order (code-read), and whether System Settings can remove the entry then is untested.
- Environment: mac-26
- Breaks: invariant 6
- Verdict: undecided

### A permission shown as on in System Settings belongs to the copy now installed

- Status: does not hold
- Basis: observed, mac-daemon plan: Accessibility read as on while the daemon was not trusted, after a hand-added entry and replaced bundles; switching it off and on did not repair it. Removal leaves such entries for a later install.
- Environment: mac-26
- Breaks: invariant 1
- Verdict: undecided

### A standard account cannot unload the daemon or change what removal changes

- Status: unverified
- Basis: untested for the system job, files under `/Library`, the System keychain and the machine-wide Firefox preference. [Content interception](../../../decisions/content-interception.md) states it as an argument; the [coverage ledger](../../../engineering/coverage.md) has no observation.
- Breaks: invariant 3

### A standard account cannot change the system proxy settings

- Status: unverified
- Basis: untested. The recorded observation is for an administrator only.
- Breaks: invariant 3

### A standard account cannot remove the daemon's permissions or disable it in Login Items

- Status: unverified
- Basis: untested, recorded as open in the mac-daemon backlog and in the step `mac-daemon.standard-user-tamper`.
- Breaks: invariant 3

### macOS asks an administrator for more than one action before the proxy is turned off

- Status: does not hold
- Basis: observed, Layer 1 limits: `networksetup -setwebproxy` changes the setting from an administrator's unprivileged shell. The daemon applies the settings once per run and does not watch them (code-read).
- Environment: mac-26
- Breaks: invariant 3
- Verdict: undecided

### The folders that hold what runs as root cannot be written without a password

- Status: unverified
- Basis: untested for `/Applications`, `/usr/local/bin` and `/usr/local/libexec`, their parents, and files copied there by hand, including on Intel Macs where a package manager may own parts of `/usr/local`. The job names the first two (code-read), also after the files there are deleted while the job file remains. The dispatcher itself calls them unprotected paths and moves the job off them.
- Breaks: invariant 4

### The sudo rule runs only the dispatcher and passes none of the caller's environment into it

- Status: unverified
- Basis: untested. The rule names one path with `env_reset` and `NOSETENV` (code-read); the privilege boundary records resistance to argument smuggling as not verified.
- Breaks: invariant 4

### Nothing else listens on 127.0.0.1 port 8080

- Status: unverified
- Basis: untested, and it depends on what else the person runs. The daemon accepts any listener that answers as its proxy (code-read, `TCPListenerProbe`).
- Breaks: invariant 1

### The system openssl writes an authority the proxy can load

- Status: unverified
- Basis: untested; no recorded observation of the proxy loading a `ca-generate` result was found. The dispatcher forces a named curve (code-read), and `/usr/bin/openssl` can differ between macOS versions.
- Breaks: invariant 1

### The macOS tools that removal runs send nothing off the device

- Status: unverified
- Basis: untested for `launchctl`, `networksetup`, `security` and `tccutil`. No recorded traffic capture was found.
- Breaks: invariant 7

## Chains

Each chain asks what has to be true for the invariant to hold through removal and in the state
removal leaves. A link that ends on our own code is a contract, marked `ours` with its evidence,
and is not listed above.

- Invariant 1, working or visibly not working after installing. Removal itself cannot affect it,
  because it is about the state after an install. What removal leaves can affect the next install,
  and two of the hops can affect it.
  - A leftover permission entry does not mislead the next install: "A permission shown as on in
    System Settings belongs to the copy now installed".
  - A leftover or new authority is the one the proxy holds. `ours`, code-read: `ca-generate` keeps
    usable files, and nothing compares the trusted certificate with the key.
  - The proxy that answers is ours and starts: "Nothing else listens on 127.0.0.1 port 8080" and
    "The system openssl writes an authority the proxy can load".
- Invariant 2, a working network throughout.
  - No setting points at a port with nothing behind it.
    - The settings are restored before the proxy stops. `ours`, code-read, inside the daemon; the
      removal steps themselves have no enforced order.
    - macOS lets that restore run: "Unloading the daemon signals the daemon and leaves its proxy
      running until restore is done", "launchd waits long enough for the restore before it kills
      the daemon", "launchctl bootout returns only after the daemon has exited" and "A
      shutting-down Mac gives the daemon time to restore the settings".
    - The restore does what it says: "networksetup exits non-zero whenever it did not make a
      change" and "Every service in the snapshot can still be set by the same name at restore".
    - The snapshot holds the person's settings and not ours. `ours`, code-read: every new daemon
      process snapshots whatever is set when it first applies, so after a killed run it records our
      own proxy.
    - Programs follow: "Running programs stop using the proxy once the settings are restored".
  - HTTPS does not fail because the authority went before the routing did. `ours`, code-read:
    nothing orders the two steps.
- Invariant 3, a standard account cannot remove it, and an administrator not by one obvious action.
  - A standard account is refused by macOS: "A standard account cannot unload the daemon or change
    what removal changes", "A standard account cannot change the system proxy settings" and "A
    standard account cannot remove the daemon's permissions or disable it in Login Items".
  - The agent's job is in the user's own folder, so nothing of macOS is relied on to protect it.
    `ours`, code-read.
  - Turning off the proxy is more than one action: "macOS asks an administrator for more than one
    action before the proxy is turned off".
  - Quitting a process, deleting the app, and removing the certificate or a permission do not end
    protection by themselves. `ours`: resisting removal is another flow, and no code in this phase
    does it. This chain did not follow those four further.
  - The dispatcher gives the user no wider root: "The sudo rule runs only the dispatcher and passes
    none of the caller's environment into it". On the development route the user can run
    `daemon-bootout` and `ca-remove` without a password. `ours`, code-read.
- Invariant 4, only what the project built and signed runs with privilege. Removal affects it,
  because removal commands run as root and a leftover job still names a path to run.
  - What is at those paths cannot be swapped: "The folders that hold what runs as root cannot be
    written without a password".
  - New files are checked on the way in. `ours`, code-read: only the dispatcher checks, and its
    signature pin covers the main executable's leaf and not nested code; the manual route checks
    nothing.
  - Only the dispatcher is reachable through sudo: "The sudo rule runs only the dispatcher and
    passes none of the caller's environment into it".
- Invariant 5, the key is made here, readable by administrators only, and not trusted after removal.
  Removal cannot change where the key was made, since it creates none.
  - The key stays readable by administrators only. `ours`, code-read: `ca-generate` writes it as
    root with mode 600, and removal leaves it. Copies: "The authority's private key has no copy
    outside the state folder" (listed under invariant 6).
  - A removal step runs at all. `ours`, code-read: the dispatcher's list has `ca-remove`, but
    nothing makes anyone run either route.
  - The step takes: "Removing the trust setting and then the certificate leaves neither", "security
    can remove machine-wide trust from the session removal is run in" and "Removal by name still
    works when several certificates share the name".
  - Clients follow: "Running programs stop trusting the authority as soon as it is removed" and "No
    program keeps its own copy of the authority".
- Invariant 6, the device behaves as before installing.
  - Network settings: "The proxy reports of networksetup have the shape the parsers expect", "A
    blank server with port 0, then state off, leaves a service with no proxy", "What networksetup
    reports is enough to put back a proxy that needs a password" and "Nothing else changes the
    proxy settings between routing and restore". A server saved while switched off is blanked by
    restore. `ours`, code-read.
  - Certificate: the links of invariant 5, and "delete-certificate with -t also removes the
    machine-wide trust setting".
  - Jobs: "Unloading a job and deleting its file leaves no record of it in macOS".
  - Firefox rule: "The deleted Firefox preference file stays deleted".
  - Grants: "A permission can be reset after the app is gone". No code resets one. `ours`,
    code-read.
  - Private key and other files: no code removes them (`ours`, code-read), and "The authority's
    private key has no copy outside the state folder".
- Invariant 7, removal sends nothing off the device.
  - Our removal commands open no connection. `ours`, code-read: the dispatcher verbs and the
    `proxy-restore`, `ca-uninstall` and `firefox-untrust` commands only run local tools or local
    preference calls.
  - Neither do those tools: "The macOS tools that removal runs send nothing off the device".
