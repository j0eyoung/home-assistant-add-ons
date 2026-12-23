# Debian rather than Alpine: the Claude Code CLI needs glibc.
FROM node:24-bookworm-slim
WORKDIR /app
# Pinned: an unpinned install stays in the build cache, so rebuilds would keep an old version
RUN npm install -g @anthropic-ai/claude-code@2.1.354 && npm cache clean --force
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build && npm prune --omit=dev
ENV PORT=8099
CMD ["sh", "-c", "node shared_secrets.mjs; exec node server/index.ts"]
