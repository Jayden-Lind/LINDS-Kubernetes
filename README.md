# LINDS Kubernetes Homelab

This repository holds the configuration of my personal Kubernetes homelab. One **Talos Linux** cluster runs on **Proxmox VE** at two sites. The focus is fast networking, GitOps and automation.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="img/cluster-dark.svg">
  <img alt="The cluster: seven Talos nodes in two zones, BGP to each site's router, and the platform layers and workloads" src="img/cluster-light.svg">
</picture>

The network and the hardware under the cluster are on [jayden-lind.github.io/homelab](https://jayden-lind.github.io/homelab/).

## Cluster Overview

* **Nodes:** 1 control plane and 4 workers at JD, 2 workers at LINDS. Each node has the label `topology.kubernetes.io/zone` (`jd` or `linds`).
* **OS:** Talos Linux on Proxmox VE
* **Networking:** [Cilium](https://cilium.io/) with the **eBPF dataplane**, native routing and the **BGP control plane**. The nodes of each site peer with that site's Debian router (FRR). Hubble shows the flows.
* **Service Load Balancing:** Cilium LB-IPAM (`172.16.1.0/24`) advertised over BGP, no MetalLB
* **Proxy:** kube-proxy is **disabled**. Cilium's kube-proxy replacement does the service load balancing.
* **Storage:** ZFS on the JD Proxmox host. [democratic-csi](platform/democratic-csi/) makes an iSCSI volume for each claim (`zfs-iscsi`). Shared data comes over NFS (`nfs-csi`) and SMB.
* **Databases:** [CloudNativePG](platform/postgresql/README.md), with WAL archive and base backups to S3
* **GitOps:** [Argo CD](https://argo-cd.readthedocs.io/) provisions and manages all applications
* **Monitoring:** Prometheus, Alertmanager, Grafana, Loki and Alloy. They also watch the routers, the hypervisors and the Windows servers ([monitoring/hardware/](monitoring/hardware/README.md)).

The versions are in code: Talos, Kubernetes and Cilium in [LINDS-Terraform](https://github.com/Jayden-Lind/LINDS-Terraform/tree/main/proxmox), the charts in [`applications/`](applications/). Renovate opens a pull request for each new release.

## Layout

| Folder | Contents |
| --- | --- |
| [`applications/`](applications/) | One Argo CD `Application` for each application. The file name is the name of the `Application`. Argo CD does not read `applications/disabled/` |
| [`apps/`](apps/) | The manifests of the workloads: Immich, the arr stack, Keycloak, the game servers, catcrawl and others |
| [`platform/`](platform/) | The manifests of the cluster services: storage, certificates, secrets, DNS, the ingress with client certificates, PostgreSQL, and [`platform/base/`](platform/base/) (the CoreDNS configuration, the Argo CD ingress, the account that the routers read the Services with) |
| [`monitoring/`](monitoring/) | The dashboards, rules and exporters, one folder for each topic. [`monitoring/core/`](monitoring/core/) has the alert routing and what belongs to no other topic |
| [`bootstrap/`](bootstrap/) | The install of Argo CD |
| [`docs/`](docs/) | The runbooks |
| [`archived/`](archived/) | Manifests that are not deployed |

An application that is only a Helm chart has no folder: its values are in its
file in `applications/`.

## Checks

GitHub Actions checks each pull request ([`.github/workflows/ci.yaml`](.github/workflows/ci.yaml)):

- Each kustomization builds, and each manifest is valid for its schema.
- The alert rules pass their unit tests: `.github/scripts/test-rules.sh`.
- Each generated dashboard is up to date with its generator:
  `.github/scripts/check-generated.sh`.
- `yamllint`, `shellcheck` and `actionlint` find no problem.

A comment on the pull request shows what a merge changes: the objects that
are new, changed or removed in each Application, and the pods that restart
(`.github/scripts/preview.py`). It compares manifests. It does not read the
cluster.

## Bootstrap

After building the cluster with [Terraform](https://github.com/Jayden-Lind/LINDS-Terraform/blob/main/proxmox/talos.tf), the cluster is hydrated with two `kubectl` commands:

```bash
# 1. Install Argo CD (pinned version + config baked in via kustomize)
kubectl apply --server-side -k bootstrap/

# 2. Create the root app-of-apps - Argo CD takes over from here
kubectl apply -f applications/root.yaml
```

Three things are not in git and cannot come from Vault. Make them by hand, in this order. What needs them waits until they are there.

| What | Who needs it | How |
| --- | --- | --- |
| The Secret `democratic-csi-iscsi-config` in the namespace `democratic-csi` | The storage driver of the volumes | The command in [`platform/democratic-csi/values.yaml`](platform/democratic-csi/values.yaml) |
| The Secret `vault-unseal-key` in the namespace `vault` | Vault, to unseal itself at each start | [Unseal Vault after a restart](docs/vault-unseal.md) |
| The login of External Secrets in Vault | All other Secrets | [`platform/external-secrets/vault-kubernetes-auth-setup.sh`](platform/external-secrets/vault-kubernetes-auth-setup.sh) |

The [root Application](applications/root.yaml) syncs everything in [`applications/`](applications/), which includes [Argo CD itself](applications/argocd.yaml) (self-managed from [`bootstrap/`](bootstrap/)). Adding a new app is just committing a new `Application` manifest to `applications/` — no manual `kubectl` needed. Argo CD upgrades are done by bumping the pinned version in [`bootstrap/kustomization.yaml`](bootstrap/kustomization.yaml).

## From a commit to a running pod

```mermaid
flowchart LR
    tf["LINDS-Terraform<br/>Talos, Cilium, BGP"] -->|builds| cluster["Cluster"]
    cluster -->|"bootstrap/"| argo["Argo CD"]
    renovate["Renovate"] -->|pull requests| repo["This repository<br/>applications/"]
    repo -->|root app of apps| argo
    argo -->|sync and self-heal| apps["Workloads"]
    vault["Vault"] -->|External Secrets| apps
```

* **Argo CD** manages all workloads, applications, monitoring, logging, and supporting services.
* **Exception:** Cilium (Helm release, BGP peering and the LB IP pool) is managed from [LINDS-Terraform](https://github.com/Jayden-Lind/LINDS-Terraform/tree/main/proxmox) next to the Talos machine configs, because the CNI has to exist before Argo CD can run.
* **Secrets** stay in Vault. External Secrets copies them into the cluster. No secret is in this repository.
* **Updates:** [Renovate](renovate.json5) opens pull requests for charts and images. An image that follows a tag such as `latest` has the digest of the tag in git. When the tag moves, Renovate merges the new digest by itself after the checks pass.

## How traffic reaches a service

```mermaid
flowchart LR
    home["Client at home<br/>or on the VPN"] -->|"AD DNS gives the service address"| ingress["nginx-ingress<br/>172.16.1.11"]
    away["Client on the internet<br/>with a client certificate"] -->|"Cloudflare DNS gives the JD address"| router["jd-router-01<br/>port forward, Suricata"]
    router --> mtls["nginx-ingress-mtls<br/>172.16.1.12"]
    router -->|"published ports only"| lb["LoadBalancer Services<br/>game servers, Plex"]
    ingress --> pods["Pods"]
    mtls --> pods
```

* Cilium gives each `LoadBalancer` Service an address from `172.16.1.0/24` and advertises it to the routers over BGP. The address is reachable from both sites and from the VPN.
* `external-dns` writes the internal name to the AD DNS zone. Clients at home go directly to the Service.
* Nothing is public by default. A Service or an Ingress becomes public only with the `public.linds.com.au/*` annotations: the router then forwards the port, and `external-dns-public` writes the name to Cloudflare. See [docs/publish-a-service.md](docs/publish-a-service.md).
* Web applications that are public use the `nginx-mtls` ingress class. It refuses a connection that has no valid client certificate. See [platform/nginx-ingress-mtls/](platform/nginx-ingress-mtls/README.md).

## Key Features

* **eBPF dataplane:** Improves performance and observability, removes the need for kube-proxy.
* **BGP integration:** Cilium peers with the router of each site, advertising pod CIDRs, ClusterIPs and LoadBalancer IPs for seamless external access.
* **Declarative GitOps:** All apps are managed through Git with Argo CD, enabling full reproducibility and rollback.
* **mTLS-only ingress:** A dedicated ingress class for publishing services to the internet behind client-certificate auth — see [platform/nginx-ingress-mtls/](platform/nginx-ingress-mtls/README.md).
* **AD-backed SSO:** Keycloak federates users and groups read-only from the `linds.com.au` Active Directory over LDAPS, and fronts the services that speak OIDC/SAML natively — see [apps/keycloak/](apps/keycloak/README.md).
* **Two sites, one cluster:** Workloads can be pinned to a zone or spread across both. The descheduler keeps the spread after a node restart.

## Runbooks

* [Publish a service to the internet](docs/publish-a-service.md)
* [PostgreSQL restore drill](docs/postgres-restore-drill.md)
* [iSCSI volume mount failures](docs/iscsi-pvc-mount-failures.md)
* [Storage tuning at JD](docs/jd-storage-tuning.md)
* [Rotate the catcrawl database password](docs/rotate-catcrawl-db-password.md)
* [Unseal Vault after a restart](docs/vault-unseal.md)

---

This setup prioritizes clean GitOps workflows, minimal moving parts, and high-performance networking using Cilium.
