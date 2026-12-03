"""Generate a service token into an owner-only file, never stdout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat

from gateway.service_identity import parse_registry


def provision(service, capabilities, destination):
    token = secrets.token_urlsafe(48)
    record = {service: {"token_sha256": hashlib.sha256(token.encode("ascii")).hexdigest(),
                        "capabilities": capabilities}}
    parse_registry(json.dumps(record))
    path = Path(destination)
    parent = path.parent
    if not path.is_absolute() or parent.resolve(strict=True) != parent or not hasattr(os,"getuid"):
        raise ValueError("Private absolute destination required")
    info = parent.stat(follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError("Owner-only destination directory required")
    fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,"w",encoding="ascii") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(token+"\n")
            stream.flush()
            os.fsync(stream.fileno())
        directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        path.unlink()
        raise
    return record


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service")
    parser.add_argument("destination")
    parser.add_argument("--capability",action="append",default=[])
    args=parser.parse_args(argv)
    try:
        print(json.dumps(provision(args.service,args.capability,args.destination),sort_keys=True))
    except (OSError,ValueError):
        print("provision_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
