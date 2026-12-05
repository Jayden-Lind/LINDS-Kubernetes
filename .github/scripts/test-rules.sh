#!/usr/bin/env bash
# Run the promtool unit tests of the alert rules. It needs yq and promtool.
#
#   .github/scripts/test-rules.sh
#
# promtool reads plain rule files, so each PrometheusRule is cut to its spec
# first. The tests name the rule files in /tmp.
set -euo pipefail
cd "$(dirname "$0")/../.."

spec() { # NAME FILE: the spec of a file that is one PrometheusRule
  yq '.spec' "$2" > "/tmp/$1.rules.yaml"
}
# The spec of the PrometheusRule in a file with more documents. The tests give
# the summary of each alert, not the description.
spec_of_rule() { # NAME FILE
  yq 'select(.kind == "PrometheusRule") | .spec | del(.groups[].rules[].annotations.description)' "$2" \
    > "/tmp/$1.rules.yaml"
}

spec hardware monitoring/hardware/rules.yaml
spec overview monitoring/overview/rules.yaml
spec probes monitoring/probes/rules.yaml
spec_of_rule alerts platform/base/monitoring/alerts.yaml
spec_of_rule proxmox-storage-health platform/base/monitoring/proxmox-storage-health.yaml
spec_of_rule router-metrics platform/base/monitoring/router-metrics.yaml

# The same alert name with two conditions is on purpose, so no lint for
# duplicate rules.
promtool check rules --lint=none /tmp/{hardware,overview,probes,alerts,proxmox-storage-health,router-metrics}.rules.yaml
git ls-files -z '*.test.yaml' | xargs -0 promtool test rules
