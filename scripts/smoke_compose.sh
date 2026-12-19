#!/bin/sh
# Starts the compose stack, waits until it is healthy, and checks it really works WITHOUT a language model (the situation on a CI runner
# or a laptop with no Ollama): the web proxy answers, the API is healthy, and a question returns sources and an honest "degraded" answer.
# Usage: sh scripts/smoke_compose.sh   (WEB_PORT / API_PORT override the ports; OLLAMA_BASE_URL is pointed at nothing on purpose)
set -e
for c in python3 python; do "$c" -c "" >/dev/null 2>&1 && PY=$c && break; done  # on Windows python3 can be a Store stub that does not run
[ -n "$PY" ] || { echo "no working python found"; exit 1; }
export API_PORT="${API_PORT:-8100}" WEB_PORT="${WEB_PORT:-3100}" OLLAMA_BASE_URL="http://127.0.0.1:9"
P=atlas-smoke
trap 'docker compose -p $P logs api --tail 40 || true; docker compose -p $P down -v >/dev/null 2>&1 || true' EXIT
docker compose -p $P up -d --build
health() { docker inspect -f '{{.State.Health.Status}}' "$(docker compose -p $P ps -q "$1")" 2>/dev/null; }
echo "waiting for the API and web to be healthy (first start downloads the retrieval models)..."
for i in $(seq 1 90); do
  [ "$(health api)" = healthy ] && [ "$(health web)" = healthy ] && break
  sleep 5
done
{ [ "$(health api)" = healthy ] && [ "$(health web)" = healthy ]; } || { echo "the stack never became healthy"; exit 1; }
curl -fsS "http://127.0.0.1:$WEB_PORT/" >/dev/null && echo "web: ok"
curl -fsS "http://127.0.0.1:$WEB_PORT/api/health" | $PY -c "import sys,json; d=json.load(sys.stdin); assert d['status'] in ('ok','degraded'), d; print('health through the web proxy:', d['status'], '| entries:', d['indexed_entries'])"
curl -fsS -m 120 -X POST "http://127.0.0.1:$WEB_PORT/api/ask" -H 'Content-Type: application/json' \
  -d '{"query":"How do I delete a container in Python with the Azure SDK?","user_id":"smoke","compare":false}' | $PY -c "
import sys, json
d = json.load(sys.stdin)
assert d['degraded'] is True and d['citations'], d
print('question through the stack: degraded answer with', len(d['citations']), 'cited sources:', d['citations'][0]['title'])"
curl -fsS "http://127.0.0.1:$API_PORT/livez" >/dev/null && curl -fsS "http://127.0.0.1:$API_PORT/readyz" >/dev/null && echo "livez and readyz: ok"
# the question above must be visible in the Prometheus series, and the no-model answer must count as degraded
curl -fsS "http://127.0.0.1:$API_PORT/metrics" | $PY -c "
import sys
t = sys.stdin.read()
need = ['atlas_requests_total{endpoint=\"/v1/ask\",status=\"200\"} 1.0', 'atlas_degraded_responses_total 1.0', 'atlas_upstream_up{source=\"redis\"} 1.0', 'atlas_upstream_up{source=\"qdrant\"} 1.0']
missing = [n for n in need if n not in t]
assert not missing, missing
print('metrics: the question was counted and degraded; redis and qdrant are up')"
echo "smoke test passed"
