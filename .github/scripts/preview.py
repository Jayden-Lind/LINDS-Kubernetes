#!/usr/bin/env python3
"""Show what a merge changes in the manifests that Argo CD applies.

    .github/scripts/preview.py BASE HEAD [BASE_NAME HEAD_NAME] > preview.md

BASE and HEAD are two checkouts of this repository: the default branch before
the merge, and the merge commit. The names are for the report. The script reads applications/ in both. For
each Application whose source is different, it renders the source in both
checkouts and compares the objects. It writes a Markdown report.

It compares manifests only. It does not read the cluster, so it does not show
a difference between the cluster and the default branch.

It needs python3 with PyYAML, kubectl and helm.
"""
import concurrent.futures
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

import yaml

MARKER = "<!-- linds-k8s-preview -->"
# Helm renders some templates only when the cluster has an API. Argo CD gives
# Helm the APIs of the cluster. These are the ones that the charts ask about.
KUBE_VERSION = os.environ.get("KUBE_VERSION", "1.37.0")
API_VERSIONS = ["monitoring.coreos.com/v1", "cert-manager.io/v1"]
# Labels that change on each object when a chart gets a new version.
VERSION_LABELS = {"helm.sh/chart", "app.kubernetes.io/version", "chart"}
WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet"}
# Argo CD deletes an object that leaves git. For these kinds that loses data.
HOLDS_DATA = {"PersistentVolumeClaim", "PersistentVolume", "Namespace", "CustomResourceDefinition"}
MAX_COMMENT = 60000   # GitHub accepts 65536 characters in a comment
MAX_DIFF_LINES = 60   # for one object


class Loader(yaml.SafeLoader):
    pass


Loader.add_multi_constructor("!", lambda loader, suffix, node: None)
Loader.add_constructor("tag:yaml.org,2002:value", lambda loader, node: loader.construct_scalar(node))


def load_all(text):
    docs = [d for d in yaml.load_all(text, Loader=Loader) if isinstance(d, dict) and d.get("kind")]
    # Argo CD does not apply the test hooks of a Helm chart.
    return [d for d in docs if "test" not in ((d.get("metadata") or {}).get("annotations") or {}).get("helm.sh/hook", "")]


def from_set(doc):
    """The Applications that an ApplicationSet makes. This knows what the files here
    use: list generators, and {{ .key }} in the template."""
    template = json.dumps(doc["spec"]["template"], default=str)
    for generator in doc["spec"]["generators"]:
        for element in generator["list"]["elements"]:
            text = re.sub(r"{{ *[.](\w+) *}}", lambda key: json.dumps(str(element[key[1]]))[1:-1], template)
            if "{{" in text:
                raise ValueError(f"{doc['metadata']['name']}: preview.py does not know this template")
            yield {"kind": "Application", **json.loads(text)}


def applications(tree):
    """The Applications that the root application reads: applications/*.yaml."""
    apps = {}
    folder = os.path.join(tree, "applications")
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or not name.endswith((".yaml", ".yml")):
            continue
        for doc in load_all(open(path, encoding="utf-8").read()):
            for app in from_set(doc) if doc["kind"] == "ApplicationSet" else [doc]:
                if app["kind"] == "Application":
                    apps[app["metadata"]["name"]] = app["spec"]
    return apps


def sources(spec):
    return spec.get("sources") or [spec["source"]]


def fingerprint(tree, spec, source):
    """A value that is the same in both checkouts if the source renders the same."""
    if source.get("chart"):
        return json.dumps([source, spec.get("destination", {}).get("namespace")], sort_keys=True, default=str)
    digest = hashlib.sha256()
    root = os.path.join(tree, source["path"])
    for folder, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(folder, name)
            digest.update(os.path.relpath(path, root).encode())
            digest.update(open(path, "rb").read())
    return digest.hexdigest()


def run(args, cwd):
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout).strip().splitlines()[-1][:300])
    return done.stdout


def render(tree, name, spec, source):
    """The objects that Argo CD makes from one source of an Application."""
    namespace = spec.get("destination", {}).get("namespace", "default")
    if source.get("chart"):
        helm = source.get("helm") or {}
        repo = source["repoURL"]
        args = ["helm", "template", helm.get("releaseName") or name]
        args += [source["chart"], "--repo", repo] if "://" in repo else [f"oci://{repo}/{source['chart']}"]
        args += ["--version", str(source["targetRevision"]), "--namespace", namespace, "--kube-version", KUBE_VERSION]
        for api in API_VERSIONS:
            args += ["--api-versions", api]
        args += ["--skip-crds"] if helm.get("skipCrds") else ["--include-crds"]
        with tempfile.TemporaryDirectory() as tmp:
            for i, values in enumerate((helm.get("values"), helm.get("valuesObject"))):
                if values:
                    path = os.path.join(tmp, f"values{i}.yaml")
                    open(path, "w").write(values if isinstance(values, str) else yaml.safe_dump(values))
                    args += ["-f", path]
            for p in helm.get("parameters") or []:
                args += ["--set-string" if p.get("forceString") else "--set", f"{p['name']}={p['value']}"]
            return load_all(run(args, tree))
    folder = source["path"]
    if os.path.exists(os.path.join(tree, folder, "kustomization.yaml")):
        return load_all(run(["kubectl", "kustomize", "--enable-helm", folder], tree))
    docs = []
    for file in sorted(os.listdir(os.path.join(tree, folder))):   # Argo CD does not read subfolders
        if file.endswith((".yaml", ".yml", ".json")):
            docs += load_all(open(os.path.join(tree, folder, file), encoding="utf-8").read())
    return docs


def key_of(obj):
    meta = obj.get("metadata") or {}
    group = obj.get("apiVersion", "").split("/")[0] if "/" in obj.get("apiVersion", "") else ""
    return (obj["kind"], group, meta.get("namespace") or "", meta.get("name") or "")


def title(key):
    kind, _, namespace, name = key
    return f"{kind} {namespace + '/' if namespace else ''}{name}"


def hide_secrets(obj):
    if obj.get("kind") == "Secret":
        for field in ("data", "stringData"):
            if isinstance(obj.get(field), dict):
                obj[field] = {k: "(hidden)" for k in obj[field]}
    return obj


def without_version_labels(value):
    if isinstance(value, dict):
        return {k: without_version_labels(v) for k, v in value.items()
                if not (k in VERSION_LABELS and isinstance(v, str))}
    if isinstance(value, list):
        return [without_version_labels(v) for v in value]
    return value


class Dumper(yaml.SafeDumper):
    pass


def _text(dumper, value):
    """A string with more than one line as a block, so that a diff shows its lines."""
    if "\n" in value:
        value = "\n".join(line.rstrip() for line in value.split("\n"))   # a block cannot have trailing spaces
        return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", value)


Dumper.add_representer(str, _text)


def dump(obj):
    return yaml.dump(obj, Dumper=Dumper, sort_keys=True, default_flow_style=False, width=10 ** 6)


def diff_of(old, new):
    """The difference of two objects, without the lines of the chart version labels."""
    old, new = without_version_labels(old), without_version_labels(new)
    lines = list(difflib.unified_diff(dump(old).splitlines(), dump(new).splitlines(), lineterm="", n=2))[2:]
    if len(lines) > MAX_DIFF_LINES:
        lines = lines[:MAX_DIFF_LINES] + [f"... {len(lines) - MAX_DIFF_LINES} more lines"]
    return "\n".join(lines)


def notes_for(key, old, new):
    """What a change of one object means."""
    kind, notes = key[0], []
    o, n = without_version_labels(old), without_version_labels(new)
    if kind in WORKLOADS and o.get("spec", {}).get("template") != n.get("spec", {}).get("template"):
        if n.get("spec", {}).get("updateStrategy", {}).get("type") == "OnDelete":
            notes.append("its pods get the change when they start again (update strategy `OnDelete`)")
        else:
            notes.append("its pods restart")
    fixed = {"StatefulSet": ("selector", "serviceName", "volumeClaimTemplates"), "Deployment": ("selector",),
             "DaemonSet": ("selector",), "PersistentVolumeClaim": ("storageClassName", "accessModes", "volumeName")}
    for field in fixed.get(kind, ()):
        if o.get("spec", {}).get(field) != n.get("spec", {}).get(field):
            notes.append(f"**Kubernetes does not accept a change of `spec.{field}`: the sync fails**")
    return notes


def compare(base, head):
    """Renders what is different and returns the report data."""
    apps_base, apps_head = applications(base), applications(head)
    jobs, result, problems = {}, {}, []
    for name in sorted(set(apps_base) | set(apps_head)):
        spec_b, spec_h = apps_base.get(name), apps_head.get(name)
        prints_b = [fingerprint(base, spec_b, s) for s in sources(spec_b)] if spec_b else []
        prints_h = [fingerprint(head, spec_h, s) for s in sources(spec_h)] if spec_h else []
        if prints_b == prints_h:
            continue
        for side, tree, spec, prints, other in (("base", base, spec_b, prints_b, prints_h),
                                                ("head", head, spec_h, prints_h, prints_b)):
            for source, mark in zip(sources(spec) if spec else [], prints):
                if mark not in other:   # a source that is the same on both sides renders the same
                    jobs[(name, side, mark)] = (tree, name, spec, source)
        result[name] = {"new": spec_b is None, "gone": spec_h is None, "base": {}, "head": {}}

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(render, *args): job for job, args in jobs.items()}
        for future in concurrent.futures.as_completed(futures):
            name, side, _ = futures[future]
            try:
                for obj in future.result():
                    result[name][side][key_of(obj)] = hide_secrets(obj)
            except Exception as error:   # the report says so; CI is the check that fails
                where = "this pull request" if side == "head" else "the default branch"
                problems.append(f"`{name}` does not render on {where}: {error}")
                result[name]["broken"] = True
    return apps_base, apps_head, result, problems


def report(base, head, base_name, head_name):
    apps_base, apps_head, result, problems = compare(base, head)

    # An object that leaves one Application and is in a different one is a move.
    added = {k: name for name, r in result.items() for k in r["head"] if k not in r["base"]}
    removed = {k: name for name, r in result.items() for k in r["base"] if k not in r["head"]}
    moved = {k: (removed[k], added[k]) for k in removed if k in added and removed[k] != added[k]}

    rows, details, warnings, restarts = [], [], [], []
    for name, r in sorted(result.items()):
        if r.get("broken"):
            rows.append(f"| `{name}` | cannot render | | | |")
            continue
        new = [k for k in r["head"] if k not in r["base"] and k not in moved]
        gone = [k for k in r["base"] if k not in r["head"] and k not in moved]
        arrived = [k for k in r["head"] if k not in r["base"] and k in moved]
        left = [k for k in r["base"] if k not in r["head"] and k in moved]
        changed, labels_only, body = [], 0, []
        for k in sorted(set(r["base"]) & set(r["head"])):
            old, cur = r["base"][k], r["head"][k]
            if old == cur:
                continue
            if without_version_labels(old) == without_version_labels(cur):
                labels_only += 1
                continue
            notes = notes_for(k, old, cur)
            restarts += [f"{title(k)} (`{name}`)"] if "its pods restart" in notes else []
            changed.append(k)
            body.append(f"**{title(k)}**{': ' + ', '.join(notes) if notes else ''}\n\n```diff\n{diff_of(old, cur)}\n```")
        for k in arrived:   # moved here: show a change of the content, if there is one
            old, cur = result[moved[k][0]]["base"][k], r["head"][k]
            if without_version_labels(old) != without_version_labels(cur):
                changed.append(k)
                body.append(f"**{title(k)}** (moved from `{moved[k][0]}`)\n\n```diff\n{diff_of(old, cur)}\n```")
        for k in sorted(gone):
            if k[0] in HOLDS_DATA or (k[0] == "StatefulSet" and r["base"][k].get("spec", {}).get("volumeClaimTemplates")):
                warnings.append(f"{title(k)} leaves `{name}`. Argo CD deletes it"
                                + (", and its data." if k[0] != "CustomResourceDefinition" else ", and each object of that kind."))
        state = "new Application" if r["new"] else "Application removed" if r["gone"] else ""
        if r["gone"]:
            warnings.append(f"The Application `{name}` leaves `applications/`. The root application removes the "
                            "Application, but its objects stay in the cluster: the Applications have no finalizer.")
        if not (new or gone or changed or arrived or left or labels_only or state):
            continue
        cells = [str(len(new)) if new else "", str(len(changed)) if changed else "", str(len(gone)) if gone else ""]
        extra = [state] if state else []
        if arrived:
            extra.append(f"{len(arrived)} moved here from " + ", ".join(sorted({f'`{moved[k][0]}`' for k in arrived})))
        if left:
            extra.append(f"{len(left)} move to " + ", ".join(sorted({f'`{moved[k][1]}`' for k in left})))
        if labels_only:
            extra.append(f"{labels_only} more change only the chart version label")
        rows.append(f"| `{name}` | {cells[0]} | {cells[1]} | {cells[2]} | {'; '.join(extra)} |")
        lists = []
        if new:
            lists.append("New: " + ", ".join(title(k) for k in sorted(new)[:40]) + (" ..." if len(new) > 40 else ""))
        if gone:
            lists.append("Removed: " + ", ".join(title(k) for k in sorted(gone)[:40]) + (" ..." if len(gone) > 40 else ""))
        if lists or body:
            details.append(f"<details><summary><code>{name}</code></summary>\n\n" + "\n\n".join(lists + body) + "\n\n</details>")

    out = [MARKER, f"**Merge preview:** what a merge of this pull request changes in the manifests that Argo CD applies. "
           f"Rendered on `{head_name}` and compared with `{base_name}`.", ""]
    if not rows and not problems:
        out += ["**A merge changes no manifest.**", ""]
    for problem in problems:
        out += [f"**WARNING:** {problem}", ""]
    for warning in warnings:
        out += [f"**WARNING:** {warning}", ""]
    if restarts:
        out += ["**Pods that restart:** " + ", ".join(sorted(restarts)) + ".", ""]
    if rows:
        out += ["| Application | New | Changed | Removed | Notes |", "| --- | --- | --- | --- | --- |"] + rows + [""]
    text = "\n".join(out)
    tail = ("The preview compares manifests. It does not read the cluster, and it does not show the values of "
            "Secrets. See `.github/scripts/preview.py`.")
    for block in details:
        if len(text) + len(block) + len(tail) + 200 > MAX_COMMENT:
            text += "\nThe other details do not fit in a comment. Run the script to see them.\n"
            break
        text += "\n" + block + "\n"
    return text + "\n" + tail + "\n"


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    base_name = sys.argv[3] if len(sys.argv) > 3 else "the default branch"
    head_name = sys.argv[4] if len(sys.argv) > 4 else "the merge commit"
    sys.stdout.write(report(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), base_name, head_name))
