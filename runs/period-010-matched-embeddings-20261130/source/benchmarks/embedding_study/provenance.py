"""Verify pinned assets and record the installed Python inference runtimes."""
import argparse
from importlib import metadata
from pathlib import Path
import sys

from assets import ASSETS, model_location
from collect import digest, load, save


def verify_assets(args):
    receipt = load(args.run / "configs/assets.json")
    actual = set()
    for row in receipt:
        key, name = row["asset"], row["file"]
        repository, revision, expected = ASSETS[key]
        if row["revision"] != revision or (expected is not None and name not in expected):
            raise ValueError(f"Asset is outside the pinned configuration: {key}/{name}")
        identity = key, name
        if identity in actual:
            raise ValueError(f"Duplicate asset: {key}/{name}")
        actual.add(identity)
        root = (args.data / key / revision if repository.startswith("datasets/") else
                model_location(key, args.models, args.minilm)).resolve()
        path = (root / name).resolve()
        if not path.is_relative_to(root) or path.stat().st_size != row["bytes"] or digest(path) != row["sha256"]:
            raise ValueError(f"Asset identity changed: {key}/{name}")
    expected_assets = {(key, name) for key, (_, _, files) in ASSETS.items() for name in (files or ())}
    if not expected_assets.issubset(actual) or ("minilm", "model.safetensors") not in actual:
        raise ValueError("The asset receipt is missing input files")
    return len(actual)


def distribution_fingerprint(distribution):
    files = {}
    for entry in distribution.files or ():
        path = Path(entry)
        if path.name == "RECORD" or path.suffix.lower() in (".dll", ".pyd"):
            files[entry.as_posix()] = digest(distribution.locate_file(entry))
    if not any(Path(name).name == "RECORD" for name in files):
        raise ValueError(f"Missing installed RECORD for {distribution.metadata['Name']}")
    return {"version": distribution.version, "sha256": files}


def python_fingerprints(torch_overlay):
    overlay = {dist.metadata["Name"].lower(): dist for dist in metadata.distributions(path=[str(torch_overlay)])}
    base = Path(sys._base_executable)
    binaries = {"venv_launcher": digest(Path(sys.executable)), "base_executable": digest(base)}
    binaries.update({file.name: digest(file) for file in sorted(base.parent.glob("python*.dll"))})
    dependencies = {name: distribution_fingerprint(metadata.distribution(name)) for name in
                    ("sentence-transformers", "transformers", "fastembed", "onnxruntime", "tokenizers", "numpy")}
    dependencies["torch-overlay"] = distribution_fingerprint(overlay["torch"])
    return {"python_version": sys.version, "python_binaries_sha256": binaries, "distributions": dependencies}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("run", "data", "models", "minilm", "torch-overlay"):
        parser.add_argument("--" + flag, type=Path, required=True)
    args = parser.parse_args()
    count = verify_assets(args)
    result = python_fingerprints(args.torch_overlay)
    path = args.run / "configs/python_runtime_fingerprints.json"
    if path.is_file() and load(path) != result:
        raise ValueError("Installed runtime fingerprints differ from the saved observation")
    if not path.is_file():
        save(path, result)
    print(f"Verified {count} pinned files and fingerprinted {len(result['distributions'])} Python packages")


if __name__ == "__main__":
    main()
