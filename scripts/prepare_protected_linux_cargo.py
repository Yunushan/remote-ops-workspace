"""Fetch locked Rust dependencies for the protected Linux i386 build."""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from check_release_license_compliance import (
    PROTECTED_LINUX_LOCK_DIR,
    ROOT,
    read_hashed_lock_entries,
)

RUST_TARGET = "i686-unknown-linux-gnu"
MAX_SOURCE_BYTES = 16 * 1024 * 1024
SOURCE_DISTRIBUTIONS = {
    "cffi": (
        "https://files.pythonhosted.org/packages/9e/ef/008a1939e372c06329a3fce4279c02f328488f3526744906eeec3da7ad5f/cffi-2.1.1.tar.gz",
        None,
    ),
    "bcrypt": (
        "https://files.pythonhosted.org/packages/56/71/ec2b7986aa3de83aa66d64a7e7d151efef639fba5d731b6cb2001d141b3b/bcrypt-5.1.0.tar.gz",
        "src/_bcrypt",
    ),
    "cryptography": (
        "https://files.pythonhosted.org/packages/e5/a7/3c9b78fd33e9c264b88fb9233dba784eb3516c892386b404f93e4cb5c68b/cryptography-51.0.1.tar.gz",
        ".",
    ),
}


def download_locked_source(url: str, digest: str) -> bytes:
    try:
        response = urllib.request.urlopen(url, timeout=45)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise
    with response:
        if response.geturl() != url:
            raise ValueError(f"unexpected redirect for {url}")
        data = response.read(MAX_SOURCE_BYTES + 1)
    if not 0 < len(data) <= MAX_SOURCE_BYTES or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"source archive size or SHA-256 is invalid for {url}")
    return data


def locked_source(lock: dict[str, tuple[str, set[str]]], name: str) -> tuple[str, str]:
    version, hashes = lock[name]
    filename = f"{name}-{version}.tar.gz"
    if not SOURCE_DISTRIBUTIONS[name][0].endswith(f"/{filename}") or len(hashes) != 1:
        raise ValueError(f"{name} source URL must match its single protected lock hash and version")
    return filename, next(iter(hashes))


def extract_locked_source(source: Path, digest: str, destination: Path) -> Path:
    with source.open("rb") as stream:
        data = stream.read(MAX_SOURCE_BYTES + 1)
    if not 0 < len(data) <= MAX_SOURCE_BYTES or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"source archive size or SHA-256 is invalid for {source.name}")
    package = source.name.removesuffix(".tar.gz")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        members = archive.getmembers()
        if not members or any(member.name.split("/", 1)[0] != package for member in members):
            raise ValueError(f"source archive must contain only {package}/")
        archive.extractall(destination, members=members, filter="data")
    return destination / package


def fetch_locked_crates(manifest: Path, environment: dict[str, str]) -> None:
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10
        import tomli as tomllib  # type: ignore[no-redef]

    cargo_lock = manifest.with_name("Cargo.lock")
    if not manifest.is_file() or not cargo_lock.is_file():
        raise ValueError(f"source archive must contain {manifest.name} and {cargo_lock.name}")
    lock_bytes = cargo_lock.read_bytes()
    packages = tomllib.loads(lock_bytes.decode("utf-8"))["package"]
    for package in packages:
        if "source" not in package:
            continue
        checksum = package.get("checksum", "")
        if (
            package["source"] != "registry+https://github.com/rust-lang/crates.io-index"
            or len(checksum) != 64 or any(char not in "0123456789abcdef" for char in checksum)
        ):
            raise ValueError(f"Cargo package {package['name']} must have a crates.io SHA-256 checksum")
    for mode in ("--locked", "--frozen"):
        subprocess.run(
            ["cargo", "fetch", mode, "--manifest-path", str(manifest)],
            cwd=manifest.parent, env=environment, check=True, timeout=300,
        )
        if cargo_lock.read_bytes() != lock_bytes:
            raise ValueError(f"Cargo modified the pinned lockfile beside {manifest}")


def prepare_cargo(root: Path, source_archives: Path | None = None) -> None:
    cargo_home = os.environ.get("CARGO_HOME")
    if not cargo_home:
        raise ValueError("set CARGO_HOME to a new job-local directory before fetching crates")
    cargo_dir = Path(cargo_home)
    if not cargo_dir.is_absolute() or cargo_dir.is_symlink() or not cargo_dir.is_dir() or any(cargo_dir.iterdir()):
        raise ValueError("CARGO_HOME must be an absolute, empty job-local directory")
    rust = subprocess.check_output(["rustc", "-vV"], text=True, timeout=30)
    if f"host: {RUST_TARGET}" not in rust.splitlines():
        raise ValueError(f"the protected i386 build needs a native Rust toolchain for {RUST_TARGET}")

    lock, errors = read_hashed_lock_entries(
        root, {"file": f"{PROTECTED_LINUX_LOCK_DIR}/linux-i386.txt"}, "Linux i386 lock",
    )
    if errors:
        raise ValueError("\n".join(errors))
    environment = {**os.environ, "CARGO_NET_OFFLINE": "false"}
    with tempfile.TemporaryDirectory(prefix="row-protected-linux-cargo-") as temporary:
        temp_dir = Path(temporary)
        if source_archives is not None:
            source_archives.mkdir()
        for name, (url, manifest_directory) in SOURCE_DISTRIBUTIONS.items():
            if manifest_directory is None and source_archives is None:
                continue
            filename, digest = locked_source(lock, name)
            source = (source_archives or temp_dir) / filename
            source.write_bytes(download_locked_source(url, digest))
            if manifest_directory is not None:
                extracted = extract_locked_source(source, digest, temp_dir)
                fetch_locked_crates(extracted / manifest_directory / "Cargo.toml", environment)
                print(f"Fetched the pinned Cargo dependencies for {extracted.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-archives", type=Path, help="retain verified i386 source distributions here")
    args = parser.parse_args()
    try:
        prepare_cargo(ROOT, args.source_archives)
    except (KeyError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        print(f"protected Linux Cargo inputs: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
