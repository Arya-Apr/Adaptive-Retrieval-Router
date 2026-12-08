FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Next bakes its proxy rewrites into the build, so the backend address must be known here (compose passes the api service).
ARG ROUTER_API_URL=http://api:8000
ENV ROUTER_API_URL=$ROUTER_API_URL NEXT_TELEMETRY_DISABLED=1
RUN npm run build && npm prune --omit=dev

FROM node:22-alpine
WORKDIR /web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=build /web ./
EXPOSE 3000
CMD ["npx", "next", "start", "-p", "3000", "--hostname", "0.0.0.0"]
