#!/usr/bin/env bash
# Make each generated file again and fail if one is not up to date.
#
#   .github/scripts/check-generated.sh
#
# The generators need Python 3 only. To make the files again after a change
# to a generator, run this script and commit the result.
set -euo pipefail
cd "$(dirname "$0")/../.."

generated=(
  monitoring/hardware/dashboard.yaml
  monitoring/ingress/dashboard.yaml
  monitoring/overview/backups-dashboard.yaml
  monitoring/overview/overview-dashboard.yaml
  monitoring/probes/scrape-configs.yaml
  monitoring/probes/dashboard.yaml
  monitoring/security/security-access-dashboard.yaml
  monitoring/security/security-commands-dashboard.yaml
  monitoring/security/security-overview-dashboard.yaml
  monitoring/core/dns-blocking-dashboard.yaml
  monitoring/core/suricata-dashboard.yaml
)

python3 monitoring/hardware/dashboard.py > monitoring/hardware/dashboard.yaml
python3 monitoring/ingress/dashboard.py > monitoring/ingress/dashboard.yaml
python3 monitoring/overview/dashboards.py > /dev/null
python3 monitoring/probes/targets.py > monitoring/probes/scrape-configs.yaml
python3 monitoring/probes/dashboard.py > monitoring/probes/dashboard.yaml
python3 monitoring/security/dashboards.py > /dev/null
python3 monitoring/core/dns-blocking-dashboard.py > monitoring/core/dns-blocking-dashboard.yaml
python3 monitoring/core/suricata-dashboard.py > monitoring/core/suricata-dashboard.yaml

if ! git diff --quiet -- "${generated[@]}"; then
  echo "These files are not up to date with their generator:"
  git diff --stat -- "${generated[@]}"
  exit 1
fi
echo "All generated files are up to date."
