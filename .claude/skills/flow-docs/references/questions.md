# Question lists

A floor, not a limit. A finding no question asks for is still a finding.

## Failure classes

| Class               | Ask                                                                           |
| ------------------- | ----------------------------------------------------------------------------- |
| fails               | The step returns an error. Who handles it, and what is left behind?           |
| slow-or-hangs       | It never returns. What waits on it?                                           |
| runs-twice          | It runs again with its own earlier effect in place                            |
| out-of-order        | It runs before what it comes after has finished                               |
| crashes-midway      | Power cut, forced kill or crash halfway. What does the next start find?       |
| dependency-down     | Something it calls is absent                                                  |
| bad-input           | It is given what real senders send and our tests do not                       |
| gap-between-steps   | The previous step finished and this one never starts                          |
| fails-open-silently | Protection stops and nothing says so                                          |
| os-revokes-or-kills | A permission is withdrawn, the process is suspended or killed, the OS updates |
| user-bypasses       | The protected person does this on purpose                                     |

## By kind of step

| The step               | Ask                                                                                  |
| ---------------------- | ------------------------------------------------------------------------------------ |
| Changes machine state  | Run twice? Stopped halfway? Changed by someone else since? Undone completely?        |
| Trusts another process | How is it known to be ours? What if it is hung, old or replaced?                     |
| Parses outside input   | What formats, encodings, sizes and protocol features exist beyond the tested ones?   |
| Decides allow or block | What happens on error, on a missing input, on something unrecognised? Who finds out? |
| Watches for something  | What can change without being watched? How stale can the answer be?                  |
| Runs with privilege    | Does it need it? What untrusted input reaches it?                                    |

## STRIDE

| Letter                 | Ask at each step and hop                                          |
| ---------------------- | ----------------------------------------------------------------- |
| spoofing               | Can something pretend to be the other end?                        |
| tampering              | Can the data, file or setting be changed on the way?              |
| repudiation            | Can protection be weakened with no record?                        |
| information-disclosure | Who else can read what passes or is stored here?                  |
| denial-of-service      | Can this be exhausted or wedged, and which way does it then fail? |
| elevation-of-privilege | Can a less privileged party make a more privileged one act?       |

## Attackers

- The protected person on a standard account.
- The protected person as an administrator in solo use. Against them we claim only resistance to
  impulse, never prevention: record what an obvious single action defeats. What needs admin rights
  and deliberate work, such as reading the source or writing commands, is not a finding.
- A hostile website or server.
- Another program on the device.
- Someone on the network.
- Whoever can tamper with a shipped artifact: blocklist, model, update, dependency.

## Platform checklists

Read only the one for the code at the step. Cite the section you used.

| Code                           | Reference                                                                                                                                                                                                                            |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `apps/mobile`                  | [OWASP MASVS](https://mas.owasp.org/MASVS/) and MASTG                                                                                                                                                                                |
| `native-modules/mac-daemon`    | [Apple Platform Security](https://support.apple.com/guide/security/welcome/web), code signing and hardened runtime documentation; `adversarial-review` `references/macos.md`                                                         |
| `packages/mitm-proxy`          | [RFC 9325](https://www.rfc-editor.org/rfc/rfc9325), [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110), [RFC 9112](https://www.rfc-editor.org/rfc/rfc9112); Durumeric et al., "The Security Impact of HTTPS Interception", NDSS 2017 |
| `packages/net-shield`, parsers | the protocol RFCs cited in the code                                                                                                                                                                                                  |
| `apps/desktop`                 | [Tauri security](https://v2.tauri.app/security/)                                                                                                                                                                                     |
| Dependencies and releases      | cargo-deny, [SLSA](https://slsa.dev/)                                                                                                                                                                                                |

## Finding assumptions

Search from both ends.

1. **From the code outward:** commands run and output parsed, OS calls and grants, files, paths,
   ports, environment variables, received bytes, chosen constants and timeouts. Record one only
   when the behaviour is undocumented, depends on a version, or would fail silently.
2. **From each invariant backward:** "what has to be true for this to hold?", repeated until the
   answer is testable or out of our hands. This finds what no line of code mentions. A link that
   lands on our own code is a contract, not an assumption.
3. **From the environment:** OS version, architecture, vendor changes to the OS, account type, how
   it was installed, what else is installed (VPN, antivirus, management profile), more than one
   user or network interface, sleep and wake, offline and captive networks.

Keep an assumption only if its being false breaks an invariant. Check the silent ones first, with
the `assumption-audit` recipes.
