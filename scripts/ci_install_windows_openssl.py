"""Retry a vcpkg download handshake failure once within the Windows ARM64 CI job."""

from __future__ import annotations

import subprocess
import sys
import time

SSL_CONNECT_ERROR = b"error: curl operation failed with error code 35 (SSL connect error)."


def _install(command: list[str]) -> tuple[int, bool]:
    handshake_failed = False
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        assert process.stdout is not None
        for line in process.stdout:
            sys.stdout.buffer.write(line)
            if line.strip() == SSL_CONNECT_ERROR:
                handshake_failed = True
        return process.wait(), handshake_failed


def install_openssl(vcpkg: str, triplet: str) -> int:
    command = [vcpkg, "install", f"openssl:{triplet}", "--clean-after-build"]
    status, handshake_failed = _install(command)
    if status and handshake_failed:
        print("Retrying the same pinned OpenSSL install after a TLS connection error.", flush=True)
        time.sleep(5)
        status, _ = _install(command)
    return status


if __name__ == "__main__":
    raise SystemExit(install_openssl(*sys.argv[1:]))
