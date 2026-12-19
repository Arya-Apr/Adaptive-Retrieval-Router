"""Incident drill against the local compose stack: break things on purpose and record what Atlas and the alerts actually do.

  python scripts/drill.py                      # all three, about 30 minutes, needs Docker and (for a meaningful latency phase) Ollama
  python scripts/drill.py --phases redis       # or: redis, gcp, load
  python scripts/drill.py --keep               # leave the stack running afterwards

Phases (each starts from a healthy stack and puts it back):
  redis  stop Redis                       -> expect: requests still answered, atlas_upstream_up{source="redis"}=0, AtlasUpstreamDown after 5 min
  gcp    make cloud.google.com unreachable -> expect: Google questions degrade, atlas_upstream_up{source="gcp"}=0, AtlasUpstreamDown after 5 min
  load   overload with loadtest/run.py     -> report what the latency, in-flight and degraded series do, and whether any alert fires
Nothing is assumed: every line is printed with a timestamp as it happens, and the end-of-run summary only states what was observed.
Questions are made unique per call, because identical questions are served from the cache and would test nothing.
"""
import argparse
import itertools
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE_FILES = ["-f", "docker-compose.yml"]
BLOCK_FILES = [*BASE_FILES, "-f", "ops/drill/block-gcp.yml"]
counter = itertools.count(1)
events: list[str] = []


def say(msg: str) -> None:
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    events.append(line)
    print(line, flush=True)


class Stack:
    def __init__(self, project: str, api: str, prom: str):
        self.project, self.api, self.prom = project, api, prom

    def compose(self, *args: str, files=BASE_FILES) -> subprocess.CompletedProcess:
        cmd = ["docker", "compose", "-p", self.project, *files, "--profile", "observability", *args]
        # the published ports must match the URLs this script talks to; 3100 for the web app keeps clear of a dev server on 3000
        env = {**os.environ, "API_PORT": self.api.rsplit(":", 1)[1], "WEB_PORT": "3100"}
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env)

    def wait_healthy(self, timeout=420) -> None:
        end = time.time() + timeout
        while time.time() < end:
            out = self.compose("ps", "--format", "{{.Service}}={{.Health}}").stdout.split()
            if len(out) >= 6 and all(x.endswith("=healthy") for x in out):
                return
            time.sleep(5)
        raise SystemExit("stack never became healthy: " + self.compose("ps").stdout)

    def metric(self, name: str, **labels) -> float | None:
        for line in httpx.get(f"{self.api}/metrics", timeout=10).text.splitlines():
            if line.startswith(name + "{") or line.startswith(name + " "):
                if all(f'{k}="{v}"' in line for k, v in labels.items()):
                    return float(line.rsplit(" ", 1)[1])
        return None

    def alerts(self) -> dict[str, str]:
        data = httpx.get(f"{self.prom}/api/v1/alerts", timeout=10).json()["data"]["alerts"]
        return {a["labels"]["alertname"] + (f"[{a['labels']['source']}]" if "source" in a["labels"] else ""): a["state"] for a in data}

    def ask(self, question: str, timeout=150) -> dict:
        n = next(counter)
        t = time.time()
        try:
            r = httpx.post(f"{self.api}/v1/ask", json={"query": f"{question} (drill {n}-{int(t)})", "user_id": "drill"}, timeout=timeout)
            body = r.json() if r.status_code == 200 else {}
            return dict(status=r.status_code, seconds=round(time.time() - t, 1), degraded=body.get("degraded"), searched=body.get("searched") or body.get("providers"),
                        warnings=(body.get("warnings") or [])[:2], answered=bool(body.get("answer")))
        except Exception as exc:
            return dict(status=f"{type(exc).__name__}", seconds=round(time.time() - t, 1), degraded=None, warnings=[], answered=False)


def watch(stack: Stack, label: str, want_alert: str, until: float, traffic=None, every=20) -> float | None:
    """Poll until `want_alert` is firing or the deadline passes. Returns seconds taken, or None. Prints each change."""
    start, last = time.time(), None
    while time.time() < until:
        if traffic:
            say(f"  traffic: {traffic()}")
        state = {k: v for k, v in stack.alerts().items()}
        snapshot = json.dumps(state, sort_keys=True)
        if snapshot != last:
            say(f"  alerts now: {state or 'none'}")
            last = snapshot
        if state.get(want_alert) == "firing":
            return time.time() - start
        time.sleep(every)
    return None


def phase_redis(stack: Stack, results: dict) -> None:
    say("== PHASE redis: stop Redis")
    say(f"baseline: redis up={stack.metric('atlas_upstream_up', source='redis')}, alerts={stack.alerts() or 'none'}")
    stack.compose("stop", "redis")
    say("redis stopped")
    traffic = lambda: str(stack.ask("How do I list blobs in a container with the Azure Python SDK"))
    fired = watch(stack, "redis", "AtlasUpstreamDown[redis]", time.time() + 9 * 60, traffic, every=45)
    say(f"redis up gauge={stack.metric('atlas_upstream_up', source='redis')}; AtlasUpstreamDown[redis] fired after {fired and round(fired)} s")
    after = stack.ask("What is a blob lease in Azure Storage")
    say(f"a question while Redis is down: {after}")
    stack.compose("start", "redis")
    say("redis started again")
    resolved = None
    t = time.time()
    while time.time() - t < 240:
        if stack.alerts().get("AtlasUpstreamDown[redis]") != "firing":
            resolved = time.time() - t
            break
        time.sleep(15)
    say(f"alert resolved after {resolved and round(resolved)} s; redis up={stack.metric('atlas_upstream_up', source='redis')}")
    results["redis"] = dict(alert_fired_after_s=fired and round(fired), question_while_down=after, resolved_after_s=resolved and round(resolved))


def phase_gcp(stack: Stack, results: dict) -> None:
    say("== PHASE gcp: make cloud.google.com unreachable (api container recreated with a dead proxy for that host only)")
    r = stack.compose("up", "-d", "--no-deps", "api", files=BLOCK_FILES)
    say(f"api recreated (exit {r.returncode})")
    stack.wait_healthy()
    traffic = lambda: str(stack.ask("How do I create a Cloud Storage bucket with gsutil on Google Cloud"))
    fired = watch(stack, "gcp", "AtlasUpstreamDown[gcp]", time.time() + 9 * 60, traffic, every=30)
    say(f"gcp up gauge={stack.metric('atlas_upstream_up', source='gcp')}, errors={stack.metric('atlas_upstream_errors_total', source='gcp')}; fired after {fired and round(fired)} s")
    other = stack.ask("How do I list blobs in a container with the Azure Python SDK")
    say(f"an Azure question while Google is blocked: {other}")
    say(f"azure up={stack.metric('atlas_upstream_up', source='azure')}, aws up={stack.metric('atlas_upstream_up', source='aws')}")
    r = stack.compose("up", "-d", "--no-deps", "api", files=BASE_FILES)
    stack.wait_healthy()
    say("api recreated without the block")
    recovered = None
    t = time.time()
    while time.time() - t < 240:
        stack.ask("How do I create a Cloud Storage bucket with gsutil on Google Cloud")
        if stack.metric("atlas_upstream_up", source="gcp") == 1.0 and stack.alerts().get("AtlasUpstreamDown[gcp]") != "firing":
            recovered = time.time() - t
            break
        time.sleep(15)
    say(f"recovered after {recovered and round(recovered)} s")
    results["gcp"] = dict(alert_fired_after_s=fired and round(fired), azure_question_while_blocked=other, recovered_after_s=recovered and round(recovered))


def phase_load(stack: Stack, results: dict, ask_n: int) -> None:
    say(f"== PHASE load: loadtest/run.py --ask-n {ask_n} against the stack")
    peak = {"in_flight": 0.0}
    out = ROOT / ".arr" / "drill-load.json"
    proc = subprocess.Popen([sys.executable, "loadtest/run.py", "--base", stack.api, "--out", str(out), "--ask-n", str(ask_n)], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    seen = set()
    while proc.poll() is None:
        peak["in_flight"] = max(peak["in_flight"], stack.metric("atlas_in_flight_requests") or 0)
        state = stack.alerts()
        for k, v in state.items():
            if (k, v) not in seen:
                seen.add((k, v))
                say(f"  alert {k} -> {v}")
        time.sleep(10)
    tail = proc.stdout.read().strip().splitlines()
    say("load test finished: " + " | ".join(l[:110] for l in tail if l.startswith("ask-") or l.startswith("search")))
    say(f"peak in-flight requests seen: {peak['in_flight']}; alerts at the end: {stack.alerts() or 'none'}")
    results["load"] = dict(peak_in_flight=peak["in_flight"], alerts_seen=sorted(f"{k}:{v}" for k, v in seen))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phases", default="redis,gcp,load")
    ap.add_argument("--project", default="atlas-drill")
    ap.add_argument("--api", default="http://127.0.0.1:8100")
    ap.add_argument("--prom", default="http://127.0.0.1:9090")
    ap.add_argument("--ask-n", type=int, default=24)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--out", default=str(ROOT / ".arr" / "drill-result.json"))
    a = ap.parse_args()
    stack = Stack(a.project, a.api, a.prom)
    say("starting the stack (API_PORT 8100, Prometheus 9090, Grafana 3001)")
    env_check = stack.compose("up", "-d", "--build")
    if env_check.returncode:
        raise SystemExit(env_check.stderr)
    stack.wait_healthy()
    say("stack healthy")
    results: dict = {}
    try:
        for name in a.phases.split(","):
            {"redis": phase_redis, "gcp": phase_gcp, "load": lambda s, r: phase_load(s, r, a.ask_n)}[name.strip()](stack, results)
    finally:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"results": results, "log": events}, indent=1))
        say(f"wrote {a.out}")
        if not a.keep:
            stack.compose("down", "-v")
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
