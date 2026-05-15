#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# setup.sh — Create a Kind cluster and deploy Apache Airflow 3 with
#            KubernetesExecutor + shared hostPath volume for DAGs,
#            plus a self-hosted GitLab Runner that deploys DAG files
#            from CI pipelines directly to the shared Airflow volume.
#
# DAG flow:
#   GitLab CI pipeline (feature branch)
#     └─ deploy-dag stage → self-hosted runner inside Kind
#          └─ copies dags/<dag_id>.py to /airflow-dags/ (PVC)
#               └─ Airflow scheduler picks up in ≤5 s → run triggered
#
# Prerequisites (auto-installed if missing on macOS via Homebrew):
#   kind, kubectl, helm
#
# Required env vars:
#   GITLAB_RUNNER_TOKEN   runner authentication token from GitLab project
#                         Settings → CI/CD → Runners → New project runner
#
# Optional env vars:
#   AIRFLOW_NAMESPACE   default: airflow
#   AIRFLOW_RELEASE     default: airflow
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

AIRFLOW_NAMESPACE="${AIRFLOW_NAMESPACE:-airflow}"
AIRFLOW_RELEASE="${AIRFLOW_RELEASE:-airflow}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DAGS_HOST_PATH="$(cd "$SCRIPT_DIR/../airflow-dags" 2>/dev/null && pwd || { mkdir -p "$SCRIPT_DIR/../airflow-dags" && cd "$SCRIPT_DIR/../airflow-dags" && pwd; })"

if [[ -z "${GITLAB_RUNNER_TOKEN:-}" ]]; then
  echo "ERROR: GITLAB_RUNNER_TOKEN is not set."
  echo "  Get it from: GitLab project → Settings → CI/CD → Runners → New project runner"
  echo "  Then re-run: GITLAB_RUNNER_TOKEN=glrt-... bash setup.sh"
  exit 1
fi

# ── Install missing tools (macOS) ─────────────────────────────────────────────
install_if_missing() {
  local cmd=$1 brew_pkg=${2:-$1}
  if ! command -v "$cmd" &>/dev/null; then
    echo "→ Installing $cmd via Homebrew…"
    brew install "$brew_pkg"
  else
    echo "✓ $cmd already installed"
  fi
}

install_if_missing kind
install_if_missing kubectl
install_if_missing helm

# ── Ensure shared DAGs directory exists on host ───────────────────────────────
mkdir -p "$DAGS_HOST_PATH"
echo "✓ DAGs host directory: $DAGS_HOST_PATH"

# ── Create Kind cluster (idempotent) ─────────────────────────────────────────
if kind get clusters 2>/dev/null | grep -q "^airflow-cluster$"; then
  echo "✓ Kind cluster 'airflow-cluster' already exists"
else
  echo "→ Creating Kind cluster with shared DAGs volume…"
  kind create cluster --config "$SCRIPT_DIR/cluster.yaml"
fi

kubectl cluster-info --context kind-airflow-cluster

# ── Create namespace ──────────────────────────────────────────────────────────
kubectl create namespace "$AIRFLOW_NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -

# ── Deploy PostgreSQL for Airflow metadata DB ─────────────────────────────────
echo "→ Deploying Airflow PostgreSQL…"
kubectl apply -f "$SCRIPT_DIR/postgres.yaml"
echo "→ Waiting for Airflow PostgreSQL to be ready…"
kubectl rollout status deployment/airflow-postgres \
  --namespace "$AIRFLOW_NAMESPACE" --timeout=2m

# ── Create PersistentVolume and PVC for shared DAGs ──────────────────────────
echo "→ Creating shared DAGs PersistentVolume and PVC…"
kubectl apply -f "$SCRIPT_DIR/airflow-dags-pv.yaml"

# ── Add Helm repos ────────────────────────────────────────────────────────────
helm repo add apache-airflow https://airflow.apache.org
helm repo add gitlab https://charts.gitlab.io
helm repo update

# ── Install / upgrade Airflow 3 ───────────────────────────────────────────────
echo "→ Deploying Apache Airflow 3 (chart 1.18.0 / Airflow 3.0.2) — may take 5 minutes…"
helm upgrade --install "$AIRFLOW_RELEASE" apache-airflow/airflow \
  --namespace "$AIRFLOW_NAMESPACE" \
  --version 1.18.0 \
  --values "$SCRIPT_DIR/airflow-values.yaml" \
  --timeout 10m \
  --wait

# ── Run DB migrations ─────────────────────────────────────────────────────────
echo "→ Running Airflow DB migrations…"
kubectl run airflow-db-init \
  --image=apache/airflow:3.0.2 \
  --namespace="$AIRFLOW_NAMESPACE" \
  --restart=Never \
  --env="AIRFLOW__DATABASE__SQL_ALCHEMY_CONN=postgresql+psycopg2://airflow:airflow@airflow-postgres:5432/airflow" \
  --command -- airflow db migrate || true
echo "→ Waiting for DB migration pod to complete…"
kubectl wait pod/airflow-db-init \
  --namespace="$AIRFLOW_NAMESPACE" \
  --for=condition=Ready --timeout=60s 2>/dev/null || true
sleep 15

# ── Wait for API server to be ready (Airflow 3 renamed webserver → api-server) ─
echo "→ Waiting for Airflow API server pod…"
kubectl rollout status deployment/"$AIRFLOW_RELEASE"-api-server \
  --namespace "$AIRFLOW_NAMESPACE" --timeout=5m

# ── Install GitLab Runner (self-hosted, Kubernetes executor) ─────────────────
echo "→ Deploying GitLab Runner with airflow-dags-pvc mount…"
helm upgrade --install gitlab-runner gitlab/gitlab-runner \
  --namespace "$AIRFLOW_NAMESPACE" \
  --values "$SCRIPT_DIR/gitlab-runner-values.yaml" \
  --set runnerToken="$GITLAB_RUNNER_TOKEN" \
  --wait

# ── Create Airflow SSH connection for dummy-vm ────────────────────────────────
# The dummy-vm Docker container runs on the host at port 2222.
# Airflow operators (SSHOperator) use this connection to execute commands.
AIRFLOW_API="http://localhost:30007/api/v2"
AIRFLOW_CREDS="admin:admin"

echo "→ Creating Airflow SSH connection for dummy-vm…"
# Delete if it exists (idempotent)
curl -s -o /dev/null -X DELETE \
  -u "$AIRFLOW_CREDS" \
  "$AIRFLOW_API/connections/dummy_vm_ssh" || true

# Create the connection
curl -s -o /dev/null -X POST \
  -u "$AIRFLOW_CREDS" \
  -H "Content-Type: application/json" \
  "$AIRFLOW_API/connections" \
  -d '{
    "connection_id": "dummy_vm_ssh",
    "conn_type": "ssh",
    "host": "host.docker.internal",
    "login": "airflow",
    "password": "airflow",
    "port": 2222,
    "description": "SSH connection to the dummy-vm Docker container for testing Airflow operators"
  }' && echo "✓ Airflow SSH connection 'dummy_vm_ssh' created (host.docker.internal:2222)"

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "✅  Airflow 3 + GitLab Runner are ready!"
echo ""
echo "  Webserver UI : http://localhost:30007  (admin / admin)"
echo "  REST API base: http://localhost:30007/api/v2"
echo "  DAGs directory: $DAGS_HOST_PATH"
echo "    (CI deploy-dag stage writes here → Airflow picks up within ~5 s)"
echo ""
echo "  Runner tag: airflow-deploy  (used by deploy-dag CI stage)"
echo ""
echo "  Dummy VM SSH: host.docker.internal:2222 (user: airflow / pass: airflow)"
echo "    Airflow connection ID: dummy_vm_ssh"
echo "    Start with: docker compose -f infrastructure/docker-compose.yml up dummy-vm"
echo ""
echo "  docker-compose environment:"
echo "    AIRFLOW_URL=http://host.docker.internal:30007"
echo "    AIRFLOW_USERNAME=admin"
echo "    AIRFLOW_PASSWORD=admin"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
