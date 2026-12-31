#!/usr/bin/env bash
# Bootstrap a local kind cluster for the Wisecow assessment:
#   kind cluster -> ingress-nginx -> cert-manager -> CA issuer -> app manifests
set -euo pipefail

KIND_CONFIG="kind/kind-config.yaml"
CLUSTER_NAME="wisecow"
INGRESS_NGINX_TAG="controller-v1.12.3"
CERT_MANAGER_TAG="v1.15.2"
HOST="wisecow.127.0.0.1.sslip.io"

log() { echo "[bootstrap] $*"; }

command -v kind >/dev/null || { echo "kind not found in PATH"; exit 1; }
command -v kubectl >/dev/null || { echo "kubectl not found in PATH"; exit 1; }
command -v helm >/dev/null || { echo "helm not found in PATH"; exit 1; }
command -v curl >/dev/null || { echo "curl not found in PATH"; exit 1; }

log "1/6 Ensuring kind cluster '$CLUSTER_NAME' exists"
if kind get clusters | grep -qx "$CLUSTER_NAME"; then
  log "cluster '$CLUSTER_NAME' already exists"
else
  kind create cluster --name "$CLUSTER_NAME" --config "$KIND_CONFIG"
fi
kubectl cluster-info --context "kind-$CLUSTER_NAME" >/dev/null

log "2/6 Installing ingress-nginx (tag $INGRESS_NGINX_TAG)"
INGRESS_URL="https://kind.sigs.k8s.io/examples/ingress/$INGRESS_NGINX_TAG/deploy.yaml"
kubectl apply -f "$INGRESS_URL"
kubectl -n ingress-nginx rollout status deployment/ingress-nginx-controller --timeout=180s
# Ensure the ingress class exists before applying the app ingress
kubectl get ingressclass nginx >/dev/null

log "3/6 Installing cert-manager (tag $CERT_MANAGER_TAG)"
helm repo add jetstack https://charts.jetstack.io --force-update >/dev/null 2>&1 || true
helm repo update >/dev/null 2>&1 || true
helm upgrade --install cert-manager jetstack/cert-manager \
  --namespace cert-manager \
  --create-namespace \
  --version "${CERT_MANAGER_TAG#v}" \
  --set installCRDs=true \
  --wait --timeout=300s

log "4/6 Creating self-signed ClusterIssuer + CA certificate"
kubectl apply -f k8s/cert-manager/selfsigned-issuer.yaml
kubectl apply -f k8s/cert-manager/ca-certificate.yaml
log "Waiting for CA certificate to become Ready..."
kubectl -n cert-manager wait --for=condition=Ready certificate/wisecow-ca --timeout=120s
kubectl -n cert-manager get secret wisecow-ca-key-pair >/dev/null

log "5/6 Creating CA ClusterIssuer (depends on wisecow-ca-key-pair secret)"
kubectl apply -f k8s/cert-manager/ca-issuer.yaml

log "6/6 Applying Wisecow application manifests"
kubectl apply -k k8s/
kubectl -n wisecow rollout status deployment/wisecow --timeout=180s
kubectl -n wisecow wait --for=condition=Ready certificate/wisecow-tls --timeout=120s || true

log "Extracting CA certificate to /tmp/wisecow-ca.crt"
kubectl -n cert-manager get secret wisecow-ca-key-pair \
  -o jsonpath='{.data.tls\.crt}' | base64 -d > /tmp/wisecow-ca.crt

log "Verifying HTTPS on https://$HOST/"
for i in $(seq 1 15); do
  if curl -fsS --cacert /tmp/wisecow-ca.crt "https://$HOST/" >/dev/null 2>&1; then
    log "Wisecow reachable over HTTPS"
    exit 0
  fi
  sleep 2
done
log "WARNING: Wisecow not reachable over HTTPS yet (may still be provisioning cert)"
kubectl -n wisecow get all,ingress,certificate -o wide || true
kubectl -n cert-manager get certificate wisecow-ca,wisecow-tls -o wide || true
