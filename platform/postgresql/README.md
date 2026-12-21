# CloudNativePG — `linds-postgres`

PostgreSQL cluster managed by the CNPG operator, with backups and WAL archiving
to `jd-s3-01` (versitygw, LXC 107 on jd-proxmox-02) via the **Barman Cloud
plugin** (CNPG-I).

| Component | Where | Version source |
|---|---|---|
| Operator | `applications/cloudnativepg-operator.yaml` (Helm chart `cloudnative-pg`) | chart `targetRevision` |
| Barman Cloud plugin | `kustomization.yaml` (release manifest URL) | URL tag |
| Postgres image | `postgres-cluster.yaml` `spec.imageName` | pinned tag **and digest** |

## Image pinning (important)

`spec.imageName` is pinned to an exact tag **plus digest**
(for example `19.0-standard-trixie@sha256:…`). Never use a floating tag like `:18` —
nodes pull it at different times, so instances end up on different builds. This
bit us once: the primary had pgvector 0.8.1 while the DB catalog was at 0.8.2,
and Immich refused to start.

Also note:

- The plain `ghcr.io/cloudnative-pg/postgresql:18` "system" images are
  **deprecated**. Use the `-standard-` flavour — it includes pgvector, which
  Immich needs (`-minimal-` does not).
- All databases use `LC_COLLATE=C`, so Debian base / glibc jumps
  (bullseye→trixie) are safe for indexes.

### Before a new image: check pgvector

A new build of the image can bring a new pgvector, and the tag and the digest
do not show it. Immich reads the pgvector version that the image supplies each
time one of its pods starts, and stops if that version is not in its range.
Pods that already run continue to operate, so the fault shows only at the next
start. This occurred in December 2026: the build from 2026-12-15 brought
pgvector 1.0.0, and Immich 3 accepted only `>=0.5 <1`.

Before you merge a pull request for the image:

1. Read the pgvector version in the new image. Use the digest from the pull
   request:

   ```sh
   kubectl -n default run pgvector-check --rm -i --quiet --restart=Never \
     --image=ghcr.io/cloudnative-pg/postgresql@sha256:<DIGEST> --command -- \
     sh -c 'grep default_version /usr/share/postgresql/*/extension/vector.control'
   ```

2. Make sure that the Immich version in `apps/immich/immich.yaml` accepts it.
   `VECTOR_VERSION_RANGE` in `server/src/constants.ts` of that Immich version
   must include it. Immich 4 has `>=0.7 <2`.

After the merge, Immich updates the extension in the database when one of its
pods starts. To see the two versions:

```sh
kubectl -n postgresql-linds exec linds-postgres-1 -c postgres -- \
  psql -U postgres -d immich -Atc "select default_version, installed_version from pg_available_extensions where name = 'vector'"
```

`default_version` is the version in the image, and `installed_version` is the
version in the database. Immich refuses to start when one of them is not in
its range.

**To upgrade Postgres:** find the new tag, resolve its digest, update both in
`postgres-cluster.yaml`, push to master. CNPG rolls replicas first, then does a
switchover (`primaryUpdateMethod: switchover`).

```sh
TOKEN=$(curl -s "https://ghcr.io/token?scope=repository:cloudnative-pg/postgresql:pull" | jq -r .token)
curl -sI -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.oci.image.index.v1+json" \
  "https://ghcr.io/v2/cloudnative-pg/postgresql/manifests/<TAG>" | grep -i docker-content-digest
```

## Backups

- **Nightly base backup** (`ScheduledBackup`, midnight) + **continuous WAL
  archiving** (`isWALArchiver: true`) → full **PITR** within the 7-day
  retention window.
- Everything lives in `s3://postgresql-backup/<serverName>/` on versitygw
  (`jd-s3-01.linds.com.au:9000`; until 2026-10-17 MinIO, hence the ObjectStore
  name `minio-store`, kept because renaming it changes the Cluster spec and
  restarts both instances). The gateway stores objects as plain files, so on
  jd-proxmox-02 the same data is under `/mnt/NAS/s3/buckets/postgresql-backup/`. The active `serverName` is set **once** on the
  Cluster's plugin config (currently `linds-postgres-restored-4`). Base backups
  and WALs must share one serverName path or restores are impossible — the
  plugin ignores any `serverName` in `ScheduledBackup.pluginConfiguration`, so
  don't set one there.

Check backup health:

```sh
kubectl -n postgresql-linds get backups | tail -3
kubectl -n postgresql-linds get cluster linds-postgres -o yaml | grep -A5 conditions
# WAL archiving state (runs on the primary):
kubectl get --raw "/api/v1/namespaces/postgresql-linds/pods/<primary-pod>:9187/proxy/metrics" \
  | grep cnpg_pg_stat_archiver
```

Prometheus alerts watch both parts, so these commands are for a look by hand
only:

| Alert | Where | Fires when |
| --- | --- | --- |
| `PostgreSQLWALArchivingFailing`, `PostgreSQLWALArchivingStale` | `monitoring/core/alerts.yaml` | WAL archiving fails, or archived nothing in 36 hours |
| `PostgreSQLBaseBackupFailed` | `monitoring/core/alerts.yaml` | A base backup failed in the last day |
| `PostgreSQLBaseBackupStale` | `monitoring/overview/rules.yaml` | The newest base backup is more than 36 hours old |
| `PostgreSQLBackupMetricsMissing` | `monitoring/overview/rules.yaml` | The plugin does not report the age of the backups |

With `method: plugin`, the collector of CNPG reports `0` for the last
*successful* backup. Use the metrics of the plugin (`barman_cloud_*`).

To prove the backups are restorable, use
[`docs/postgres-restore-drill.md`](../../docs/postgres-restore-drill.md), which
restores into a throwaway cluster in its own namespace. **Not** the rebuild
procedure below: that one deletes the live cluster.

## Rebuilding the cluster from backup (no serverName bump needed)

This is disaster recovery, not a backup test — it destroys and recreates the
live cluster. To verify a backup without risking anything, drill instead:
[`docs/postgres-restore-drill.md`](../../docs/postgres-restore-drill.md).

Historically every rebuild required inventing a new serverName
(`linds-postgres` → `-new` → `-restored-3` → `-restored-4`) because the plugin
refuses to archive WAL into a non-empty path ("Expected empty archive" — a
guard against two clusters writing one archive).

That hack is gone. The Cluster now carries:

- `cnpg.io/skipEmptyWalArchiveCheck: enabled` annotation — both the operator
  and the barman-cloud plugin honour it during recovery, and
- a permanent `bootstrap.recovery` + `externalClusters` block pointing at **its
  own** archive path.

So disaster recovery is simply:

```sh
kubectl -n postgresql-linds delete cluster linds-postgres   # if it still exists
# then let ArgoCD re-apply, or:
kubectl apply -k platform/postgresql/
```

The new cluster restores from the latest backup in its own path, starts a new
timeline, and archives to the same path. WAL filenames embed the timeline ID so
histories don't collide, and the 7-day retention ages out the old timeline.
`ScheduledBackup.immediate: true` takes a fresh base backup as soon as it's
created.

The safety trade-off: the annotation disables the "is this archive really
mine?" check at bootstrap. That's fine while exactly one cluster uses this
path — never point a second live cluster at the same serverName.

For point-in-time recovery instead of latest, add under
`bootstrap.recovery`:

```yaml
      recoveryTarget:
        targetTime: "2026-07-10 03:00:00+10"
```

(Remove it again after the rebuild.)

## Operator / plugin upgrades

- Operator: bump the chart `targetRevision` in
  `applications/cloudnativepg-operator.yaml`.
- Plugin: bump the release-manifest URL in `kustomization.yaml`. Plugin CRD
  features must match — e.g. `data.compression: lz4` needs plugin ≥ 0.13.
- Known issue ([cloudnative-pg#9107](https://github.com/cloudnative-pg/cloudnative-pg/issues/9107)):
  operator upgrades with the plugin installed have been seen to stall after
  upgrading one standby. If instances stop rolling, check
  `kubectl -n postgresql-linds get cluster` and delete the stuck pod to nudge it.

## Housekeeping

Stale bucket prefixes from the old serverName bumps (`linds-postgres`,
`linds-postgres-new`, `linds-postgres-restored-3`) still hold dead data —
retention only prunes the **active** path. Safe to delete manually once
comfortable:

```sh
mc alias set s3 http://jd-s3-01.linds.com.au:9000 <ACCESS_KEY> '<SECRET_KEY>'
mc rm --recursive --force s3/postgresql-backup/linds-postgres/ \
  s3/postgresql-backup/linds-postgres-new/ \
  s3/postgresql-backup/linds-postgres-restored-3/
```

(Any S3 client works; sign for region `us-east-1`, the only one versitygw
accepts. The keys are in Vault at `linds-keyvault/cnpg-s3-creds`.)
