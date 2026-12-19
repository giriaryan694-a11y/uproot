import getpass

from .base import (Transport, ExecResult, TransportError, TransportTimeout,
                   ConnectionLost)
from .listener import ReverseShellTransport
from .ssh import SSHTransport
from .webshell import WebShellTransport, make_template


def from_spec(spec: dict) -> Transport:
    if spec["type"] == "listener":
        return ReverseShellTransport(spec.get("bind", "0.0.0.0"), spec.get("port", 4444))
    if spec["type"] == "webshell":
        return WebShellTransport(spec["template"])
    if spec["type"] == "ssh":
        if spec.get("key_path"):
            pp = getpass.getpass("Key passphrase (empty if none): ") or None
            return SSHTransport(spec["host"], spec.get("port", 22), spec["username"],
                                key_path=spec["key_path"], passphrase=pp)
        pw = getpass.getpass(f"SSH password for {spec['username']}@{spec['host']}: ")
        return SSHTransport(spec["host"], spec.get("port", 22), spec["username"],
                            password=pw)
    raise ValueError(f"unknown transport spec: {spec}")
