# Hosting Atlas on a cloud (not done yet, and untested)

Atlas is not deployed anywhere today. This is how it would be, written down so the trade-offs are not a surprise. **Nothing below has been run;
the commands are a starting point, not a verified recipe.**

## The hard part is the language model, not the web app

The API, web app, Redis and Qdrant are ordinary containers (`docker compose up --build` runs all four). The written answers need an LLM.
Atlas talks to an Ollama-compatible server (`OLLAMA_BASE_URL`). Without one it still serves retrieval and sources in a labelled degraded mode.
So there are three honest options:

1. **Host the app without a model** (cheapest). Anyone who opens the link gets sources and a "degraded" banner, not written answers. Fine for
   showing the interface and retrieval, misleading as a demo of the whole product. Say so on the page.
2. **Add a small CPU or GPU VM running Ollama** and point `OLLAMA_BASE_URL` at it. Qwen3 8B-class models are slow on CPU (tens of seconds
   per answer) and need a GPU VM to feel responsive, which costs real money while it runs. Switch it off when not demoing.
3. **Swap the model client for a hosted API.** `agents/llm.py` is the only place that calls the model; this is a code change, not configuration.

## Where the containers would run

- **Azure Container Apps** (fits the Azure-centred project): build and push the two images to Azure Container Registry, create one environment, one
  app per image (`api` internal, `web` with external ingress and `ROUTER_API_URL` pointing at the api app's internal address; the web image
  bakes that address in at build time, so pass `--build-arg ROUTER_API_URL=...`), Azure Cache for Redis or a Redis container, and Qdrant as a container
  with a mounted volume (or leave `QDRANT_URL` empty: the API then uses embedded local mode, which is simplest).
- **AWS** equivalent: ECR plus App Runner or ECS Fargate, ElastiCache for Redis.
- The API downloads about 150 MB of retrieval models on first start; give it a persistent volume for `HF_HOME` or accept a slow cold start.

Before exposing it publicly: put a request limit in front (anyone can otherwise spend your model time), keep `secrets/` and `.env` out of the images
(the `.dockerignore` files already exclude them), and check the cost page of the provider for the exact services you pick. Free tiers change.
