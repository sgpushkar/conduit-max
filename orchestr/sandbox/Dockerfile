# The one CONDUIT sandbox. Two layers, separated by Linux users and a firewall:
#   agent layer  /agent  API, agents, model key. Can read /code and send it jobs.
#   code layer   /code   the scanned repository and its tests. Cannot read /agent, no internet.
FROM node:22-slim AS node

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
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/agent \
 && /opt/agent/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
 && chown -R root:agent /opt/agent && chmod 750 /opt/agent
COPY app /agent/orchestr/app
COPY coordination /agent/orchestr/coordination
COPY inspection /agent/orchestr/inspection
COPY repository_analysis /agent/orchestr/repository_analysis
COPY fixtures /agent/orchestr/fixtures
RUN mkdir -p /agent/data && chown agent:agent /agent/data \
 && chown root:agent /agent && chmod 750 /agent
COPY sandbox/start.sh sandbox/gate.py sandbox/runner.py /sandbox/
CMD ["bash", "/sandbox/start.sh"]
