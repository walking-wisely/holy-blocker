# Protection is installed and removed

How protection gets onto a device and how it comes off. The owner approved the invariants
and attackers on 2026-12-11.

## Invariants

1. After installing, either protection works or the person can see which part does not.
2. At no point while installing or removing, interrupted or not, is the device left without a
   working network.
3. A standard account cannot remove, replace or switch off what was installed. An administrator
   can, but not by one obvious action: quitting a process, turning off the system proxy, deleting
   the app, or removing the certificate or a permission.
4. What runs with privilege is what the project built and signed, and no unprivileged program can
   substitute it.
5. The certificate authority the device is made to trust has a private key created on this device
   and readable only by an administrator, and it is not trusted once protection is removed.
6. After removing, the device behaves as before installing: the person's own network settings, and
   no certificate, job, rule, grant or private key of ours.
7. Installing and removing send nothing off the device.
8. Changing the clock or time zone never ends or shortens a delay or a schedule, and this needs
   no network.

## Attackers

In scope:

- The protected person on a standard account.
- The protected person as an administrator in solo use, doing the obvious things in invariant 3.
- Another program on the device, running without administrator rights.
- Whoever can tamper with a shipped artifact: the app, the proxy, the domain list, the model or a
  dependency.

Out of scope:

- An administrator who sets out to defeat protection. The project is open source, so they can.
- A hostile website or server, and someone on the network: this flow takes no input from either.
  They belong to the filtering flows.

Against an administrator we claim only resistance to impulse, never prevention.

## Steps by OS

| Step                                       | macOS                                                       |
| ------------------------------------------ | ----------------------------------------------------------- |
| Put it on the device                       | copied by hand, or by the development dispatcher            |
| Make the device trust the filter           | local certificate authority; creating it is development only |
| Start protection                           | launch daemon and launch agent, loaded by hand              |
| Obtain the OS permissions                  | Accessibility prompt; Screen Recording by hand              |
| Stop protection and restore the device     | separate commands, run by hand                              |
| Remove files, keys and grants              | not built                                                   |

The steps in detail: [macOS](macos/README.md). Android is not documented.
