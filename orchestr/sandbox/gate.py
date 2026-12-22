"""Internet allowlist. HTTPS is redirected here; the TLS server name decides, traffic stays encrypted."""
import asyncio
import ipaddress
import socket
import ssl
import sys


def server_name(hello: bytes):
    """Let OpenSSL read the ClientHello rather than parsing it by hand."""
    seen = []

    def capture(_, name, __):
        seen.append(name)
        return ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.sni_callback = capture
    incoming = ssl.MemoryBIO()
    incoming.write(hello)
    try:
        context.wrap_bio(incoming, ssl.MemoryBIO(), server_side=True).do_handshake()
    except ssl.SSLWantReadError:
        return None  # incomplete: read more
    except ssl.SSLError:
        pass
    return (seen[0] if seen else "") or ""


async def pump(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
        writer.write_eof()
    except OSError:
        pass


async def handle(allowed, reader, writer):
    upstream = None
    try:
        hello, name = b"", None
        async with asyncio.timeout(10):
            while name is None and len(hello) < 65536:
                data = await reader.read(16384)
                if not data:
                    return
                hello += data
                name = server_name(hello)
            if name not in allowed:
                print(f"gate: blocked {name!r}", flush=True)
                return
            answers = await asyncio.get_running_loop().getaddrinfo(
                name, 443, family=socket.AF_INET, type=socket.SOCK_STREAM)
            ip = answers[0][4][0]
            if not ipaddress.ip_address(ip).is_global:
                return
            source, upstream = await asyncio.open_connection(ip, 443)
        upstream.write(hello)
        await asyncio.gather(pump(reader, upstream), pump(source, writer))
    except (OSError, TimeoutError):
        pass
    finally:
        writer.close()
        if upstream:
            upstream.close()


async def main():
    servers = []
    for rule in sys.argv[1:]:
        port, hosts = rule.split("=")
        allowed = frozenset(hosts.split(","))
        servers.append(await asyncio.start_server(
            lambda r, w, allowed=allowed: handle(allowed, r, w), "127.0.0.1", int(port)))
    await asyncio.gather(*(s.serve_forever() for s in servers))


asyncio.run(main())
