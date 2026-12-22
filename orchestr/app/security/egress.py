"""Fixed destinations for the GitHub API, OAuth exchange and repository Git."""
import asyncio
import ipaddress
import socket

import httpx


class DestinationDenied(ValueError):
    pass


def public_address(host: str) -> str:
    """Check the entire DNS result once. Only the returned literal may be dialled."""
    if host not in {"github.com", "api.github.com"}:
        raise DestinationDenied("Unknown provider")
    try:
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    except OSError:
        raise DestinationDenied("Provider DNS unavailable") from None
    addresses = []
    for family, _, _, _, endpoint in answers:
        address = ipaddress.ip_address(endpoint[0])
        if (family not in (socket.AF_INET, socket.AF_INET6) or endpoint[1] != 443
                or not address.is_global or address.is_multicast or address.is_reserved
                or address.is_loopback or address.is_unspecified or address.is_link_local
                or (address.version == 6 and (address.ipv4_mapped or address.sixtofour
                    or address.teredo or address.is_site_local or address.scope_id))):
            raise DestinationDenied("Provider address denied")
        addresses.append(address)
    if not addresses:
        raise DestinationDenied("No provider address")
    return str(min(addresses, key=lambda ip: ip.version))


async def provider_request(host, method, path, *, headers, **kwargs):
    if (not path.startswith("/") or path.startswith("//") or "\\" in path
            or any(segment in {".", ".."} for segment in path.split("/"))
            or (host == "github.com" and (method != "POST" or path != "/login/oauth/access_token"))):
        raise DestinationDenied("Invalid provider route")
    ip = await asyncio.wait_for(asyncio.to_thread(public_address, host), timeout=10)
    # Preserve TLS certificate validation for the original name and HTTP virtual host.
    url = httpx.URL("https://" + host + path).copy_with(host=ip)
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
        response = await client.request(method, url, headers={**headers, "Host": host},
                                        extensions={"sni_hostname": host}, **kwargs)
    if 300 <= response.status_code < 400:
        raise DestinationDenied("Provider redirects are disabled")
    return response
