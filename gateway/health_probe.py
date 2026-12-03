"""Authenticated loopback reachability probe for existing status endpoints."""
import argparse
import http.client
import json
import os
import sys

MAX_RESPONSE = 16384
ROUTES = {"gateway": "/api/integration/status", "reference": "/status"}


def probe(port, target, token, *, timeout=3.0):
    if type(port) is not int or not 1 <= port <= 65535 or target not in ROUTES:
        raise ValueError("Invalid probe target")
    if not isinstance(token, str) or not 32 <= len(token) <= 512 or not token.isascii() or any(c.isspace() or ord(c) < 33 or ord(c) > 126 for c in token):
        raise ValueError("Invalid probe credential")
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", ROUTES[target], headers={"Authorization": "Bearer " + token})
        response = connection.getresponse()
        if response.status != 200:
            return False
        data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE:
            return False
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Duplicate health response property")
                result[key] = value
            return result
        def invalid_constant(value):
            raise ValueError("Nonfinite health response value")
        result = json.loads(data, object_pairs_hook=unique, parse_constant=invalid_constant)
        return type(result) is dict and bool(result)
    finally:
        connection.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=ROUTES)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        ok = probe(args.port, args.target, os.environ.get("LRS_GATEWAY_PROBE_TOKEN", ""))
    except (ValueError, OSError, http.client.HTTPException, RecursionError):
        ok = False
    print("probe_ok" if ok else "probe_failed", file=sys.stdout)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
