"""Download and verify the exact model and evaluation inputs for period-009."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import urllib.parse
import urllib.request

HOST = "https://huggingface.co"
LANGS = {"ja": "jpn_Jpan", "en": "eng_Latn", "zh": "zho_Hans"}
ASSETS = {
    "minicpm": ("models/openbmb/MiniCPM5-1B-GGUF", "5385560dd3e232bcc3577fd9442c332cad2facbd",
                ("MiniCPM5-1B-Q4_K_M.gguf",)),
    "gemma": ("models/ggml-org/embeddinggemma-2-GGUF", "6ea3e3a309d12a4779cfda98b8c19800d2d5da71",
              ("embeddinggemma-2-Q8_0.gguf",)),
    "fastembed": ("models/Qdrant/all-MiniLM-L6-v2-onnx", "d13954661f83248295ba75c1ed411eef3b7b936e",
                  ("model.onnx", "config.json", "tokenizer.json", "tokenizer_config.json",
                   "special_tokens_map.json", "vocab.txt", "README.md")),
    "minilm": ("models/sentence-transformers/all-MiniLM-L6-v2", "1110a243fdf4706b3f48f1d95db1a4f5529b4d41", None),
    "faq": ("datasets/mteb/JaGovFaqsRetrieval", "0726b2af53c907628067871e2e7c84e0d8e099c2",
            ("README.md", *(f"{part}/test-00000-of-00001.parquet" for part in ("corpus", "queries", "qrels")))),
    "jmteb": ("datasets/sbintuitions/JMTEB-lite", "dba1354c379431ce79b42e39df343978046fc032",
              ("README.md", "data/jaqket-corpus/corpus.parquet", "data/jaqket-query/test.parquet",
               "data/jaqket-query/validation.parquet", "data/jsts/test.parquet")),
    "miracl": ("datasets/mteb/MIRACLReranking", "d11a14c74e8bd448cedab0c1d9a720040535f228",
               ("README.md", *(f"{lang}-{part}/dev-00000-of-00001.parquet" for lang in LANGS
                               for part in ("corpus", "queries", "qrels", "top_ranked")))),
    "belebele": ("datasets/facebook/belebele", "7899cdfa4e1e0d733fd77c848e2c273cb1d32be2",
                 ("README.md", *(f"data/{locale}.jsonl" for locale in LANGS.values()))),
}
WEIGHT_HASHES = {
    "MiniCPM5-1B-Q4_K_M.gguf": "81b64d05a23b17b34c475f42b3e72fbde62d4b92cc34541f7a8031d0752deafa",
    "embeddinggemma-2-Q8_0.gguf": "2188ac1deca4b77dffefd603c2776a9d76d9d74ec01841392982ebb840b09135",
    "model.onnx": "bbd7b466f6d58e646fdc2bd5fd67b2f5e93c0b687011bd4548c420f7bd46f0c5",
    "model.safetensors": "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db",
}


def model_location(key, models, minilm):
    if key == "minilm":
        return minilm
    if key == "fastembed":
        return models / ("period-009-minilm-onnx-" + ASSETS[key][1][:7])
    return models


def identity(path, meta):
    size = path.stat().st_size
    sha = hashlib.sha256()
    blob = hashlib.sha1(f"blob {size}\0".encode())
    with path.open("rb") as f:
        for data in iter(lambda: f.read(4 << 20), b""):
            sha.update(data)
            if not meta.get("lfs"):
                blob.update(data)
    if size != meta["size"]:
        raise ValueError(f"size mismatch {path.name}: {size} != {meta['size']}")
    if meta.get("lfs"):
        if sha.hexdigest() != meta["lfs"]["sha256"]:
            raise ValueError(f"LFS SHA-256 mismatch: {path.name}")
    elif blob.hexdigest() != meta["blobId"]:
        raise ValueError(f"Git blob mismatch: {path.name}")
    if path.name in WEIGHT_HASHES and sha.hexdigest() != WEIGHT_HASHES[path.name]:
        raise ValueError(f"planned SHA-256 mismatch: {path.name}")
    return {"sha256": sha.hexdigest(), "bytes": size}


def jobs(key, root, models, minilm):
    repo, revision, wanted = ASSETS[key]
    with urllib.request.urlopen(f"{HOST}/api/{repo}/revision/{revision}?blobs=true", timeout=45) as response:
        metadata = json.load(response)
    if metadata["sha"] != revision:
        raise ValueError("Resolved revision differs from plan")
    files = {f["rfilename"]: f for f in metadata["siblings"]}
    if wanted is None:
        wanted = [p.relative_to(minilm).as_posix() for p in minilm.rglob("*")
                  if p.is_file() and p.relative_to(minilm).as_posix() in files]
        if "model.safetensors" not in wanted:
            raise FileNotFoundError("Missing pinned MiniLM safetensors")
    destination = model_location(key, models, minilm) if repo.startswith("models/") else root / key / revision
    for name in sorted(wanted):
        url = f"{HOST}/{repo.removeprefix('models/')}/resolve/{revision}/{urllib.parse.quote(name)}"
        yield key, name, revision, url, destination / name, files[name]


def acquire(job):
    key, name, revision, url, path, meta = job
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".period-009.partial")
        # Verify the temporary file before making it visible at the canonical path.
        subprocess.run(["curl.exe", "--fail", "--silent", "--show-error", "--location",
                        "--retry", "3", "--connect-timeout", "25", "--speed-time", "90",
                        "--speed-limit", "1024", "--output", str(part), url + "?download=true"],
                       check=True)
        identity(part, meta)
        part.replace(path)
    record = {"asset": key, "revision": revision, "file": name, "url": url, **identity(path, meta)}
    print(json.dumps(record), flush=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--minilm", required=True, type=Path)
    parser.add_argument("--assets", nargs="+", choices=ASSETS, default=list(ASSETS))
    parser.add_argument("--manifest", required=True, type=Path)
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=7) as pool:
        pending = [job for batch in pool.map(
            lambda key: list(jobs(key, args.cache, args.models, args.minilm)), args.assets) for job in batch]
        results = list(pool.map(acquire, pending))
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
