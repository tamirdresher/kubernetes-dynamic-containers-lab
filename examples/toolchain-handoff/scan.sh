set -eu
test "$(id -u)" = 1000
test ! -e /var/run/secrets/kubernetes.io/serviceaccount/token
gitleaks version
test "$(cat /workspace/build.marker)" = harmless-toolchain-fixture-v1
test "$(cat /workspace/browser.pass)" = "$(cat /workspace/build.marker)"
cd /workspace
sha256sum -c site.sha256
test -s browser.json
gitleaks dir /workspace --no-banner --redact --report-format json --report-path /results/gitleaks.json
test "$(tr -d '[:space:]' < /results/gitleaks.json)" = '[]'
echo SCANNER_READ_BUILD_AND_BROWSER_MARKERS
cat /workspace/site.sha256
printf '%s\n' "$(cat /results/gitleaks.json)"
echo GITLEAKS_DEFENSIVE_STATIC_SCAN_PASS
