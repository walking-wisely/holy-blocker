---
covers:
  - tools/dev-dispatch
  - native-modules/mac-daemon/Sources/MacDaemon/CATrust.swift
  - native-modules/mac-daemon/Sources/MacDaemon/FirefoxTrust.swift
  - native-modules/mac-daemon/Sources/holy-blocker-macd/main.swift
  - packages/mitm-proxy/src/tls.rs
---

# Install

Two routes exist. The manual route is the daemon's own commands and copying files by hand. The
development route is the dispatcher in `tools/dev-dispatch`, for the development machine only.

## Set up the development dispatcher

- Comes after: the signing identity. Development route only
- Does: `install.sh` shows the certificate and file hashes, asks for confirmation, copies `dispatch` to `/usr/local/libexec/holy-blocker`, pins the `Holy Blocker Dev` certificate and adds a sudoers rule letting this user run `dispatch` as root with no password.
- Runs as: root, through `sudo` typed by the person
- Reads / writes: reads the login keychain; writes `/usr/local/libexec/holy-blocker` and `/etc/sudoers.d/holy-blocker`
- State move: no dispatcher to dispatcher installed with a password-free rule

## Put the app and proxy in place

- Comes after: both builds
- Does: manual route: the person copies the app to `/Applications` and the proxy to `/usr/local/bin/mitm-proxy`, the paths the daemon's launch job names; no code does it. Development route: `stage-app` and `stage-proxy` copy them into a root-owned folder and accept them only if signed by the pinned certificate.
- Runs as: manual: whoever may write those folders. Development: root
- Reads / writes: reads the build output; writes `/Applications` and `/usr/local/bin`, or `/usr/local/libexec/holy-blocker`
- State move: not installed to installed

## Create the certificate authority

- Comes after: nothing enforced
- Does: development route: `ca-generate` creates a key and a 30-day certificate named `Holy Blocker Local CA` under the state folder, keeping an existing pair that is still usable. Manual route: no code creates it. The proxy only loads `data/ca/ca.crt` and `ca.key` and does not start without them.
- Runs as: root (development route)
- Reads / writes: writes `/Library/Application Support/HolyBlocker/data/ca`
- State move: no authority to key and certificate on disk, not yet trusted

## Trust the certificate authority

- Comes after: the certificate authority exists
- Does: adds the certificate to the System keychain as a trusted root, with `ca-install <cert-path> <name>` or the dispatcher's `ca-install`. The daemon's command does nothing if a certificate of that name already reads as trusted.
- Runs as: root
- Reads / writes: reads the certificate file; writes the System keychain and the admin trust settings
- State move: untrusted to trusted for every user of the machine

## Trust the authority in Firefox

- Comes after: nothing enforced
- Does: `firefox-trust` sets the Firefox managed preference that makes Firefox read the system's trusted roots. Manual route only; the dispatcher has no such command.
- Runs as: root
- Reads / writes: `/Library/Preferences/org.mozilla.firefox.plist`
- State move: Firefox ignores system roots to Firefox reads them
