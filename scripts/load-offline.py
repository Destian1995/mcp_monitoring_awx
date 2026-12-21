"""Verify and load the bundled linux/amd64 container images without a registry."""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
OFFLINE = ROOT / "offline"


def sha256_file(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def verify_bundle() -> dict:
    verified = set()
    for line in (OFFLINE / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        expected, relative = line.split("  ", 1)
        path = (ROOT / relative).resolve()
        if not path.is_relative_to(OFFLINE) or not path.is_file():
            raise RuntimeError(f"Bundled file missing or invalid: {relative}")
        if sha256_file(path) != expected:
            raise RuntimeError(f"SHA-256 verification failed: {relative}")
        verified.add(relative)

    if "offline/artifacts.json" not in verified:
        raise RuntimeError("Offline artifact manifest is not verified")
    manifest = json.loads((OFFLINE / "artifacts.json").read_text(encoding="utf-8"))
    for image in manifest["images"]:
        if not image["parts"] or not set(image["parts"]).issubset(verified):
            raise RuntimeError(f"Missing verified archive parts for {image['image']}")
    print(f"Offline bundle verified: {len(verified)} files", flush=True)
    return manifest


def image_id(reference: str) -> str:
    result = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", reference],
        capture_output=True, text=True, check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def load_image(image: dict) -> None:
    reference = image["image"]
    if image_id(reference) == image["image_id"]:
        print(f"Using verified local image: {reference}", flush=True)
        return

    print(f"Loading offline image: {reference}", flush=True)
    with subprocess.Popen(["docker", "load"], stdin=subprocess.PIPE) as process:
        assert process.stdin is not None
        try:
            with process.stdin:
                for part in image["parts"]:
                    with (ROOT / part).open("rb") as source:
                        shutil.copyfileobj(source, process.stdin, length=1024 * 1024)
        except BrokenPipeError:
            pass
        if process.wait() != 0:
            raise RuntimeError(f"Docker could not load {reference}")

    if image_id(reference) != image["image_id"]:
        raise RuntimeError(f"Loaded image ID does not match the offline manifest: {reference}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true", help="Verify archive parts without Docker")
    args = parser.parse_args()
    manifest = verify_bundle()
    if args.verify_only:
        return

    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("This offline bundle requires Linux x86_64 (amd64)")
    for image in manifest["images"]:
        load_image(image)


if __name__ == "__main__":
    main()
