#!/bin/bash
# Runs as root only long enough to set the firewall, then every process drops to its own user.
set -euo pipefail

llm_host=$(sed -nE 's#^https://([A-Za-z0-9.-]+).*#\1#p' <<<"${LLM_API_URL:-}")
agent_hosts="github.com,api.github.com,semgrep.dev,${llm_host:-generativelanguage.googleapis.com}"
# GitHub is there only for ready-made native binaries, which npm packages publish as release files.
deps_hosts="registry.npmjs.org,pypi.org,files.pythonhosted.org,github.com,release-assets.githubusercontent.com"

# All HTTPS from the agent and installer goes through the gate, which checks the host name.
iptables -t nat -A OUTPUT -p tcp --dport 443 -m owner --uid-owner agent -j REDIRECT --to-ports 3129
iptables -t nat -A OUTPUT -p tcp --dport 443 -m owner --uid-owner deps -j REDIRECT --to-ports 3130

out() { iptables -A OUTPUT "$@"; }
# Code layer: private loopback for its own tests. No DNS, API, gate or internet.
out -m owner --uid-owner code -d 127.0.0.11 -j REJECT
out -m owner --uid-owner code -p tcp -m multiport --dports 3129,3130,8000 -j REJECT
out -m owner --uid-owner code -o lo -j ACCEPT
out -m owner --uid-owner code -j REJECT
# Installer: DNS and its own gate only.
out -m owner --uid-owner deps -p tcp -m multiport --dports 3129,8000 -j REJECT
out -o lo -j ACCEPT
# Redirected packets still carry the outside interface here, so match them by port.
out -m owner --uid-owner agent -p tcp -d 127.0.0.1 --dport 3129 -j ACCEPT
out -m owner --uid-owner deps -p tcp -d 127.0.0.1 --dport 3130 -j ACCEPT
# Gate: public HTTPS only, never the host, home network or cloud metadata.
for net in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10; do
  out -m owner --uid-owner gate -d "$net" -j REJECT
done
out -m owner --uid-owner gate -p tcp --dport 443 -j ACCEPT
out -m owner --uid-owner agent -m conntrack --ctstate ESTABLISHED -j ACCEPT  # replies from the API
iptables -P OUTPUT DROP
iptables -P FORWARD DROP

own() { mkdir -p -m "$2" "$3"; chown "$1:$1" "$3"; }  # mode first: root here may not chmod files it gave away
own code 750 /run/code
own code 750 /code/work
own code 750 /code/tmp
own deps 750 /run/deps
own deps 755 /code/deps
own agent 700 /run/agent

as() {  # as <user> <program...>: clean environment, so no agent secret is inherited
  local user=$1; shift
  env -i PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 \
    setpriv --reuid "$user" --regid "$user" --clear-groups --no-new-privs --inh-caps=-all "$@"
}
forever() { while :; do as "$@" || true; sleep 0.3; done; }

forever gate python -I /sandbox/gate.py "3129=$agent_hosts" "3130=$deps_hosts" &
forever deps python -I /sandbox/runner.py deps &
forever code python -I /sandbox/runner.py code &   # one process per job; nothing survives a job

cd /agent/orchestr
exec setpriv --reuid agent --regid agent --init-groups --no-new-privs --inh-caps=-all \
  env PATH=/opt/agent/bin:/usr/local/bin:/usr/bin:/bin HOME=/run/agent TMPDIR=/run/agent \
  PYTHONDONTWRITEBYTECODE=1 WORKSPACE_DIR=/agent/data/workspaces RUNS_DIR=/agent/data/runs CONDUIT_SANDBOX=1 \
  uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log  # docker logs then shows the agents, not every page request
