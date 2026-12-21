# The arr stack

Sonarr and Radarr find, download and file TV series and movies for Plex at
LINDS. This page tells you how the parts work together, where each setting
is, and how to change one.

## The parts

| Part | File | What it does |
|---|---|---|
| Sonarr, Radarr | `sonarr.yaml`, `radarr.yaml` | Know which series and movies are wanted. Search the indexers, send a torrent to qBittorrent, and file the result in the library. |
| Prowlarr | `prowlarr.yaml` | Holds the indexers (the torrent sites) and gives them to Sonarr and Radarr. |
| FlareSolverr | `flaresolverr.yaml` | Passes the Cloudflare check of an indexer for Prowlarr. |
| Configarr | `configarr.yaml`, `configarr-config.yaml` | Writes the settings in git into Sonarr, Radarr and Prowlarr each hour. |
| decluttarr | `decluttarr.yaml`, `decluttarr-config.yaml` | Removes a download that cannot finish, so that the app searches again. |
| tracker-popular | `tracker-popular.yaml`, `tracker-popular.py` | Gives Radarr the popular movies of the private tracker as an import list. |
| qbit_manage | `qbit-manage.yaml`, `qbit-manage-config.yaml` | Removes a torrent and its data when no library file uses the data and it seeded enough. |
| Maintainerr | `maintainerr.yaml` | Removes movies and series from the library that nobody watched for a long time. |
| Bazarr, Tautulli | `bazarr.yaml`, `tautulli.yaml` | Subtitles (not set up), and Plex statistics. |
| The media share | `nas-volume.yaml` | The volume of the LINDS NAS that the apps mount at `/mnt/nas`. |

qBittorrent is not in the cluster. It runs on LINDS-Torrent-02
(LINDS-Ansible, role `torrent`).

## Where a setting is

| Setting | Where | How to change it |
|---|---|---|
| Custom formats, quality profiles, sizes, delay profile, media management, download client, lists, Plex connection, root folders | `configarr-config.yaml` | Change the file. Merge. The next run of Configarr (minute 43 of each hour) writes it. |
| Which indexers there are, and their logins | Vault, `linds-keyvault/arr` | See "The indexers" below. |
| The API keys of the three apps | Vault, `linds-keyvault/arr` | See "The indexers" below. |
| The Plex sign-in of the Plex connections and the Plex Watchlist lists | The app | Sign in again in the web UI. Configarr does not have the token and does not change it. |
| Radarr: Clean Library Level | The app | Settings > Import Lists. See "The lists" below before you change it. |
| The Minimum Availability and the Monitor setting of each list | The app | Settings > Import Lists. Configarr has no key for them and does not change them. Tracker Popular has "Announced": each movie on it has a release on the tracker already. |
| The webhook of the Ruddarr phone app | The app | The phone app makes and changes it. |
| The movies and series, their history, the blocklist | The app (its database, on the `*-config` volume) | The web UI. |

A change that you make in the web UI to a setting in the first row lasts
until the next run of Configarr. This is on purpose: git is the record.

To see what a change does before you merge it, run Configarr with `DRY_RUN`.
The top of `configarr.yaml` has the command. The log shows a "Diff Report"
for each app.

## How a release is chosen

The rule: take an x265 release if there is one. Take x264 only if no x265
release is there, or if the x265 downloads failed.

Sonarr and Radarr put releases in order by these things, the first one first:

1. The quality tier (for example Bluray-1080p above WEBDL-1080p)
2. Repack or proper
3. The custom format score
4. The seeders
5. The size

A score decides only between releases of the same tier. So, to make x265
win, the profiles here have one tier:

- All 720p and 1080p sources are in one group. No source is better than
  another one.
- "Propers and Repacks" is set to "Do not Prefer". A repack gets a small
  score as a replacement.
- The scores are x265 +50, 1080p +10, repack or proper +5.

The result is this order: x265 1080p, x265 720p, x264 1080p, x264 720p.

Two more settings make this work:

- The delay profile holds a release for 48 hours, unless its score is 60 or
  more (x265 at 1080p). So an x264 release that comes first does not win
  only because it is first. The delay counts from the age of the release,
  so an old movie does not wait.
- Each quality has a preferred size. Between two releases that are equal in
  all other things, the one nearest to that size wins. Without it the
  largest one wins.

When a download fails, the app puts the release on its blocklist and takes
the next one in the same order.

## Downloads that cannot finish

A torrent without seeders does not fail. It waits, and the app waits with
it. decluttarr looks at the two queues each 10 minutes and removes a download
that:

- moved no data for 2 days
- got no metadata for 6 hours
- failed in qBittorrent, or lost its files

It puts the release on the blocklist. The app then searches again.

For a torrent of a private tracker, decluttarr removes only the queue entry.
The torrent stays in qBittorrent, because the tracker counts what you
downloaded. Remove it there by hand.

To keep a torrent whatever its state, give it the tag `Keep` in qBittorrent.

## The lists

Radarr adds movies from its import lists:

- **Plex Watchlist**: what a person put on the watchlist in Plex.
- **Tracker Popular**: the 50 movies of this year and last year with the
  most seeders on the private tracker (`tracker-popular.py`).

Sonarr has the Plex Watchlist only.

> **Radarr deletes a movie that is on no list.** "Clean Library Level" is
> "Remove Movie and Delete Files". This is on purpose: the lists are the
> library. At each list sync, Radarr removes each movie that no list holds,
> with its files.
>
> - A movie that you add by hand in Radarr is deleted at the next list sync.
>   Put it on the Plex Watchlist as well.
> - If you delete a list, Radarr deletes each movie that only that list
>   holds. A list that is only set to off keeps its movies: Radarr does not
>   forget the movies of a list until the list is deleted. To end a list,
>   delete it in Radarr and in `configarr-config.yaml`.
> - Radarr cleans only when it gets a list again: the Plex Watchlist each
>   6 hours, Tracker Popular each day.
> - Radarr does not clean while a list fails. For this reason
>   tracker-popular answers with an error when it has no good list. It never
>   gives an empty list.

## The indexers

Which torrent sites are used is not public. So no file in this repository
names one. Vault has them, in the entry `linds-keyvault/arr`:

| Key | What it is |
|---|---|
| `radarr_api_key`, `sonarr_api_key` | The API key of the app (Settings > General) |
| `prowlarr_api_key` | 32 hex characters. `prowlarr.yaml` gives the key to Prowlarr. |
| `prowlarr_indexers` | The list of indexers: one line of JSON |
| `popular_indexer` | The name of the indexer in that list that tracker-popular reads |

`prowlarr_indexers` is a list in the form that Configarr documents for
`prowlarr.indexers.data`. An example with two indexers:

```json
[{"name":"Example","definition":"example","enable":true,"sync_profile":"Standard","priority":25,"tags":["apps"]},
 {"name":"Example (popular)","definition":"example","enable":true,"sync_profile":"Standard","priority":50,"fields":{"username":"me","password":"secret","sort":2}}]
```

In Vault the value must be one line.

- `definition` is the name of the indexer definition in Prowlarr (Indexers >
  Add Indexer; the file names in `/config/Definitions`).
- `fields` has the settings of that indexer, such as a login.
- The tag `apps` gives the indexer to Sonarr and Radarr. The tag `sonarr` or
  `radarr` gives it to that app only. An indexer without one of these tags
  stays in Prowlarr only.
- The tag `flaresolverr` sends the indexer through FlareSolverr.
- An indexer that is not in the list is removed from Prowlarr, and then from
  Sonarr and Radarr.

The indexer of `popular_indexer` is a second entry of the private tracker.
It has no tag `apps`, and its sort order is "seeders". An empty search on it
gives the torrents with the most seeders: that is the popular list. The
first entry of the tracker keeps the sort order "created", which RSS sync
needs.

To change a value, run this. Then force-sync the two ExternalSecrets (their
`refreshPolicy` is `OnChange`, so a Vault edit alone does nothing):

```bash
kubectl -n vault exec -i vault-0 -- sh -c 'read -r VAULT_TOKEN; export VAULT_TOKEN;
  vault kv patch -mount=linds-keyvault arr prowlarr_indexers=-'
kubectl -n arr annotate externalsecret arr-api-keys configarr-secrets force-sync=$(date +%s) --overwrite
```

The next run of Configarr writes the change. To run it now:

```bash
kubectl -n arr create job --from=cronjob/configarr configarr-manual
```

## Problems

**The alert ConfigarrFailing.** No run of Configarr ended without an error
for 4 hours. The description of the alert says what to read.

**One run of Configarr fails with "Connection test failed" after you add an
indexer.** Configarr waits 10 seconds for Prowlarr to test a new indexer. A
site with a Cloudflare check, or a tracker with a login, can take longer.
Prowlarr completes the test and saves the indexer. The next run finds it and
ends without an error.

**A new stack needs three or four runs of Configarr.** The parts depend on
each other in this order: Prowlarr gets the two entries of the private
tracker (one run for each, see above), then tracker-popular has a list (it
tries again each 10 minutes), then Radarr accepts the list "Tracker
Popular". Radarr tests a new list and refuses one that gives an error. Each
run does what it can, and the next run does the rest. To go faster, start
the runs by hand and restart tracker-popular between them.

**The test of the second entry of the private tracker fails with "Unable to
parse JSON response".** Two logins to the same account at the same moment
do this: Prowlarr was still giving the first entry to Sonarr and Radarr.
Wait a minute and run Configarr again.

**An indexer is in Prowlarr but not in Sonarr or Radarr.** Look for the tag
`apps` on the indexer. Then read the log of Prowlarr: the app refuses an
indexer that gives no result in its categories ("No Results in configured
categories"). Prowlarr tries again at each sync. If the other app accepts
the indexer, replace the tag `apps` with the tag of that app.

**Radarr shows "Lists unavailable".** A list failed, and Radarr does not
clean the library while it fails. For Tracker Popular, open
`http://tracker-popular.arr.svc.cluster.local:8080/` from a pod. It shows
the list, the numbers that made it, and the last error.

**A release that you would choose by hand is not the first in an interactive
search.** Look at the columns in this order: quality tier, score, seeders,
size. The first release from the top that is not rejected is the one that an
automatic search takes.
