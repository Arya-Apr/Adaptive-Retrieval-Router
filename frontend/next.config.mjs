const backend = process.env.ROUTER_API_URL || "http://127.0.0.1:8000";
export default {
  async rewrites() {
    return [
      {source: "/api/ask", destination: backend + "/v1/ask"},
      {source: "/api/search", destination: backend + "/v1/search"},
      {source: "/api/traces/:id", destination: backend + "/v1/traces/:id"},
      {source: "/api/health", destination: backend + "/health"},
    ];
  },
};
