# Wisecow — AccuKnox DevOps Trainee Practical Assessment

**Account:** `PANYAMHEMANTH` · **Repo:** `PANYAMHEMANTH/wisecow` (public) · **Date:** 2026-12-31

This repository is the submission for the **Accuknox DevOps Trainee Practical Assessment 2024**. It containerises the [Wisecow](https://github.com/nyrahul/wisecow) "cow wisdom" web server, deploys it to Kubernetes with TLS, automates it with GitHub Actions CI/CD, and implements the Problem Statement 2 admin scripts.

> Source app: `nyrahul/wisecow` — `wisecow.sh` is included byte-identical under `wisecow.sh`; `LICENSE` (Apache 2.0) is retained from upstream.

---

## Assessment mapping

| Assessment requirement | Where it lives | Status |
|---|---|---|
| **PS1: Dockerfile** for the Wisecow image | `Dockerfile`, `.dockerignore` | ✅ |
| **PS1: K8s manifests** (Deployment + Service) | `k8s/deployment.yaml`, `k8s/service.yaml` | ✅ |
| **PS1: Expose as K8s Service** | `k8s/service.yaml` (ClusterIP) + `k8s/ingress.yaml` | ✅ |
| **PS1: CI/CD** — build & push image on commit | `.github/workflows/ci-cd.yml` (`build-test`, `publish`) | ✅ |
| **PS1 [challenge]: Continuous Deployment** | `.github/workflows/ci-cd.yml` (`deploy`, self-hosted runner → kind) | ✅ |
| **PS1 [challenge]: TLS** | `k8s/ingress.yaml` + `k8s/cert-manager/` (cert-manager CA issuer) | ✅ |
| **PS1: Public repo with all artifacts** | This repo (public) | ✅ |
| **PS2: two scripts (we deliver four)** | `scripts/*.py` + `scripts/tests/` | ✅ |

> The assessment's "Expected Artifacts" section says *private* repo, while its "Access Control" section says *public*. Per the explicit Access Control requirement, this repository is **public**.

---

## Architecture

```
Developer pushes to main
        │
        ▼
GitHub Actions (ubuntu-latest)
 ├─ build-test : docker build → container smoke test → kustomize lint → python unit tests
 └─ publish    : docker buildx push → ghcr.io/panyamhemanth/wisecow:{sha,latest}
        │  needs publish
        ▼
GitHub Actions (self-hosted runner on this host, labels: self-hosted,linux,kind)
 └─ deploy     : kubectl apply -k k8s/ → set image :sha → rollout status → HTTPS smoke
        │
        ▼
kind cluster "wisecow" (host ports 80/443 mapped)
 ├─ ingress-nginx            TLS termination
 ├─ cert-manager             self-signed root CA → CA ClusterIssuer → ingress cert
 └─ ns wisecow: Deployment(2) → Service:80 → Pod:4499 (wisecow.sh)
        ▲
        └─ https://wisecow.127.0.0.1.sslip.io  (sslip.io → 127.0.0.1, no /etc/hosts edit)
```

Registry: **GitHub Container Registry (GHCR)**, package set to **public** so the cluster can pull without `imagePullSecrets`.

---

## Repository layout

```
wisecow/
├── .dockerignore
├── .gitignore
├── .github/workflows/ci-cd.yml      # CI/CD pipeline (build-test → publish → deploy)
├── Dockerfile                       # Wisecow container image (non-root, port 4499)
├── LICENSE                          # Apache 2.0 (from upstream nyrahul/wisecow)
├── Makefile                         # build / run / test / cluster-up / deploy / evidence / clean
├── README.md                        # this file
├── wisecow.sh                       # upstream app source (unchanged)
├── kind/kind-config.yaml            # kind cluster: ports 80/443 → host
├── k8s/
│   ├── kustomization.yaml           # image tag transformer (latest → :sha by CI)
│   ├── namespace.yaml               # ns wisecow
│   ├── deployment.yaml              # 2 replicas, probes, limits, non-root, read-only FS
│   ├── service.yaml                 # ClusterIP :80 → :4499
│   ├── ingress.yaml                 # TLS ingress, host wisecow.127.0.0.1.sslip.io
│   └── cert-manager/
│       ├── selfsigned-issuer.yaml   # ClusterIssuer wisecow-selfsigned
│       ├── ca-certificate.yaml      # Certificate wisecow-ca (isCA) in ns cert-manager
│       └── ca-issuer.yaml           # ClusterIssuer wisecow-ca-issuer (signs wisecow-tls)
├── scripts/
│   ├── bootstrap-kind.sh            # kind + ingress-nginx + cert-manager + manifests
│   ├── evidence.sh                  # capture verification outputs → docs/evidence/
│   ├── system_health_monitor.py     # PS2 objective 1
│   ├── automated_backup.py          # PS2 objective 2
│   ├── log_analyzer.py              # PS2 objective 3
│   ├── app_health_checker.py        # PS2 objective 4
│   ├── samples/access.log           # sample nginx log for log_analyzer
│   └── tests/                       # 17 unit tests (stdlib only)
│       ├── test_log_analyzer.py
│       ├── test_app_health_checker.py
│       ├── test_system_health_monitor.py
│       └── test_automated_backup.py
└── docs/
    └── evidence/                    # captured verification outputs (generated)
```

---

## Problem 1 — Containerisation & Kubernetes deployment

### 1.1 Dockerfile

`Dockerfile` builds on `debian:bookworm-slim`, installs `fortune-mod`, `cowsay`, `netcat-openbsd`, `curl`, `ca-certificates`, adds `/usr/games` to `PATH` (Debian location of `cowsay`/`fortune`), copies `wisecow.sh`, runs as non-root UID/GID `10001`, exposes port `4499`, and includes a `HEALTHCHECK` that curls `http://127.0.0.1:4499/`. The root filesystem is read-only in Kubernetes with an `emptyDir` at `/tmp` for the `response` FIFO.

Build and run locally:

```bash
make build          # docker build -t ghcr.io/panyamhemanth/wisecow:local .
make run            # runs on http://127.0.0.1:14499/ and curls it
curl http://127.0.0.1:14499/   # → HTTP 200 + <pre>cowsay ...</pre>
```

### 1.2 Kubernetes manifests

`k8s/` is a kustomizable set:
- `namespace.yaml` — `wisecow`
- `deployment.yaml` — 2 replicas, readiness/liveness HTTP probes on `:4499`, resource requests/limits, `runAsNonRoot`, `readOnlyRootFilesystem`, `seccompProfile: RuntimeDefault`, capabilities dropped
- `service.yaml` — `ClusterIP` `wisecow:80` → targetPort `4499`
- `ingress.yaml` — `ingressClassName: nginx`, host `wisecow.127.0.0.1.sslip.io`, TLS via `wisecow-tls` secret, HTTP→HTTPS redirect

Apply:

```bash
kubectl apply -k k8s/
kubectl -n wisecow rollout status deployment/wisecow
```

### 1.3 TLS implementation (challenge goal)

TLS is terminated at the ingress-nginx controller using cert-manager:
1. `wisecow-selfsigned` ClusterIssuer (`selfSigned: {}`)
2. `wisecow-ca` Certificate (`isCA: true`) in `cert-manager` namespace → secret `wisecow-ca-key-pair`
3. `wisecow-ca-issuer` ClusterIssuer backed by that CA key pair
4. Ingress annotation `cert-manager.io/cluster-issuer: wisecow-ca-issuer` → cert-manager issues `wisecow-tls`

Verify:

```bash
kubectl -n cert-manager wait --for=condition=Ready certificate/wisecow-ca
kubectl -n wisecow wait --for=condition=Ready certificate/wisecow-tls
kubectl -n cert-manager get secret wisecow-ca-key-pair \
  -o jsonpath='{.data.tls\.crt}' | base64 -d > /tmp/wisecow-ca.crt
curl -fsS --cacert /tmp/wisecow-ca.crt https://wisecow.127.0.0.1.sslip.io/
curl -sI http://wisecow.127.0.0.1.sslip.io/   # → 308 redirect to https
```

### 1.4 CI/CD pipeline (`.github/workflows/ci-cd.yml`)

Three jobs, gated so the self-hosted runner is **only** used for pushes to `main` / `workflow_dispatch` (never `pull_request`):

1. **build-test** (`ubuntu-latest`) — build image (`load`), container smoke test (`curl` + assert `<pre>`), `kubectl kustomize k8s/`, Python unit tests
2. **publish** (`ubuntu-latest`, needs build-test) — `docker/login` to GHCR, buildx push `ghcr.io/panyamhemanth/wisecow:latest` + `:<sha>` + `:sha-<short>`, verify tags via registry API
3. **deploy** (`self-hosted,linux,kind`, needs publish) — apply k8s, `set image :sha`, rollout status, HTTPS smoke test with the CA cert

After the first publish, the GHCR package `wisecow` is set to **public** visibility so the cluster can pull without image pull secrets.

---

## Problem 2 — Admin scripts (all four objectives, Python stdlib)

Located in `scripts/`. Each is `#!/usr/bin/env python3`, takes `argparse` options, writes console + optional file/JSON output, and uses meaningful exit codes.

### `system_health_monitor.py` (objective 1)
CPU (`/proc/stat` delta), memory (`/proc/meminfo`), disk (`shutil.disk_usage`), process count (`/proc` scan). Alerts to console + log when thresholds exceeded.

```bash
python3 scripts/system_health_monitor.py \
  --cpu-threshold 80 --mem-threshold 80 --disk-threshold 80 \
  --process-threshold 400 --log-file system_health.log --once
```

### `automated_backup.py` (objective 2)
Tar+gzip a directory, SHA-256 sidecar, transfer to local path, `ssh://` / `user@host:/path` (rsync over SSH), or `s3://` (aws CLI), verify checksum, optional retention (`--keep`), success/failure report.

```bash
python3 scripts/automated_backup.py --source /etc --dest /var/backups/etc \
  --name etc-backup --keep 5 --report-file backup.log
```

### `log_analyzer.py` (objective 3)
Apache/Nginx common & combined log parser (plain + `.gz`). Reports 404 count, status distribution, top pages/IPs/user agents, bytes, time range.

```bash
python3 scripts/log_analyzer.py --log scripts/samples/access.log --top 10 --json
```

### `app_health_checker.py` (objective 4)
HTTP(S) GET with urllib; classifies UP/DOWN by status code (`--expected-status`, default 200-399), retries, optional `--ca-cert` for private CAs, `--insecure` opt-out.

```bash
python3 scripts/app_health_checker.py \
  --url https://wisecow.127.0.0.1.sslip.io/ --ca-cert /tmp/wisecow-ca.crt
```

Run the full test suite:

```bash
make test        # python3 -m unittest discover -s scripts/tests -v   (17 tests)
```

---

## Running the full assessment locally

### Prerequisites
Docker, kind, kubectl, helm are installed on this host (see plan). Ports 80 and 443 must be free.

### 1. Build the image
```bash
make build
```

### 2. Create the cluster and deploy (kind + ingress-nginx + cert-manager + app + TLS)
```bash
make cluster-up    # runs scripts/bootstrap-kind.sh
```
This waits for the ingress controller, cert-manager, the CA certificate, the Wisecow deployment, and the `wisecow-tls` certificate, then curls `https://wisecow.127.0.0.1.sslip.io/` with the CA cert.

### 3. CI/CD end-to-end
Push a commit to `main`:
```bash
git add -A && git commit -m "feat: ..." && git push
```
Watch the run:
```bash
gh run watch --repo PANYAMHEMANTH/wisecow
```
The `publish` job pushes `:<sha>` and `:latest` to GHCR; the `deploy` job (self-hosted runner on this host) rolls out the new SHA and smoke-tests HTTPS.

### 4. Gather evidence
```bash
make evidence    # scripts/evidence.sh → docs/evidence/
```

### 5. Cleanup
```bash
make clean       # kind delete cluster, remove test container
```

---

## Verification evidence

Captured in `docs/evidence/` (generated by `make evidence`):
- `docker-images.txt`, `docker-ps-a.txt`
- `wisecow-deploy.txt` (deploy/pods/svc/ingress)
- `wisecow-certs.txt` (cert-manager certificates/issuers)
- `tls-curl.txt` / `tls-redirect.txt` / `tls-cert-info.txt`
- `wisecow-ca.crt` (extracted CA cert)
- Action run summaries are linked from the GitHub Actions tab.

---

## Notes

- **Public repo:** chosen per the assessment's "Access Control" requirement (repository public), overriding the conflicting "private" line under Expected Artifacts.
- **Token:** a GitHub PAT was used only via `GH_TOKEN`/`secrets.GITHUB_TOKEN`; it is never committed. Rotate it after completing this task at github.com/settings/tokens.
- **Self-hosted runner:** installed on this host with labels `self-hosted,linux,kind` and a `KUBECONFIG` pointing at the local kind cluster; used exclusively by the `deploy` job on `main`.
- **Problem Statement 2:** the assessment asks for any two; all four are implemented for completeness.
- DNS `wisecow.127.0.0.1.sslip.io` resolves to `127.0.0.1`, so no `/etc/hosts` changes are required.
