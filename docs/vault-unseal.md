# Unseal Vault after a restart

Vault starts sealed, and it has one unseal key. A command in the Vault pod
enters that key at each start of Vault. So a restart of the pod, or of its
node, needs no person.

## How it works

- The unseal key is in the Secret `vault-unseal-key` (key `key`) in the
  namespace `vault`. A person makes the Secret by hand. It is not in git, and
  it cannot come from Vault.
- The Application `vault` ([`applications/vault.yaml`](../applications/vault.yaml))
  mounts the Secret in the Vault container at `/vault/unseal` and gives the
  container a `postStart` command. When the container starts, the command
  waits until Vault answers, then enters the key.
- The command runs only at a start. If you seal Vault by hand
  (`vault operator seal`), Vault stays sealed until the container starts again.
- If the Secret is not there, or the key is wrong, Vault stays sealed and the
  pod runs. Enter the key by hand, as before.

**NOTE:** Each account that can read Secrets in the namespace `vault` can read
the key. Give that right only to the administrators of the cluster.

## Make the Secret

The command asks for the key and does not show it.

```sh
read -rs -p 'Unseal key: ' key && printf %s "$key" |
  kubectl -n vault create secret generic vault-unseal-key --from-file=key=/dev/stdin
unset key
```

Vault reads the Secret at its next start. To see that it works, start the pod
again and look at the result:

```sh
kubectl -n vault delete pod vault-0
kubectl -n vault logs vault-0 -c vault | grep postStart
kubectl -n vault exec vault-0 -c vault -- vault status
```

**CAUTION:** The StatefulSet of Vault has the update strategy `OnDelete`. A
pod that starts again gets the image of the chart version that is in git at
that time, which can be a newer Vault than the one that runs. Before you
start the pod again after a new chart version, read the
[important changes](https://developer.hashicorp.com/vault/docs/updates/important-changes)
of Vault.

## Change the key

After `vault operator rekey`, make the Secret again with the new key:

```sh
kubectl -n vault delete secret vault-unseal-key
```

Then do the procedure "Make the Secret".

## Keep Vault sealed

1. Remove the Secret: `kubectl -n vault delete secret vault-unseal-key`.
2. Seal Vault: `vault operator seal`.

While the Secret is not there, Vault does not unseal by itself.

## If Vault stays sealed

1. Look for the line of the command:
   `kubectl -n vault logs vault-0 -c vault | grep postStart`.
   - **"did not accept the key"**: the key in the Secret is wrong. Make the
     Secret again.
   - **No line**: the Secret was not there when the container started, or
     Vault did not answer in two minutes.
2. Enter the key by hand:
   `kubectl -n vault exec -it vault-0 -c vault -- vault operator unseal`.

While Vault is sealed, the alert `ProbeTargetDown` fires for the target
`vault`, and External Secrets cannot read new values. The Secrets that are in
the cluster stay as they are.
