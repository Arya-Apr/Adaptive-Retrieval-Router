#!/bin/sh
# Builds the images, creates a throwaway kind cluster, deploys k8s/base and the Prometheus overlay, and checks the result WITHOUT a language model:
# rollout completes, the web proxy and the API answer, a question gets an honest degraded answer with sources, /metrics counts it, and Prometheus
# discovers the API pod through its annotations. Needs docker, kind and kubectl. It uses its own cluster name and its own kubeconfig file, so it never
# touches your current kubectl context or any other cluster.
#   sh scripts/smoke_k8s.sh          (KEEP=1 leaves the cluster up; delete it with: kind delete cluster --name atlas-smoke)
set -e
for c in python3 python; do "$c" -c "" >/dev/null 2>&1 && PY=$c && break; done
[ -n "$PY" ] || { echo "no working python found"; exit 1; }
export KUBECONFIG="${TMPDIR:-/tmp}/atlas-smoke-kubeconfig"
NAME=atlas-smoke
K="kubectl -n atlas"
STAGE=start
stage() { echo "[$(date +%T)] $*"; }
cleanup() {
  status=$?
  if [ $status -ne 0 ]; then
    echo "---- FAILED (exit $status): cluster state ----"
    diag=$( { echo "stage: $STAGE"; $K get pods,pvc -o wide; $K get events --sort-by=.lastTimestamp | tail -15; $K describe pod -l app=api | tail -30; \
              $K logs deploy/api --tail 25 --all-containers; $K logs deploy/api --previous --tail 15 --all-containers; } 2>&1 | cut -c1-220 | tail -90 )
    echo "$diag"
    # GitHub shows ::error:: text as an annotation, which is readable through the API when the raw log is not
    [ -n "$GITHUB_ACTIONS" ] && echo "::error title=k8s smoke failed::$(printf '%s' "$diag" | sed -e 's/%/%25/g' | awk 'BEGIN{ORS="%0A"}{print}' | cut -c1-9000)"
  fi
  kill $PF1 $PF2 2>/dev/null || true
  [ -n "$KEEP" ] || kind delete cluster --name $NAME >/dev/null 2>&1 || true
  rm -f "$KUBECONFIG"
}
trap cleanup EXIT

STAGE=build; stage "building images"
docker build -q -t atlas-api:dev . >/dev/null
docker build -q -t atlas-web:dev frontend >/dev/null
STAGE=cluster; stage "creating the kind cluster"
kind create cluster --name $NAME --config k8s/kind-config.yaml --wait 120s
kind load docker-image atlas-api:dev atlas-web:dev --name $NAME
STAGE=deploy; stage "applying manifests"
kubectl apply -k k8s/base
kubectl kustomize --load-restrictor=LoadRestrictionsNone k8s/observability | kubectl apply -f -
STAGE=rollout-qdrant; stage "waiting for qdrant"
$K rollout status statefulset/qdrant --timeout=300s
STAGE=rollout-redis-prometheus; stage "waiting for redis and prometheus"
$K rollout status deploy/redis --timeout=300s
$K rollout status deploy/prometheus --timeout=300s
STAGE=rollout-api; stage "waiting for the api"
$K rollout status deploy/api --timeout=600s     # includes the first-time model download
STAGE=rollout-web; stage "waiting for web"
$K rollout status deploy/web --timeout=300s
echo "rollouts complete"

$K port-forward svc/web 3101:80 >/dev/null 2>&1 & PF1=$!
$K port-forward svc/prometheus 9191:9090 >/dev/null 2>&1 & PF2=$!
STAGE=checks; stage "checking"
sleep 5
curl -fsS http://127.0.0.1:3101/ >/dev/null && echo "web through the Service: ok"
curl -fsS http://127.0.0.1:3101/api/health | $PY -c "import sys,json; d=json.load(sys.stdin); assert d['status']=='ok', d; print('API through web -> api Service:', d['status'], '| entries:', d['indexed_entries'])"
curl -fsS -m 120 -X POST http://127.0.0.1:3101/api/ask -H 'Content-Type: application/json' \
  -d '{"query":"How do I delete a container in Python with the Azure SDK?","user_id":"smoke","compare":false}' | $PY -c "
import sys, json
d = json.load(sys.stdin)
assert d['degraded'] is True and d['citations'], d
print('question: degraded answer with', len(d['citations']), 'cited sources')"

# Prometheus finds the pod by annotation, scrapes it, and sees the question we just asked
for i in $(seq 1 30); do
  up=$(curl -fsS http://127.0.0.1:9191/api/v1/query --data-urlencode 'query=sum(atlas_requests_total{endpoint="/v1/ask"})' | $PY -c "import sys,json; r=json.load(sys.stdin)['data']['result']; print(r[0]['value'][1] if r else '')")
  [ -n "$up" ] && break
  sleep 5
done
[ -n "$up" ] || { echo "Prometheus never saw atlas_requests_total"; exit 1; }
echo "prometheus scraped the pod by annotation: /v1/ask requests seen = $up"
echo "k8s smoke test passed"
