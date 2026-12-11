"""Redacted least-privilege review of an operator-supplied service registry."""
import json
import os
from gateway.service_identity import CAPABILITIES, REGISTRY_ENV, parse_registry


def report(raw):
    records = parse_registry(raw)
    counts = dict.fromkeys(sorted(CAPABILITIES),0)
    empty = broad = 0
    for _, principal in records:
        empty += not principal.capabilities
        broad += principal.capabilities == CAPABILITIES
        for capability in principal.capabilities:
            counts[capability] += 1
    return {"services":len(records),"empty_grants":empty,
            "all_capability_grants":broad,"capability_counts":counts}


def main():
    try:
        print(json.dumps(report(os.environ.get(REGISTRY_ENV,"")),sort_keys=True))
    except (ValueError,RecursionError):
        print("registry_report_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
