#!/usr/bin/env python3
#
# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Download (or build from pinned source commit) Manyan for this platform."""

import argparse
import hashlib
import logging
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from typing import Dict, Optional, Tuple

MANYAN_REPO = "soasme/manyan"
MANYAN_VERSION = "0.20.2"
MANYAN_TAG = f"v{MANYAN_VERSION}"
MANYAN_COMMIT = "9de1b2d5d0329c9d7f21c83731493bd360c6cf81"
MANYAN_PIN_ID = f"{MANYAN_VERSION}-{MANYAN_COMMIT[:12]}"
MANYAN_SOURCE_SHA256 = "64e5a56ec81c23988ec8c2233f0b0c4fcf6a649396eb008f2512b7ad61d3a00a"

# Prebuilt release assets for this pinned commit (populated when pinned to a tagged release).
MANYAN_ASSETS: Dict[str, Tuple[str, str]] = {
    "linux-x86_64": ("manyan-0.20.2-linux-x86_64.tar.gz", "b7bb8da46559772929d7c274f4aec888282ee862072643b22809971f3f28b519"),
    "linux-arm64": ("manyan-0.20.2-linux-arm64.tar.gz", "18a2a97b95c5261bb71db3477bdbbe5457e4856084bc899d04257859935ee6a3"),
    "macos-arm64": ("manyan-0.20.2-macos-arm64.tar.gz", "1a50b69f4c19187eefabb0c2e28f9b90985c06296c4210bb1fe918fcf768a1c0"),
    "macos-x86_64": ("manyan-0.20.2-macos-x86_64.tar.gz", "7f6692be54635c578809ee5fb8d97f35722b73823a42bbe2094b4edf86a87f4a"),
    "windows-x86_64": ("manyan-0.20.2-windows-x86_64.zip", "a340f8bfbb3dded7f3e5f4a849996a651451db5aacb554448d17c8fa15dbd5ea"),
}


def detect_platform(
    system: Optional[str] = None, machine: Optional[str] = None
) -> str:
    sys_name = (system or platform.system()).lower()
    arch = (machine or platform.machine()).lower()

    if sys_name == "darwin":
        os_key = "macos"
    elif sys_name == "linux":
        os_key = "linux"
    elif sys_name == "windows":
        os_key = "windows"
    else:
        raise RuntimeError(f"Unsupported OS for Manyan release binary: {sys_name}")

    if arch in ("x86_64", "amd64"):
        arch_key = "x86_64"
    elif arch in ("arm64", "aarch64"):
        arch_key = "arm64"
    else:
        raise RuntimeError(f"Unsupported CPU architecture for Manyan release binary: {arch}")

    return f"{os_key}-{arch_key}"


def binary_name(system: Optional[str] = None) -> str:
    sys_name = (system or platform.system()).lower()
    return "manyan.exe" if sys_name == "windows" else "manyan"


def default_manyan_dir(base_dir: Optional[str] = None) -> str:
    root = base_dir if base_dir is not None else os.getcwd()
    return os.path.join(root, "tools", "manyan", MANYAN_PIN_ID)


def default_manyan_bin(base_dir: Optional[str] = None) -> str:
    return os.path.join(default_manyan_dir(base_dir), binary_name())


def release_asset_url(asset_name: str) -> str:
    return f"https://github.com/{MANYAN_REPO}/releases/download/{MANYAN_TAG}/{asset_name}"


def source_archive_url() -> str:
    return f"https://github.com/{MANYAN_REPO}/archive/{MANYAN_COMMIT}.tar.gz"


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_binary_version(bin_path: str, expected_version: str = MANYAN_VERSION) -> bool:
    if not os.path.isfile(bin_path):
        return False
    try:
        res = subprocess.run(
            [bin_path, "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if res.returncode != 0:
        return False
    expected = f"manyan version {expected_version}"
    return expected in res.stdout.strip()


def _download_file(url: str, dest: str) -> None:
    logging.info(f"Downloading {url}")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "ValidationTestSuite-manyan-downloader"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)


def _extract_archive(archive_path: str, dest_dir: str) -> None:
    os.makedirs(dest_dir, exist_ok=True)
    if archive_path.endswith(".tar.gz"):
        with tarfile.open(archive_path, "r:gz") as tar:
            for member in tar.getmembers():
                if not member.isfile():
                    continue
                base = os.path.basename(member.name)
                if not base:
                    continue
                target_path = os.path.join(dest_dir, base)
                src = tar.extractfile(member)
                if src is None:
                    continue
                with src, open(target_path, "wb") as out:
                    shutil.copyfileobj(src, out)
                if base == "manyan":
                    os.chmod(
                        target_path,
                        stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH,
                    )
    elif archive_path.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                base = os.path.basename(info.filename)
                if not base:
                    continue
                target_path = os.path.join(dest_dir, base)
                with zf.open(info, "r") as src, open(target_path, "wb") as out:
                    shutil.copyfileobj(src, out)
    else:
        raise RuntimeError(f"Unsupported archive format: {archive_path}")


def build_from_source(dest_dir: str) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    url = source_archive_url()
    with tempfile.TemporaryDirectory() as tmp:
        archive_path = os.path.join(tmp, f"manyan-{MANYAN_COMMIT}.tar.gz")
        _download_file(url, archive_path)
        actual_sha256 = sha256_file(archive_path)
        if MANYAN_SOURCE_SHA256 and actual_sha256 != MANYAN_SOURCE_SHA256:
            raise RuntimeError(
                f"SHA-256 mismatch for source archive {MANYAN_COMMIT}.tar.gz: "
                f"expected {MANYAN_SOURCE_SHA256}, got {actual_sha256}"
            )
        logging.info(f"Verified SHA-256 for source archive {MANYAN_COMMIT[:12]}: {actual_sha256}")
        src_root = os.path.join(tmp, "src")
        os.makedirs(src_root, exist_ok=True)
        with tarfile.open(archive_path, "r:gz") as tar:
            tar.extractall(src_root)
        extracted = os.path.join(src_root, f"manyan-{MANYAN_COMMIT}")
        if not os.path.isdir(extracted):
            raise RuntimeError(f"Expected source directory {extracted} not found after extraction")
        logging.info(f"Building Manyan {MANYAN_PIN_ID} from source...")
        subprocess.run(["make"], cwd=extracted, stdout=sys.stderr, check=True)
        built_bin = os.path.join(extracted, binary_name())
        if not os.path.isfile(built_bin):
            raise RuntimeError(f"Build succeeded but {built_bin} was not produced")
        dest_bin = os.path.join(dest_dir, binary_name())
        shutil.copy2(built_bin, dest_bin)
        if platform.system().lower() != "windows":
            os.chmod(
                dest_bin,
                stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH,
            )
    if not verify_binary_version(dest_bin):
        raise RuntimeError(
            f"Built binary {dest_bin} failed version verification (expected {MANYAN_VERSION})"
        )
    logging.info(f"Installed Manyan {MANYAN_PIN_ID} to {dest_bin}")
    return dest_bin


def ensure_manyan_downloaded(
    dest_dir: Optional[str] = None,
    force: bool = False,
    from_source: bool = False,
    platform_override: Optional[str] = None,
) -> str:
    target_dir = os.path.abspath(dest_dir or default_manyan_dir())
    bin_path = os.path.join(target_dir, binary_name())

    if not force and verify_binary_version(bin_path):
        logging.info(f"Using cached Manyan {MANYAN_PIN_ID} at {bin_path}")
        return bin_path

    if from_source or not MANYAN_ASSETS:
        return build_from_source(target_dir)

    plat = platform_override or detect_platform()
    if plat not in MANYAN_ASSETS:
        logging.info(f"No prebuilt asset for {plat}; building from pinned commit {MANYAN_COMMIT}")
        return build_from_source(target_dir)

    asset_name, expected_sha256 = MANYAN_ASSETS[plat]
    url = release_asset_url(asset_name)

    with tempfile.TemporaryDirectory() as tmp:
        archive_path = os.path.join(tmp, asset_name)
        _download_file(url, archive_path)
        actual_sha256 = sha256_file(archive_path)
        if actual_sha256 != expected_sha256:
            raise RuntimeError(
                f"SHA-256 mismatch for {asset_name}: expected {expected_sha256}, got {actual_sha256}"
            )
        logging.info(f"Verified SHA-256 for {asset_name}: {actual_sha256}")
        _extract_archive(archive_path, target_dir)

    if not verify_binary_version(bin_path):
        raise RuntimeError(
            f"Downloaded Manyan binary at {bin_path} failed version check for {MANYAN_VERSION}"
        )

    logging.info(f"Installed Manyan {MANYAN_PIN_ID} to {bin_path}")
    return bin_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            f"Download or build pinned Manyan {MANYAN_PIN_ID} "
            f"from https://github.com/{MANYAN_REPO}"
        )
    )
    parser.add_argument(
        "--dest-dir",
        default=None,
        help=f"Destination directory (default: tools/manyan/{MANYAN_PIN_ID})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Re-download/rebuild even if pinned binary already exists",
    )
    parser.add_argument(
        "--from-source",
        action="store_true",
        default=False,
        help=f"Build from pinned source commit {MANYAN_COMMIT} instead of downloading release binary",
    )
    parser.add_argument(
        "--print-path",
        action="store_true",
        default=False,
        help="Print the resolved Manyan binary path to stdout",
    )
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(format="%(levelname)7s: %(message)s", level=logging.INFO)
    args = parse_args()
    path = ensure_manyan_downloaded(
        dest_dir=args.dest_dir,
        force=args.force,
        from_source=args.from_source,
    )
    if args.print_path:
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
