"""Port checks shared by the recorder and the run-scoped containers."""

from __future__ import annotations

import errno
import os
import shutil
import socket
import subprocess
from typing import Mapping

from greenapi.errors import EnvironmentProblem

_IN_USE = {errno.EADDRINUSE, 48, 98, 10048}


def free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return True
    return False


def port_owner(port: int) -> str | None:
    """Best-effort name of the process listening on ``port``."""

    try:
        if os.name == "nt":
            output = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=5
            ).stdout
            for line in output.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[3] == "LISTENING":
                    return f"pid {parts[4]}"
            return None
        lsof = shutil.which("lsof")
        if lsof:
            output = subprocess.run(
                [lsof, "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpc"],
                capture_output=True, text=True, timeout=5,
            ).stdout
            pid = command = None
            for line in output.splitlines():
                if line.startswith("p"):
                    pid = line[1:]
                elif line.startswith("c"):
                    command = line[1:]
            if pid:
                return f"{command or 'process'} (pid {pid})"
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def is_address_in_use(error: OSError) -> bool:
    return error.errno in _IN_USE or getattr(error, "winerror", None) == 10048


def port_in_use_error(port: int, what: str, config_key: str | None = None) -> EnvironmentProblem:
    owner = port_owner(port)
    by = f" by {owner}" if owner else ""
    key = f"services.ports.{config_key}" if config_key else "services.ports"
    return EnvironmentProblem(
        f"Port {port} needed by {what} is already in use{by}.",
        fix=f"Stop that process or choose another port with {key}.",
    )


def check_ports_free(ports: Mapping[str, int], host: str = "127.0.0.1") -> None:
    for key, port in ports.items():
        if port and port_in_use(int(port), host):
            raise port_in_use_error(int(port), key, key)
