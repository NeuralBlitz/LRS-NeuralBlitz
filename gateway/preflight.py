"""Non-mutating preflight for gateway/reference security configuration."""
import os

from gateway.service_identity import REGISTRY_ENV, parse_registry
from gateway.nbos_startup_integrity import SQLITE_PATH, verify_startup_integrity


def check(env):
    required = env.get("LRS_GATEWAY_SCOPED_AUTH_REQUIRED", "0")
    if required not in ("0","1"):
        raise ValueError("Invalid scoped auth flag")
    if REGISTRY_ENV in env or required == "1":
        parse_registry(env.get(REGISTRY_ENV, ""))
        mode = "scoped"
    else:
        token = env.get("LRS_GATEWAY_API_TOKEN", "")
        if not 32 <= len(token) <= 512 or not token.isascii() or not all(33 <= ord(c) <= 126 for c in token):
            raise ValueError("Invalid legacy token")
        mode = "legacy"
    if SQLITE_PATH in env and not os.path.isabs(env[SQLITE_PATH]):
        raise ValueError("Invalid reference SQLite path")
    return {"auth_mode": mode, "startup_checkpoint_verified": verify_startup_integrity(env)}


def main():
    try:
        result = check(os.environ)
    except (ValueError, RuntimeError, OSError, RecursionError):
        print("preflight_failed")
        return 1
    print("preflight_ok auth_mode={} startup_checkpoint_verified={}".format(
        result["auth_mode"], int(result["startup_checkpoint_verified"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
