"""Offline policy check for the two isolated gateway requirement files."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
FILES = ("requirements-pinned.txt", "requirements-checkpoint-signing.txt")
PIN = re.compile(r"([A-Za-z0-9][A-Za-z0-9_.-]*)==([0-9]+(?:\.[0-9]+)+(?:[a-zA-Z0-9.+!-]*))",re.ASCII)


def validate(text):
    names = set()
    directives = 0
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line == "--only-binary=:all:":
            directives += 1
            continue
        match = PIN.fullmatch(line)
        if not match:
            raise ValueError("Non-exact or unsupported dependency pin")
        name = re.sub(r"[-_.]+","-",match.group(1)).lower()
        if name in names:
            raise ValueError("Duplicate dependency pin")
        names.add(name)
    if directives != 1 or not names:
        raise ValueError("Binary-only directive and exact pins required")
    return len(names)


def validate_combined(texts):
    versions = {}
    for text in texts:
        validate(text)
        for line in text.splitlines():
            match = PIN.fullmatch(line.strip())
            if match:
                name = re.sub(r"[-_.]+", "-", match.group(1)).lower()
                version = match.group(2)
                if name in versions and versions[name] != version:
                    raise ValueError("Conflicting dependency pins across requirement sets")
                versions[name] = version
    return len(versions)


def main():
    try:
        texts = [(ROOT/name).read_text(encoding="utf-8") for name in FILES]
        validate_combined(texts)
        for name, text in zip(FILES, texts):
            print(name, validate(text))
    except (OSError,ValueError):
        print("dependency_pin_policy_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
