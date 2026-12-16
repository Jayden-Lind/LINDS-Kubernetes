# Security monitoring

Three Grafana dashboards (folder Security) and the alerts on logins and on log
sources that stop. All data comes from Loki and Prometheus. Nothing here
changes a host.

## The dashboards

**Security overview** (uid `security-overview`) answers two questions: is
something attacking or failing now, and are the defences on? Each block links
to the dashboard that has the detail.

| Block | What it shows |
|---|---|
| Tiles | The IPS at JD (blocking or not), Suricata events of each router, the DNS blocklists that each router loaded and the age of the oldest one, the log sources that went quiet, the VPN users, the 401 and 403 answers of the ingress controllers |
| Security alerts firing now | The alerts with `category="security"` that fire now, from Loki's ruler and Prometheus |
| Logins in the time range | Successful and failed logins for each system |
| Threats | Suricata blocks and alerts by severity, the most frequent rules, DNS questions that the blocklists refused and the devices that asked them, Cilium drops by reason |
| Access | Successful and failed logins over time for each system, changes to Windows accounts and groups (last 7 days), Windows audit failures |
| Log sources and defence alerts | The last line from each syslog and Windows source, and the Prometheus alerts on the defences in the time range |

**Access and logins** (uid `security-access`) shows who logged in to what,
from where, and what failed. It has one section for each system: the
successful logins and the failures over time, a table of the events with
parsed columns, and the most frequent sources and users. The variables Host,
User and Source address filter the panels. User and Source address are
regular expressions; `.*` is all.

| Section | What it shows |
|---|---|
| SSH | Logins and failed connections on every host that sends syslog. "New source addresses" and "New user and host pairs" show what logged in during the time range and not in the 14 days before. |
| sudo and su | sudo commands by kind: Ansible (its become marker `BECOME-SUCCESS-`), Terminal (sudo saw a TTY) and No terminal (a command over SSH, or a script). The table shows each command outside Ansible. |
| Proxmox | Logins to the web interface and the API, failures with their address, and the tasks that a user started (host shells, VM consoles, changes). |
| VPN | Road-warrior logins with their address and identity, failures, the steps of each login, and the addresses that started IKE and never got a session (scanners). |
| Windows domain | Failed logons (4625, 4771, 4776), changes to accounts and to groups. A privileged group is marked. |
| Keycloak | Logins by client, failures by reason, the other events, and the changes made through the admin API. |
| Argo CD, Grafana and Vault | Argo CD logins through Keycloak and with a local account, Grafana's refused logins, and what Vault does not log. |

**Commands** (uid `security-commands`) shows each program that a login
session started on a Linux host: who started it, as which user, and the full
command line. The data is the audit records with the key `exec`
(LINDS-Ansible role `linux_audit`). Only a host with
`linux_audit_log_commands` on sends them. The variables Host, Login user,
Session, Program and Text in the command filter the panels; all but Host are
regular expressions.

| Block | What it shows |
|---|---|
| Commands in the time range | The number of commands, of login sessions and of commands as root; commands over time for each host and each login user; the programs that ran most |
| Sessions and new programs | One row for each login session (host, login user, first and last command, number of commands). The session number is a link: it shows the commands of that session only. "Programs not seen before" shows the programs that ran on a host in the time range and not in the 14 days before |
| Each command | The newest 5,000 commands: time, host, login user, the user after sudo, session, terminal, PID, parent PID, program and command line |
| Search in all commands of the time range | The command lines that have the text of the variable "Text in the command". The time of a row is a link: it shows who started the command |

How to read it:

- "Login user" is the user that logged in. It stays the same after `sudo` or
  `su`. "Ran as" is the user that the program ran as.
- An Ansible run is one session with some thousands of commands. A command
  that a person typed is in a small session.
- A command is two lines in Loki: one tells who, one has the arguments.
  "Each command" reads the newest 5,000 of each kind and puts the two lines
  of a command together. Thus a filter cannot find a command that is older
  than the newest 5,000 of the selected hosts. For an older command, make the
  time range shorter, open its session from "Login sessions", or use the
  search block.
- auditd writes an argument that has a space or a quote as hexadecimal. The
  query decodes it.

No query names a person, an account or an address: the panels find them in
the logs when they run.

## Alerts

`rules.yaml` holds the alerts. Loki's ruler runs them (see
`monitoring/core/windows-security-alerts.yaml` for how the ruler is set up).
They have the label `category="security"`, so Alertmanager sends each one to
the receiver `discord-security`, one time, with no "resolved" message.

| Alert | Severity | When | Base rate |
|---|---|---|---|
| `SSHPasswordLogin` | warning | An SSH login used a password or keyboard-interactive, not a key | 0 |
| `SSHLoginFromPublicAddress` | critical | An SSH login came from an address that is not private (not in 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, or an IPv6 link-local or ULA address) | 0 |
| `LoginFailureBurst` | warning | From one address in 10 minutes: 10 SSH failure lines (about five guesses), 5 failed Proxmox logins, 5 failed Keycloak logins, or 5 failed Immich logins | 0 |
| `RootAccessRefused` | warning | sudo or su refused a user | 0 |
| `ADPasswordGuessing` | warning | 10 failed domain logons (4625, 4771) for user accounts from one address in 10 minutes | 0 |
| `LinuxAccountCreated` | warning | A host has a new local account with a login shell, or a new member of a group such as sudo or adm | 0 |
| `KeycloakAdminChange` | warning | Something changed through the admin API of Keycloak. keycloak-config-cli does this when a merge changes the realm | 1 |
| `VaultRootTokenOrRekey` | critical | Someone started to make a root token of Vault or to change its unseal keys | 0 |
| `SSHNewKeyUsed` | warning | An SSH login used a key that no login used in the 21 days before | 0 |
| `SSHNewUserOnHost` | warning | An SSH login to a host as a user that did not log in to it in the 21 days before | 1 |
| `SudoNewUser` | warning | sudo ran a command for a user that did not use sudo on that host in the 21 days before | 0 |
| `ProxmoxNewUserLogin` | warning | A login to Proxmox as a user or an API token that did not log in to that host in the 21 days before | 0 |
| `CronChanged` | warning | cron read a changed crontab (not the two files that Proxmox and TrueNAS write) | 0 |
| `ConsoleLogin` | warning | A login on the console of a host, not over SSH | 0 |
| `AppArmorDenied` | warning | AppArmor stopped a confined program (not the five profiles that make denials in normal work) | 0 |
| `KernelModuleNotSigned` | critical | The kernel loaded a module with no valid signature (not spl and zfs) | 0 |
| `LinuxSecurityFileChanged` | warning | auditd recorded a change, or a refused change, to a file that controls logins, root access, Proxmox accounts, the audit rules or the log forwarding (not by dpkg) | 2 to 4 days in a month for each host: the deploys that change such a file |
| `LinuxKernelModuleLoadedByUser` | warning | A user that logged in loaded or removed a kernel module | Not known |
| `LinuxAuditSwitchedOff` | critical | Someone switched the audit system of a host off, or removed its rules and did not load them again | 0 |
| `LinuxAuditdStopped` | warning | systemd stopped auditd and did not start it again | 0 |
| `SuricataMalwareTraffic` | critical | Suricata saw traffic of malware (command server, coin miner, exploit kit, answer of a host that was taken over) | 0 |
| `SuricataExploitAttemptOnOwnApp` | warning | Suricata saw an exploit for software in use here (Plex, Minecraft, Immich, Keycloak and others), sent to a host here | 1 |
| `DNSThreatDomainRepeated` | warning | One device asked 10 times in an hour for one name on the DNS blocklist `threats` | 0 |
| `LogSourceSilent` | warning | A router, a Proxmox host, TrueNAS or a Windows server sent no line for 2 hours, while the other sources still send | 0 |
| `WindowsLogChannelUnreadable` | warning | Alloy on a Windows server could not read one of its event logs for 10 minutes | 1 |

The base rate is the number of times the alert would have fired on the logs
of 2026-10-30 to 2026-11-28, which is all that Loki keeps. For
`LinuxAccountCreated`, `KeycloakAdminChange`, `VaultRootTokenOrRekey`,
`SSHNewKeyUsed`, the two Suricata alerts, `DNSThreatDomainRepeated`,
`WindowsLogChannelUnreadable` and the seven alerts from `SSHNewUserOnHost` to
`KernelModuleNotSigned`, it is the logs of 2026-11-16 to 2026-12-14. Each rule in
`rules.yaml` has a comment that tells why the alert is there and why its limit
is what it is.

The four alerts from `LinuxSecurityFileChanged` to `LinuxAuditdStopped` read
the records of auditd on the Linux hosts (LINDS-Ansible, role `linux_audit`).
The records started on 2026-12-16, so their base rate is from the change
times of the watched files on the eight hosts, 2026-11-16 to 2026-12-16.
`LinuxSecurityFileChanged` fires when a deploy of LINDS-Ansible changes a
watched file. The label `user` is the user that logged in, also after `sudo`.

`LogSourceSilent` has the label `site`. While `RouterTunnelDown` fires for
the tunnel to LINDS, Alertmanager holds back the alerts for the LINDS hosts.
To watch one more host, add its name to both lists in the rule and to
`STEADY_HOSTS` in `dashboards.py`. Add only a host that sends logs all the
time: a host with hours of quiet makes a false alert.

## Where the logins come from

| System | Log | Success | Failure | Address of the source |
|---|---|---|---|---|
| SSH | syslog, `appname=~"sshd.*"` | `Accepted <method> for <user> from <address>` | `Failed`, `Invalid user`, `Connection closed by ... user`, `Disconnected from ... user` | Yes |
| sudo, su | syslog, `appname=~"sudo\|su"` | `<user> : TTY=... ; USER=... ; COMMAND=...` | `user NOT in sudoers`, `incorrect password attempts`, `FAILED SU` | No |
| Proxmox | syslog, `appname="pvedaemon"` | `successful auth for user` | `authentication failure; rhost=...` | Failures only |
| VPN | syslog, `appname="charon-systemd"` | `IKE_SA <conn>[n] established between` | `EAP-MS-CHAPv2 verification failed`, `no EAP key found` | Successes only |
| Windows | Loki push from Alloy, `job="windows"` | Not sent | 4625, 4771, 4776 | Yes (4625, 4771) |
| Keycloak | pod log, `org.keycloak.events` | `type="LOGIN"` | `type="LOGIN_ERROR"` | Yes |
| Immich | pod log, `namespace="immich"` | Not read | `Failed login attempt for user <user> from ip address <address>` | Yes |
| Argo CD | pod log, `argocd-server` | `Web login successful`, `session.SessionService/Create` | `Create` with an error | No |
| Grafana | pod log, warn level | Not logged | `Failed to authenticate request` | No |
| Vault | pod log | Not logged | Not logged | No |

Keycloak writes its login events because of `additionalOptions` in
`apps/keycloak/keycloak.yaml` (the success level of the event listener
`jboss-logging`).

## Files

| File | What it is |
|---|---|
| `dashboards.py` | Makes the three dashboard files. Edit it, then run `python3 monitoring/security/dashboards.py`. With `--check`, it only tells whether the files are up to date. |
| `security-overview-dashboard.yaml`, `security-access-dashboard.yaml`, `security-commands-dashboard.yaml` | The dashboards. Generated by `dashboards.py`; do not edit them by hand. |
| `rules.yaml` | The alerts, as a ConfigMap with the label `loki_rule`. |
| `kustomization.yaml` | The Argo CD application `monitoring-security` (`applications/monitoring-security.yaml`) syncs this directory. |

## Test the alerts

1. Get `lokitool` of the Loki version that runs (the `lokitool-linux-amd64`
   file of the Loki release on GitHub).
2. Write the rule file out of the ConfigMap:

   ```bash
   yq '.data["security.yaml"]' monitoring/security/rules.yaml > /tmp/security.yaml
   ```

3. Check the syntax and the LogQL:

   ```bash
   lokitool rules lint --dry-run --rule-files=/tmp/security.yaml
   ```

4. Run an expression in Grafana Explore (data source Loki) over a time range
   that has the event. Change the limit (for example `>= 10` to `>= 1`) to see
   what it counts.

## Limits

- Windows sends its failed logons and its changes to accounts and groups,
  not its successful logons (LINDS-Ansible role `windows_logs`).
- The domain has no lockout policy, so no account is locked out (4740).
- Vault has no audit device. It writes no line for a login or a secret read.
- Grafana logs at warn: it writes no line for a successful login.
- Loki's ruler does not store the history of its alerts. The overview shows
  the security alerts that fire now, and the history of the Prometheus alerts
  on the defences.
- `hubble_drop_total` has no pod or namespace, only the reason.
- auditd runs on the routers, the Proxmox hosts, the media hosts and the jump
  host. TrueNAS, the Talos nodes and the containers of Proxmox do not send
  audit records.
- The audit alerts do not read the changes that `dpkg` makes, and the keys
  `cron` and `systemd-units` have no alert. `CronChanged` reads the log of
  cron.
- The Commands dashboard does not show a program that a service or a timer
  started (it has no login session), or a shell built-in such as `cd`. It
  has no alerts.
- A cron job of a user is a login session for auditd. A host where root logs
  in directly and has a cron job each minute makes about 1,700 sessions a
  day. Loki makes one series for each session and stops a query at
  `max_query_series` (10,000, `applications/monitoring-loki.yaml`). If the
  two session panels show "maximum number of series", select fewer hosts or
  a shorter time range.
- In usual operation a host that does not record commands sends no audit
  line. A rule cannot tell that the audit lines of one host stopped while
  its other logs continue.
  `LogSourceSilent` tells when all the logs of a host stop.
- The "new" panels of the SSH section compare with the 14 days before the
  time range. Loki keeps 30 days, so they are right for a time range of up to
  16 days.
