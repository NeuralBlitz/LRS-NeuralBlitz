"""Opt-in local service identities and explicit route capabilities.

This is a static digest registry, not OIDC, user identity or tenant ownership.
The operator must generate high-entropy credentials and protect configuration.
"""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import hmac
import json
import re
from types import MappingProxyType

REGISTRY_ENV = "LRS_GATEWAY_SERVICE_IDENTITIES"
PRINCIPAL_SCOPE_KEY = "lrs.authenticated_service"
_ID = re.compile(r"[a-z][a-z0-9_-]{0,63}", re.ASCII)
_DIGEST = re.compile(r"[a-f0-9]{64}", re.ASCII)
_TOKEN = re.compile(rb"[A-Za-z0-9_-]{43,128}")
_SESSION = re.compile(r"/sessions/[A-Za-z0-9_-]{24}(/execute)?", re.ASCII)
ROUTES = MappingProxyType({
    ("GET", "/nbos/v1/capabilities"): "discover",
    ("GET", "/status"): "status",
    ("GET", "/api/integration/status"): "status",
    ("GET", "/api/cognitive/status"): "status",
    ("GET", "/api/multi-agent/status"): "status",
    ("POST", "/introspect"): "introspect",
    ("POST", "/execute"): "execute",
    ("POST", "/api/cognitive/analyze"): "analyze",
    ("POST", "/api/multi-agent/execute-workflow"): "workflow",
    ("POST", "/sessions"): "session.create",
})
CAPABILITIES = frozenset(ROUTES.values()) | {
    "session.read", "session.execute", "session.revoke",
}


@dataclass(frozen=True)
class ServicePrincipal:
    service_id: str
    capabilities: frozenset[str]


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate registry property")
        result[key] = value
    return result


def parse_registry(raw: str) -> tuple[tuple[str, ServicePrincipal], ...]:
    """Strict, bounded registry; duplicate identities or digests fail closed."""
    if type(raw) is not str or not raw or len(raw) > 32768:
        raise ValueError("Invalid service registry size")
    return _parse_valid_size_registry(raw)


@lru_cache(maxsize=1)
def _parse_valid_size_registry(raw: str) -> tuple[tuple[str, ServicePrincipal], ...]:
    try:
        data = json.loads(raw, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        raise ValueError("Invalid service registry JSON") from None
    if type(data) is not dict or not 1 <= len(data) <= 64:
        raise ValueError("Invalid service registry")
    records, digests = [], set()
    for service_id, entry in data.items():
        if not _ID.fullmatch(service_id) or type(entry) is not dict:
            raise ValueError("Invalid service identity")
        if set(entry) != {"token_sha256", "capabilities"}:
            raise ValueError("Invalid service identity fields")
        digest, caps = entry["token_sha256"], entry["capabilities"]
        if type(digest) is not str or not _DIGEST.fullmatch(digest) or digest in digests:
            raise ValueError("Invalid or duplicate credential digest")
        if (type(caps) is not list or len(caps) > len(CAPABILITIES)
                or any(type(cap) is not str or cap not in CAPABILITIES for cap in caps)
                or len(caps) != len(set(caps))):
            raise ValueError("Invalid service capabilities")
        digests.add(digest)
        records.append((digest, ServicePrincipal(service_id, frozenset(caps))))
    return tuple(records)


def authenticate_service(records, supplied: list[bytes]) -> ServicePrincipal | None:
    if len(supplied) != 1 or not supplied[0].startswith(b"Bearer "):
        return None
    token = supplied[0][7:]
    if not _TOKEN.fullmatch(token):
        return None
    digest = hashlib.sha256(token).hexdigest()
    principal = None
    for candidate, identity in records:
        if hmac.compare_digest(candidate, digest):
            principal = identity
    return principal


def required_capability(method: str, path: str) -> str | None:
    exact = ROUTES.get((method, path))
    if exact is not None:
        return exact
    match = _SESSION.fullmatch(path)
    if match:
        if match.group(1):
            return "session.execute" if method == "POST" else None
        return {"GET": "session.read", "DELETE": "session.revoke"}.get(method)
    return None


def permits(principal: ServicePrincipal, method: str, path: str) -> bool:
    capability = required_capability(method, path)
    return capability is not None and capability in principal.capabilities
