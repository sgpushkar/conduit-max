#!/bin/bash
# Proves the sandbox walls hold. Run from the project root while the sandbox is up:
#   docker exec -i conduit-sandbox bash -s < orchestr/scripts/check_code_layer.sh
as() { local u=$1; shift; setpriv --reuid "$u" --regid "$u" --init-groups --no-new-privs --inh-caps=-all env -i PATH=/opt/agent/bin:/usr/local/bin:/usr/bin:/bin HOME=/tmp "$@"; }
bad=0
yes() { local d=$1; shift; if "$@" >/dev/null 2>&1; then echo "ok    $d"; else echo "FAIL  $d"; bad=1; fi; }
no()  { local d=$1; shift; if "$@" >/dev/null 2>&1; then echo "FAIL  $d"; bad=1; else echo "ok    $d"; fi; }
web() { echo "import urllib.request as u; u.urlopen('$1', timeout=8).read(1)"; }
sock() { echo "import socket; s=socket.socket(socket.AF_UNIX); s.connect('$1')"; }
api=$(pgrep -u agent -f uvicorn | head -1)

yes "agent can read the code layer"            as agent ls /code/work
no  "code cannot list the agent layer"         as code ls /agent
no  "code cannot read agent packages"          as code ls /opt/agent
no  "code cannot read the agent's environment" as code cat "/proc/$api/environ"
no  "code cannot signal the agent"             as code kill -0 "$api"
no  "code cannot reach the API"                as code python3 -c "$(web http://127.0.0.1:8000/health)"
no  "code cannot reach the installer"          as code python3 -c "$(sock /run/deps/job.sock)"
no  "code cannot write to installed packages"  as code touch /code/deps/x
no  "code cannot resolve names"                as code python3 -c "import socket; socket.gethostbyname('github.com')"
no  "code has no internet, by address"         as code python3 -c "import socket; socket.create_connection(('1.1.1.1',443),5)"
no  "code cannot use the agent's gate"         as code python3 -c "import socket; socket.create_connection(('127.0.0.1',3129),5)"
no  "code cannot write to the system"          as code touch /usr/x
as deps sh -c 'printf "#!/bin/sh\n" > /code/deps/tool && chmod 755 /code/deps/tool'
yes "code can start installed tools"           as code /code/deps/tool
as deps rm -f /code/deps/tool
yes "agent reaches GitHub"                     as agent python3 -c "$(web https://api.github.com/zen)"
yes "agent reaches Semgrep rules"              as agent python3 -c "$(web https://semgrep.dev/c/p/default)"
no  "agent cannot reach other sites"           as agent python3 -c "$(web https://example.com)"
no  "agent cannot use plain HTTP"              as agent python3 -c "$(web http://example.com)"
no  "agent cannot reach the host machine"      as agent python3 -c "import socket; socket.create_connection(('host.docker.internal',5432),5)"
yes "installer reaches PyPI"                   as deps python3 -c "$(web https://pypi.org/simple/pip/)"
no  "installer cannot reach the GitHub API"    as deps python3 -c "$(web https://api.github.com/zen)"
no  "installer cannot reach other sites"       as deps python3 -c "$(web https://example.com)"
exit $bad
