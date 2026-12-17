# Node side of the backend: migrations, demo seed and the hearing-reminder
# worker. Build from the backend root:
#   docker build -f infra/node.Dockerfile .
FROM node:24-alpine

RUN apk add --no-cache socat openssl
WORKDIR /srv

# Workspace manifests first, so code edits do not reinstall packages.
COPY package.json package-lock.json ./
COPY apps/identity/package.json apps/identity/
COPY packages/core/package.json packages/core/
RUN npm ci --no-audit --no-fund

COPY apps/identity apps/identity
COPY packages/core packages/core
COPY infra/loopback-relay.sh /usr/local/bin/loopback-relay
RUN sed -i 's/\r$//' /usr/local/bin/loopback-relay && chmod +x /usr/local/bin/loopback-relay

USER node
ENTRYPOINT ["loopback-relay"]
CMD ["npm", "run", "worker:reminders", "-w", "apps/identity"]
