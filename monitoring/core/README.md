# Core monitoring

This folder has the parts of the monitoring that belong to no other folder of
[`monitoring/`](../): where the alerts go, the alerts of the cluster, and the
rules and dashboards of the routers, the network, the storage of the Proxmox
hosts and the logs. The Application `monitoring-core` applies it. Prometheus,
Alertmanager, Grafana and Loki are in `applications/monitoring-kube-prometheus-stack.yaml`
and `applications/monitoring-loki.yaml`.

## Contents

| File | Contents |
| --- | --- |
| `alertmanager-config.yaml` | The routes of Alertmanager. Each alert goes to Discord one time |
| `external-secret.yaml` | The Discord webhook, from Vault |
| `alerts.yaml` | 65 alerts: the nodes, pods and volumes, Argo CD, the certificates, PostgreSQL, the ingress, External Secrets, the monitoring, and catcrawl |
| `pushgateway.yaml` | The Pushgateway. Each catcrawl CronJob pushes its result to it at the end of a run |
| `router-metrics.yaml` | What Prometheus scrapes from the two routers, and 22 alerts: the WAN, the tunnel, the LAN, the port forwards, DNS and Suricata |
| `router-dashboard.yaml` | The dashboard **Router** |
| `suricata-dashboard.yaml` | The dashboard **Suricata**. Generated |
| `dns-blocking-dashboard.yaml` | The dashboard **DNS blocking**. Generated |
| `network-devices-dashboard.yaml` | The dashboard **Network devices**: what each device looks up and connects to |
| `router-vpn-alerts.yaml` | Loki alerts on failed logins to the VPN |
| `proxmox-storage-health.yaml` | The scrape of the storage health of the two Proxmox hosts, and 39 alerts: ZFS, SMART, the RAID controller, the thin pools, Backblaze |
| `logs-kubernetes-dashboard.yaml`, `logs-syslog-dashboard.yaml`, `logs-windows-dashboard.yaml` | The dashboards of the folder **Logs** in Grafana |
| `windows-security-alerts.yaml` | Loki alerts on attacks against the Windows domain |
| `tests/` | The unit tests of the alert rules |

The routers, the Proxmox hosts and the Windows servers are not in the
cluster. LINDS-Ansible configures what they send: the roles `router`,
`storage_health` and `windows_logs`.

## Change a file

- **A generated dashboard.** Change the `.py` file beside it, then run
  `.github/scripts/check-generated.sh`. It makes the two files again. Commit
  the result.
- **An alert rule.** Run `.github/scripts/test-rules.sh`. It needs `yq` and
  `promtool`. CI runs the same script.
- **A new file.** Add it to `kustomization.yaml`.

**NOTE:** A dashboard is a ConfigMap with the label `grafana_dashboard`. A
Loki rule is a ConfigMap with the label `loki_rule`. Grafana and Loki read
them by that label.
