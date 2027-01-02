"""Who sent a request, before anything is read from the database."""

from ipaddress import IPv6Address, ip_address, ip_network

from starlette.requests import HTTPConnection

from app.core.config import settings
from app.core.security import decode_token


def client_address(request: HTTPConnection) -> str | None:
    """The visitor's address, which a trusted proxy in front of the server tells."""
    if settings.CLIENT_IP_HEADER:
        told = request.headers.get(settings.CLIENT_IP_HEADER, "").partition("%")[0]
        try:
            return str(ip_address(told.strip()))
        except ValueError:
            pass
    return request.client.host if request.client else None


def network_of(address: str | None) -> str:
    """One connection has a whole range of IPv6 addresses, so the range counts as one."""
    address = address or "unknown"
    try:
        if isinstance(ip_address(address), IPv6Address):
            return str(ip_network((address, 64), strict=False))
    except ValueError:
        pass
    return address


def visitor_network(request: HTTPConnection) -> str:
    return network_of(client_address(request))


def visitor(request: HTTPConnection) -> str:
    """The account with a valid login, and the address of everybody else."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    payload = decode_token(token) if scheme.lower() == "bearer" else None
    if payload and payload.get("type") == "access":
        return f"user:{payload['sub']}"
    return visitor_network(request)
