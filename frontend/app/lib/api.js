/** Thin API client: abortable, with a client-side timeout and bounded retries for idempotent reads only. */
export class ApiError extends Error {
  constructor(message, {status = 0, kind = "http"} = {}) { super(message); this.status = status; this.kind = kind; }
}

async function request(path, {method = "GET", body, signal, timeout = 150000} = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new DOMException("timeout", "TimeoutError")), timeout);
  const onAbort = () => controller.abort(signal.reason);
  signal?.addEventListener("abort", onAbort);
  try {
    const res = await fetch(path, {method, signal: controller.signal, headers: body ? {"Content-Type": "application/json"} : undefined,
      body: body ? JSON.stringify(body) : undefined});
    if (!res.ok) {
      const kind = res.status === 422 ? "invalid" : res.status >= 500 ? "server" : "http";
      throw new ApiError(kind === "invalid" ? "The question was rejected (2 to 2000 characters, please)." : `The router answered with HTTP ${res.status}.`, {status: res.status, kind});
    }
    return await res.json();
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if (signal?.aborted) throw new ApiError("Cancelled.", {kind: "cancelled"});
    if (e?.name === "TimeoutError" || controller.signal.aborted) throw new ApiError("The request took too long. The model may be loading; try again.", {kind: "timeout"});
    throw new ApiError("Could not reach the router API. Is the backend running?", {kind: "network"});
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }
}

async function withRetry(fn, tries = 2) {
  let last;
  for (let i = 0; i < tries; i++) {
    try { return await fn(); } catch (e) { last = e; if (!["network", "server"].includes(e.kind)) throw e; await new Promise((r) => setTimeout(r, 400 * (i + 1))); }
  }
  throw last;
}

export const api = {
  ask: (query, signal, providers, compare) => request("/api/ask", {method: "POST", body: {query, user_id: "web", ...(providers?.length ? {providers} : {}), ...(typeof compare === "boolean" ? {compare} : {})}, signal}),
  search: (query, signal) => request("/api/search", {method: "POST", body: {query, user_id: "web"}, signal}),
  health: (signal) => withRetry(() => request("/api/health", {signal, timeout: 5000})),
  metrics: (signal) => request("/api/metrics", {signal, timeout: 8000}),
  traces: (limit = 25, signal) => request(`/api/traces?limit=${limit}`, {signal, timeout: 8000}),
  trace: (id, signal) => request(`/api/traces/${id}`, {signal, timeout: 8000}),
};
