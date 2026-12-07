"""Optional ClamAV daemon adapter. No malware scan is claimed when unconfigured."""
import socket
from .config import settings

def scan_bytes(data: bytes) -> str:
    if not settings.clamav_host:
        return "not_configured"
    try:
        with socket.create_connection((settings.clamav_host, settings.clamav_port), timeout=5) as client:
            client.settimeout(15)
            client.sendall(b"zINSTREAM\0")
            for offset in range(0, len(data), 64 * 1024):
                chunk = data[offset:offset + 64 * 1024]
                client.sendall(len(chunk).to_bytes(4, "big") + chunk)
            client.sendall((0).to_bytes(4, "big"))
            response = client.recv(4096).decode("utf-8", "replace")
    except OSError as exc:
        raise RuntimeError("Configured malware scanner is unreachable") from exc
    if "FOUND" in response:
        return "infected"
    if "OK" in response:
        return "clean"
    raise RuntimeError("Malware scanner returned an unrecognized response")
