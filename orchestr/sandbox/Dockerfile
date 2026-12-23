# The one CONDUIT sandbox. Two layers, separated by Linux users and a firewall:
#   agent layer  /agent  API, agents, model key. Can read /code and send it jobs.
#   code layer   /code   the scanned repository and its tests. Cannot read /agent, no internet.
# Build from the project root: docker build -f orchestr/sandbox/Dockerfile .
FROM --platform=$BUILDPLATFORM node:22-slim AS ui
WORKDIR /ui
COPY viewr/package.json viewr/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY viewr ./
RUN VITE_API_URL= npm run build

FROM node:22-slim AS node
# The installer runs this copy, never the one a scanned repository brings.
RUN npm install -g --no-audit --no-fund prebuild-install@7.1.3

FROM python:3.12-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends git iptables ca-certificates libstdc++6 procps \
 && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && useradd -r -u 1002 -M -s /usr/sbin/nologin code \
 && useradd -r -u 1003 -M -s /usr/sbin/nologin deps \
 && useradd -r -u 1004 -M -s /usr/sbin/nologin gate \
 && useradd -r -u 1001 -M -s /usr/sbin/nologin -G code,deps agent \
 && pip install --no-cache-dir pytest==9.1.1
COPY orchestr/requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/agent \
 && /opt/agent/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
 && chown -R root:agent /opt/agent && chmod 750 /opt/agent
COPY orchestr/app /agent/orchestr/app
COPY orchestr/coordination /agent/orchestr/coordination
COPY orchestr/inspection /agent/orchestr/inspection
COPY orchestr/repository_analysis /agent/orchestr/repository_analysis
COPY orchestr/fixtures /agent/orchestr/fixtures
COPY --from=ui /ui/dist /agent/ui
RUN mkdir -p /agent/data /agent/server-checks && chown agent:agent /agent/data \
 && chown root:agent /agent && chmod 750 /agent
COPY orchestr/sandbox/start.sh orchestr/sandbox/gate.py orchestr/sandbox/runner.py /sandbox/
CMD ["bash", "/sandbox/start.sh"]
