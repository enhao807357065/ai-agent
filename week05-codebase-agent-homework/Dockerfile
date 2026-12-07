# 单阶段镜像：运行时用 tsx 直接跑 TypeScript，而 tsx/typescript 属于 devDependencies，
# 所以不能 npm ci --omit=dev。先复制清单再复制源码，改代码不会让依赖层失效。
FROM node:22-bookworm-slim

WORKDIR /app

COPY package.json package-lock.json ./
# 构建机到 npm registry 偶发超时；重试拉长，避免一次抖动毁掉整层缓存。
# 同层清掉 npm 缓存：缓存只在构建期有用，留在镜像里是纯死重。
RUN npm ci --no-audit --no-fund --fetch-retries=5 --fetch-retry-mintimeout=2000 --fetch-retry-maxtimeout=120000 --fetch-timeout=600000 \
 && npm cache clean --force

# Agent 的 git_status 工具要真正调用 git；slim 镜像默认没有。
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# 用 COPY --chown 直接落成 node 属主，避免事后 chown -R /app 再复制一整层文件系统。
COPY --chown=node:node tsconfig.json ./
COPY --chown=node:node src ./src
COPY --chown=node:node config ./config
COPY --chown=node:node samples ./samples

# 命名卷首次挂载会继承这个目录的属主；非 root 用户才能写 SQLite 与产物。
RUN mkdir -p /app/data && chown node:node /app/data

USER node
EXPOSE 8080

CMD ["node", "--import", "tsx", "src/cli.ts", "--config", "config/platform.docker.yaml", "serve", "--host", "0.0.0.0", "--port", "8080"]
