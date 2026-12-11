#!/usr/bin/env bash
# The standards trace: OWASP, NIST AI RMF, ISO 42001 and EU AI Act ids, each
# followed through the AAC obligations to FNOL's own tests and their result.
#
#   scripts/standards_trace.sh            # run the tests, then trace
#   scripts/standards_trace.sh --no-tests # trace the last JUnit file
#
# Needs the sibling checkout ../ai-assurance-catalog (npm install done).
# Output (git-ignored): reports/trace/{junit.xml,coverage.json,STANDARDS-TRACE.md,trace.json}
set -euo pipefail
cd "$(dirname "$0")/.."
AAC=../ai-assurance-catalog
mkdir -p reports/trace
if [[ "${1:-}" != "--no-tests" ]]; then
  # A test that waits forever becomes an error after 60 s, so it shows in the
  # trace as a check that did not pass, never as a hang (needs pytest-timeout).
  .venv/bin/python -m pytest -q -p no:cacheprovider --timeout=60 \
    --junitxml=reports/trace/junit.xml || true
fi
sha=$(git rev-parse --short HEAD)$(git diff --quiet || echo "-dirty")
sed -e "s/^  version: .*/  version: ${sha}/" -e 's#path: ../reports/trace/junit.xml#path: junit.xml#' \
  assurance/aac.config.yaml > reports/trace/aac.config.yaml
node "$AAC/tools/build-report.js" reports/trace/aac.config.yaml -o coverage.json
node "$AAC/tools/trace.js" reports/trace/coverage.json -o reports/trace/STANDARDS-TRACE.md --json reports/trace/trace.json
sed -n '1,/^## /p' reports/trace/STANDARDS-TRACE.md | sed '$d'
