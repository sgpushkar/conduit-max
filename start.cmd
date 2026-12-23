@echo off
rem Starts CONDUIT, and the practice shop server if it was built. Safe to run again while they are running.
cd /d "%~dp0"
docker info >nul 2>&1 || (echo Docker is not running. Open Docker Desktop, wait until it is ready, then try again. & exit /b 1)
docker compose -f docker-compose.sandbox.yml up -d || exit /b 1
docker container inspect conduit-shop-server >nul 2>&1 && docker start conduit-shop-server
echo Waiting for CONDUIT...
for /l %%i in (1,1,60) do (
  curl.exe -sf -o nul http://localhost:8000/health && goto ready
  ping -n 2 127.0.0.1 >nul
)
echo CONDUIT did not start. See: docker logs conduit-sandbox
exit /b 1
:ready
echo Ready: http://localhost:8000
if not "%1"=="--no-browser" start "" http://localhost:8000
