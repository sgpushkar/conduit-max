#!/bin/bash
# CONDUIT server check: prints open ports, firewall rules, the web proxy and service users. Read-only:
# it installs nothing, writes no file and makes no network call.
#   bash server_check.sh [--expected-port 8000 ...] [--app /srv/my-app] [service.service ...] > my-server.txt
# --expected-port names a port you meant to open. Every other open port is reported too.
# --app names the folder your app was cloned into. Its GitHub repository and commit are reported, nothing else.
# Works without root. As root it can also see firewall rules and which program owns each port.
# Then put the file in the server-checks folder where CONDUIT is installed.
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C TZ=UTC

check() {  # check <name> <command...>: one section; "| " marks output, so it can never look like a section
  local name=$1 out code; shift
  if ! command -v "$1" >/dev/null; then echo "[$name] missing"; return; fi
  out=$(timeout 15 "$@" 2>/dev/null); code=$?
  # Only the error text explains a failure. On success, warnings would corrupt the JSON output.
  if [ "$code" -ne 0 ] && [ "$code" -ne 124 ]; then out=$(timeout 15 "$@" 2>&1 >/dev/null); fi
  echo "[$name] exit=$code"
  printf '%s\n' "$out" | sed 's/^/| /'
}

nginx_filter() {  # prints one statement per line, and only these directives: nothing else may leave the server
  awk '
    function flush(end) {
      gsub(/[ \t]+/, " ", s); sub(/^ /, "", s); sub(/ $/, "", s)
      split(s, w, " ")
      keep = w[1] ~ /^(listen|server_name|location|proxy_pass|ssl_protocols|limit_req|limit_req_zone|upstream|server)$/
      if (w[1] == "proxy_pass") { sub(/\/\/[^\/]*@/, "//", s); sub(/[?].*/, "", s) }  # no credentials, no query
      if (end == ";" && keep) print s ";"
      if (end == "{") print (keep ? s : "block") " {"
      if (end == "}") print "}"
      s = ""
    }
    {
      for (i = 1; i <= length($0); i++) {
        c = substr($0, i, 1)
        if (c == "\\") { s = s c substr($0, ++i, 1); continue }
        if (q != "") { if (c == q) q = ""; s = s c; continue }
        if ((c == "\"" || c == "\047") && s ~ /(^|[ \t(])$/) { q = c; s = s c; continue }
        if (c == "#" && s ~ /(^|[ \t])$/) break
        if (c == ";" || c == "}" || (c == "{" && s !~ /\$$/)) flush(c); else s = s c
      }
      s = s " "
    }'
}

deployed_app() {  # only reads files, never runs git: as root, git can run code from a tampered repository
  local git=$app/.git ref commit="" url
  if [ -f "$git/HEAD" ] && [ -f "$git/config" ]; then
    read -r commit < "$git/HEAD"
    if [[ $commit == "ref: "* ]]; then
      ref=${commit#ref: } commit=""
      if [[ $ref =~ ^refs/heads/[A-Za-z0-9._/-]+$ && $ref != *..* ]]; then
        if [ -f "$git/$ref" ]; then read -r commit < "$git/$ref"
        elif [ -f "$git/packed-refs" ]; then commit=$(awk -v ref="$ref" '$2 == ref { print $1; exit }' "$git/packed-refs"); fi
      fi
    fi
    url=$(awk '/^[ \t]*\[/ { on = ($0 ~ /^[ \t]*\[remote "origin"\]/) } on && $1 == "url" { print $3; exit }' "$git/config")
  fi
  # Only a GitHub name and a commit are printed: the address itself can hold a password.
  if [[ $commit =~ ^[0-9a-f]{40}$ && ${url:-} =~ ^(https://([^/@]*@)?|ssh://git@|git@)github\.com[:/]([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/?$ ]]; then
    echo "[deployed_app] exit=0"
    echo "| ${BASH_REMATCH[3]%.git} $commit"
  else
    echo "[deployed_app] exit=1"
    echo "| no GitHub repository and commit found in that folder"
  fi
}

expected=() app=""
while [ "${1:-}" = --expected-port ] || [ "${1:-}" = --app ]; do
  if [ "$1" = --app ]; then
    if ! [ -d "${2:-}" ]; then echo "Not a folder: ${2:-}" >&2; exit 2; fi
    app=$2; shift 2; continue
  fi
  if ! [[ ${2:-} =~ ^[1-9][0-9]{0,4}$ ]] || [ "$2" -gt 65535 ]; then echo "Not a port: ${2:-}" >&2; exit 2; fi
  expected+=("$2"); shift 2
done
for unit in "$@"; do
  if ! [[ $unit =~ ^[A-Za-z0-9@_.:-]+\.service$ ]]; then echo "Not a service name: $unit" >&2; exit 2; fi
done

echo "CONDUIT-SERVER-CHECK 1"
echo "time $(date +%Y-%m-%dT%H:%M:%SZ)"
echo "expected ${expected[*]:-none}"
check os_info uname -s -r -m
check listening_ports ss -tulpn
check firewall_summary nft -j list ruleset
proxies=$(cat /proc/[0-9]*/comm 2>/dev/null | grep -xE 'nginx|caddy|traefik|haproxy|apache2|httpd' | sort -u)
echo "[proxies] exit=0"
printf '%s\n' "$proxies" | sed 's/^/| /'
if grep -qx nginx <<<"$proxies"; then  # only when it runs: testing an unused config can create its log files
  if ! command -v nginx >/dev/null; then echo "[nginx_config] missing"; else
    config=$(timeout 15 nginx -T 2>/dev/null); code=$?
    echo "[nginx_config] exit=$code"
    # Its error text can quote the config, so it is not printed.
    if [ "$code" -eq 0 ]; then nginx_filter <<<"$config" | sed 's/^/| /'; else echo "| nginx -T failed, usually because it needs root"; fi
  fi
fi
if [ -n "$app" ]; then deployed_app; fi
for unit in "$@"; do
  check "service_metadata $unit" systemctl show -p Id,User,Group,NoNewPrivileges,ProtectSystem,CapabilityBoundingSet -- "$unit"
done
echo "[end]"
