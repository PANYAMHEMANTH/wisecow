#!/usr/bin/env bash
# Gather verification outputs into docs/evidence/ for the assessment submission.
set -euo pipefail

OUT="docs/evidence"
mkdir -p "$OUT"
TS="$(date +%Y%m%d-%H%M%S)"
HOST="wisecow.127.0.0.1.sslip.io"

run() {
  # run <name> <command...>
  local name="$1"; shift
  {
    echo "===== $name ====="
    echo "Command: $*"
    echo "Date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo
    "$@" 2>&1 || true
    echo
    echo "===== end $name ====="
  } > "$OUT/${TS}-${name}.txt"
}

run docker-images     docker images
run docker-ps-a       docker ps -a
run kubectl-nodes     kubectl get nodes -o wide 2>/dev/null || echo "no cluster context"
run wisecow-deploy    kubectl -n wisecow get deploy,pods,svc,ingress -o wide 2>/dev/null || true
run wisecow-certs     kubectl -n cert-manager get certificate,issuer,clusterissuer -o wide 2>/dev/null || true
run cluster-info      kubectl cluster-info 2>/dev/null || true

# TLS verification (requires kind cluster + CA cert extracted)
if kubectl -n cert-manager get secret wisecow-ca-key-pair >/dev/null 2>&1; then
  kubectl -n cert-manager get secret wisecow-ca-key-pair \
    -o jsonpath='{.data.tls\.crt}' | base64 -d > "$OUT/wisecow-ca.crt"
  run tls-curl        curl -fsS --cacert "$OUT/wisecow-ca.crt" "https://$HOST/"
  run tls-redirect    curl -sI "http://$HOST/" | grep -i ^location || true
  run tls-cert-info   echo | openssl s_client -connect "$HOST:443" -servername "$HOST" \
                        -CAfile "$OUT/wisecow-ca.crt" 2>/dev/null | openssl x509 -noout -subject -issuer -dates || true
else
  echo "CA secret not found; skipping TLS evidence" > "$OUT/${TS}-tls-skipped.txt"
fi

echo "Evidence written to $OUT/"
ls -1 "$OUT" | tail -20
