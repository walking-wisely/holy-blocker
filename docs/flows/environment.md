# Supported devices and observed environments

Assumptions in a flow name the environment they were checked on by the ids below. A verified
assumption is due again when its environment's OS version moves.

## Declared floors

| Platform     | Floor the build declares | Where it is declared                                              |
| ------------ | ------------------------ | ----------------------------------------------------------------- |
| macOS        | 14.0                     | `native-modules/mac-daemon` `Package.swift` and `AppBundle.swift` |
| Android      | API 26, targeting API 36 | `apps/mobile/app/build.gradle.kts`                                |
| Windows, iOS | not built                |                                                                   |

A declared floor is what the build accepts, not what anyone has run.

## Observed environments

| Id               | What it is                                                 |
| ---------------- | ---------------------------------------------------------- |
| `mac-26`         | macOS 26.5 on a development machine, administrator account |
| `android-36-emu` | Android API 36 emulator                                    |

Add a row when something is first checked on a new one.

## Open for the owner

- Which macOS versions and processor architectures are supported.
- Which Android versions and vendor builds are supported, and which real devices exist to test on.
- Whether a managed device, a third-party VPN or antivirus software is supported.
