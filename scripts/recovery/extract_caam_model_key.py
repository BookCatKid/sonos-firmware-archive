#!/usr/bin/env python3
"""Extract a CAAM-wrapped Sonos model key from an authorized rooted device.

The helper reads the MDP3 model-key field, unwraps it through the on-device
CAAM driver at /dev/caamkeys (CAAMKEYS_IOCTL_ENC_DEC, key modifier "model"),
checks that the result is an RSA-2048 private key, and writes it as a
mode-0600 PEM. The public fingerprint is printed and can be checked against
the recipient ID in the firmware envelopes.

Prerequisites
-------------
* An owned device with administrative/root access over SSH.
* /dev/caamkeys and /dev/mdp present on the device.
* The device must allow execution of a helper binary. Stock Sonos firmware
  keeps executable mappings and module loading gated even for root
  (allow_mount_exec / allow_insmod); such a unit needs an unlock/EXEC-enabled
  state or another execution primitive. This script contains no rooting,
  privilege-escalation, or code-execution exploit.
* The MDP blob must come from that same unit: CAAM blobs are bound to the
  SoC's per-device OTPMK, while the recovered RSA key is model-wide.
* Host: Python with this repository's dependencies, ssh, and clang + lld for
  the cross-compiled freestanding helper (or pass --helper with a prebuilt
  binary from scripts/recovery/caam_unwrap.c).

Supported devices use the MDP3 model-key field (MDP3 offset 0x780) and the
Sonos caamkeys ENC_DEC ioctl. The request layout is selected for armv7 or
aarch64.
"""
from __future__ import annotations

import argparse
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from sonos_firmware.extract import key_recipient_id  # noqa: E402
from sonos_firmware.mdp import (  # noqa: E402
    CAAM_BLOB_OVERHEAD,
    MODEL_KEY_FIELD_BYTES,
    MODEL_KEY_MAGIC,
    MODEL_KEY_OFFSET,
    locate_mdp3,
    parse_field,
    write_private_key_exclusive,
)

HELPER_SOURCE = Path(__file__).with_name("caam_unwrap.c")
ARCH_TARGETS = {
    "armv7": "armv7-linux-gnueabihf",
    "aarch64": "aarch64-linux-gnu",
}
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]


def model_blob_from_mdp(data: bytes) -> tuple[bytes, dict]:
    """Return the wrapped CAAM model blob and parsed MDP identity from a dump."""
    image = locate_mdp3(data)
    field = parse_field(
        image,
        "model-private",
        MODEL_KEY_OFFSET,
        MODEL_KEY_MAGIC,
        MODEL_KEY_FIELD_BYTES,
    )
    if not field.valid:
        raise ValueError(
            f"invalid MDP3 model-key field: magic={field.magic:#x} "
            f"length={field.length} blob={len(field.blob)}"
        )
    if field.length < CAAM_BLOB_OVERHEAD:
        raise ValueError(f"model-key blob is only {field.length} bytes")
    return field.blob, {
        "mdp3_offset": image.mdp3_offset,
        "source_kind": image.source_kind,
        "model": image.model,
    }


def build_helper(arch: str, output: Path) -> None:
    """Cross-compile the freestanding caam_unwrap helper for the target arch."""
    compiler = shutil.which("clang")
    if compiler is None:
        raise RuntimeError("clang not found; install clang/lld or pass --helper")
    if not HELPER_SOURCE.is_file():
        raise RuntimeError(f"missing helper source: {HELPER_SOURCE}")
    command = [
        compiler,
        f"--target={ARCH_TARGETS[arch]}",
        "-nostdlib",
        "-static",
        "-fuse-ld=lld",
        "-O2",
        "-fno-pic",
        "-fno-stack-protector",
        "-o",
        str(output),
        str(HELPER_SOURCE),
    ]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"failed to compile helper for {arch}: {detail}")


def ssh(host: str, command: str, *, data: bytes | None = None, check: bool = True):
    completed = subprocess.run(
        ["ssh", *SSH_OPTIONS, host, command],
        input=data,
        capture_output=True,
    )
    if check and completed.returncode != 0:
        detail = completed.stderr.decode(errors="replace").strip()
        raise RuntimeError(
            f"remote command failed on {host} (rc={completed.returncode}): {detail}"
        )
    return completed


def detect_arch(host: str) -> str:
    machine = ssh(host, "uname -m").stdout.decode(errors="replace").strip().lower()
    if machine in {"armv7l", "armv7", "armv8l"}:
        return "armv7"
    if machine in {"aarch64", "arm64"}:
        return "aarch64"
    raise RuntimeError(f"unsupported remote architecture {machine!r}; pass --arch")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--ssh", required=True, metavar="HOST",
                        help="root SSH destination, e.g. root@192.0.2.10 or an ssh alias")
    parser.add_argument("--output", required=True, type=Path,
                        help="local PEM output path (created exclusively, mode 0600)")
    parser.add_argument("--mdp-path", default="/dev/mdp",
                        help="remote MDP image to read (default: /dev/mdp)")
    parser.add_argument("--arch", choices=("auto", *ARCH_TARGETS), default="auto")
    parser.add_argument("--helper", type=Path,
                        help="prebuilt caam_unwrap helper instead of compiling one")
    parser.add_argument("--remote-dir", default="/tmp",
                        help="remote writable directory for the temporary helper")
    parser.add_argument("--expect-recipient", metavar="SHA1",
                        help="required public recipient fingerprint before writing the key")
    args = parser.parse_args()

    arch = args.arch
    helper_path = args.helper
    try:
        mdp_data = ssh(args.ssh, f"cat {shlex.quote(args.mdp_path)}").stdout
        blob, info = model_blob_from_mdp(mdp_data)
        if arch == "auto":
            arch = detect_arch(args.ssh)
        print(
            f"MDP3 offset {info['mdp3_offset']:#x}, model {info['model']}, "
            f"wrapped blob {len(blob)} bytes, target {arch}",
            file=sys.stderr,
        )

        with tempfile.TemporaryDirectory(prefix="caam-unwrap-") as temporary:
            if helper_path is None:
                helper_path = Path(temporary) / "caam_unwrap"
                build_helper(arch, helper_path)
            helper_bytes = helper_path.read_bytes()

            remote = f"{args.remote_dir.rstrip('/')}/.caam_unwrap-{secrets.token_hex(6)}"
            quoted = shlex.quote(remote)
            try:
                ssh(args.ssh, f"cat > {quoted}", data=helper_bytes)
                ssh(args.ssh, f"chmod 700 {quoted}")
                result = ssh(args.ssh, quoted, data=blob, check=False)
                if result.returncode != 0:
                    detail = result.stderr.decode(errors="replace").strip()
                    raise RuntimeError(
                        "remote helper failed (rc=%d): %s\n"
                        "Check the prerequisites: root, /dev/caamkeys, and an execution-allowed "
                        "unit (stock noexec/insmod gates will reject the helper)."
                        % (result.returncode, detail)
                    )
                der = result.stdout
            finally:
                ssh(args.ssh, f"rm -f {quoted}", check=False)

        if not der:
            raise RuntimeError("remote helper returned no key material")
        try:
            key = serialization.load_der_private_key(der, password=None)
        except (TypeError, ValueError) as error:
            raise RuntimeError("unwrapped material is not a DER private key") from error
        if not isinstance(key, rsa.RSAPrivateKey) or key.key_size != 2048:
            raise RuntimeError("unwrapped key is not RSA-2048")
        recipient = key_recipient_id(key)
        if args.expect_recipient and recipient != args.expect_recipient.lower():
            raise RuntimeError(
                f"recipient mismatch: got {recipient}, expected {args.expect_recipient.lower()}"
            )
        try:
            write_private_key_exclusive(args.output, key)
        except FileExistsError as error:
            raise RuntimeError(f"refusing to overwrite existing file: {args.output}") from error
        print(f"recipient_id: {recipient}")
        print(f"wrote: {args.output}")
        return 0
    except (RuntimeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
