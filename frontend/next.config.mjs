const backend = process.env.ROUTER_API_URL || "http://127.0.0.1:8000";
export default {
  // The default rewrite proxy gives up after 30 s and returns a 500 ("socket hang up") even though the backend would have answered.
  // /v1/ask can legitimately take longer on a cold model, so allow up to the backend's own 90 s deadline plus margin.
  experimental: {proxyTimeout: 120000},
  async rewrites() {
    return [
      {source: "/api/ask", destination: backend + "/v1/ask"},
      {source: "/api/search", destination: backend + "/v1/search"},
      {source: "/api/traces/:id", destination: backend + "/v1/traces/:id"},
      {source: "/api/health", destination: backend + "/health"},
      {source: "/api/metrics", destination: backend + "/v1/metrics"},
      {source: "/api/traces", destination: backend + "/v1/traces"},
    ];
  },
};
