"""Owned loopback embedding servers and an identical HTTP timing boundary."""
import argparse
import base64
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from time import perf_counter, sleep

import numpy as np

from assets import ASSETS, model_location


class Client:
    def __init__(self, port):
        self.connection = HTTPConnection("127.0.0.1", port, timeout=180)

    def call(self, path, data=None):
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8") if data is not None else None
        self.connection.request("POST" if body is not None else "GET", path, body,
                                {"Content-Type": "application/json"})
        response = self.connection.getresponse()
        output = json.loads(response.read())
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} on {path}: {json.dumps(output, ensure_ascii=False)[:1500]}")
        return output

    def embed(self, inputs, encoding="base64"):
        result = self.call("/v1/embeddings", {"input": inputs, "encoding_format": encoding})
        items = result["data"]
        if [r["index"] for r in items] != list(range(len(inputs))):
            raise ValueError("Embedding row count or order changed")
        rows = [np.frombuffer(base64.b64decode(r["embedding"], validate=True), dtype="<f4")
                if isinstance(r["embedding"], str) else r["embedding"] for r in items]
        vectors = np.asarray(rows, dtype=np.float32)
        if vectors.ndim != 2 or not np.isfinite(vectors).all():
            raise ValueError("Expected finite float32 vectors")
        if (np.linalg.norm(vectors, axis=1) == 0).any():
            raise ValueError("Zero embedding vector")
        return vectors, result.get("usage", {})


def python_backend(model, location, device):
    if model == "minilm":
        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(8)
        torch.set_num_interop_threads(1)
        if device == "gpu" and not torch.cuda.is_available():
            raise RuntimeError(f"CUDA unavailable for this PyTorch build: {torch.__version__}")
        st = SentenceTransformer(str(location.resolve()), device="cuda:0" if device == "gpu" else "cpu",
                                 local_files_only=True)
        if st.max_seq_length != 256:
            raise ValueError(f"Unexpected Sentence Transformers cap: {st.max_seq_length}")

        def embed(texts):
            return st.encode(texts, batch_size=len(texts), show_progress_bar=False,
                             convert_to_numpy=True, normalize_embeddings=True)

        return embed
    if device != "cpu":
        raise ValueError("The FastEmbed profile uses CPUExecutionProvider")
    from fastembed import TextEmbedding

    fe = TextEmbedding(model_name="sentence-transformers/all-MiniLM-L6-v2", threads=8,
                       providers=["CPUExecutionProvider"], specific_model_path=str(location.resolve()),
                       local_files_only=True)

    def embed(texts):
        return np.asarray(list(fe.embed(texts, batch_size=len(texts), parallel=None)), dtype=np.float32)

    return embed


def serve(port, embed):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def output(self, status, value):
            body = json.dumps(value, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            self.output(200 if self.path == "/health" else 404, {"status": "ok"})

        def do_POST(self):
            if self.path != "/v1/embeddings":
                self.output(404, {"error": "unknown endpoint"})
                return
            try:
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                vectors = embed(request["input"])
                encode = request.get("encoding_format") == "base64"
                rows = [{"object": "embedding", "index": i,
                         "embedding": base64.b64encode(vec.astype("<f4", copy=False)).decode("ascii")
                         if encode else vec.tolist()} for i, vec in enumerate(vectors)]
                self.output(200, {"object": "list", "data": rows})
            except Exception as exc:
                self.output(500, {"error": str(exc)})

    with HTTPServer(("127.0.0.1", port), Handler) as server:
        server.serve_forever()


@contextmanager
def launch(args, model, device, logfile, *, quality=False, monitor=None):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    location = model_location(model, args.models, args.minilm)
    if model in ("minicpm", "gemma"):
        limit = "8192" if quality else "2048"
        slots, context = ("32", "16384") if quality else ("8", "4096")
        command = [str(args.runtime / "llama-server.exe"), "--model", str(location / ASSETS[model][2][0]),
                   "--host", "127.0.0.1", "--port", str(port), "--embedding", "--no-cache-prompt",
                   "--embd-normalize", "2", "--ctx-size", context, "--batch-size", limit,
                   "--ubatch-size", limit, "--parallel", slots, "-t", "8", "-tb", "8",
                   "--device", "CUDA0" if device == "gpu" else "none",
                   "-ngl", "all" if device == "gpu" else "0"]
        if model == "minicpm":
            command += ["--pooling", "last"]
    else:
        command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                   "--port", str(port), "--model", model, "--location", str(location),
                   "--device", device]
    env = os.environ.copy()
    env.update(HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false", OMP_NUM_THREADS="8", MKL_NUM_THREADS="8")
    if model == "minilm" and getattr(args, "torch_overlay", None):
        env["PYTHONPATH"] = str(args.torch_overlay)
    # Prevent inherited profiles from changing the effective llama.cpp arguments.
    env = {key: value for key, value in env.items() if not key.upper().startswith("LLAMA_ARG_")}
    logfile.parent.mkdir(parents=True, exist_ok=True)
    with logfile.open("wb") as output:
        start = perf_counter()
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, env=env, stdin=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        client = Client(port)
        try:
            if monitor is not None:
                monitor.start(process.pid)
            while True:
                if process.poll() is not None:
                    raise RuntimeError(f"{model}/{device} exited with {process.returncode}; see {logfile.name}")
                try:
                    if client.call("/health")["status"] == "ok":
                        break
                except (OSError, ValueError, RuntimeError):
                    client.connection.close()
                if perf_counter() - start > 180:
                    raise TimeoutError(f"{model}/{device} startup timed out")
                sleep(0.15)
            yield client, perf_counter() - start, command
        finally:
            client.connection.close()
            if monitor is not None:
                monitor.stop()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--model", choices=("minilm", "fastembed"), required=True)
    p.add_argument("--location", type=Path, required=True)
    p.add_argument("--device", choices=("cpu", "gpu"), required=True)
    args = p.parse_args()
    serve(args.port, python_backend(args.model, args.location, args.device))


if __name__ == "__main__":
    main()
