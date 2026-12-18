"""Build the portable Linux or Windows desktop distribution."""

import argparse
import hashlib
import io
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UV_VERSION = "0.13.10"
UV_WHEELS = {
    "linux-x64": (
        "uv-0.13.10-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
        "7cc9c41b43d583e34c781fd3446405b06e9c5fa2db468ce2a534d353db6429e5",
    ),
    "win-x64": (
        "uv-0.13.10-py3-none-win_amd64.whl",
        "d87b9cf8165f2b3cc596e856b5bf794da9cfad6d1b110ca9d87eed42a15b3684",
    ),
}


def bundle_uv(engine: Path, target: str) -> None:
    filename, digest = UV_WHEELS[target]
    url = f"https://files.pythonhosted.org/packages/py3/u/uv/{filename}"
    with urllib.request.urlopen(url, timeout=60) as response:
        wheel = response.read()
    if hashlib.sha256(wheel).hexdigest() != digest:
        raise ValueError(f"Checksum mismatch for {filename}")

    executable = "uv.exe" if target == "win-x64" else "uv"
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        binary = engine / executable
        binary.write_bytes(archive.read(f"uv-{UV_VERSION}.data/scripts/{executable}"))
        binary.chmod(0o755)
        for license_name in ("LICENSE-APACHE", "LICENSE-MIT"):
            license_text = archive.read(f"uv-{UV_VERSION}.dist-info/licenses/{license_name}")
            (engine / f"uv-{license_name}").write_bytes(license_text)


def build(target: str, output: Path) -> Path:
    name = f"Epubmaxxing-{target}"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".desktop-", dir=output) as staging:
        app = Path(staging) / name
        subprocess.run(
            ["dotnet", "publish", "ui/src/Epubmaxxing.csproj", "-c", "Release",
             "-r", target, "--self-contained", "-o", str(app)],
            cwd=ROOT, check=True,
        )
        engine = app / "engine"
        engine.mkdir()
        bundle_uv(engine, target)
        subprocess.run(
            ["uv", "build", "--no-sources", "--wheel", "--no-create-gitignore", "--out-dir", str(engine)],
            cwd=ROOT, check=True,
        )
        for extra in (("cpu", "cu132") if target == "linux-x64" else ("cpu",)):
            subprocess.run(
                ["uv", "export", "--locked", "--no-header", "--no-default-groups", "--no-emit-project",
                 "--extra", extra, "--format", "pylock.toml", "-q", "-o",
                 str(engine / f"pylock.{extra}.toml")],
                cwd=ROOT, check=True,
            )
        shutil.copyfile(ROOT / "LICENSE", app / "LICENSE.txt")
        shutil.copyfile(ROOT / "docs" / "DESKTOP.md", app / "START-HERE.txt")

        if target == "win-x64":
            archive = Path(staging) / f"{name}.zip"
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
                for path in app.rglob("*"):
                    if path.is_file():
                        bundle.write(path, path.relative_to(app.parent))
        else:
            archive = Path(staging) / f"{name}.tar.gz"
            with tarfile.open(archive, "w:gz") as bundle:
                bundle.add(app, arcname=name)
        return archive.replace(output / archive.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=UV_WHEELS)
    parser.add_argument("--output", type=Path, default=ROOT / "out" / "desktop")
    args = parser.parse_args()
    print(build(args.target, args.output.resolve()))
