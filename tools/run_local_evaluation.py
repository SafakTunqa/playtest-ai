"""Run a local-only Qwen3 evaluation using a preverified llama.cpp server build."""
import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx


MODEL_SHA256 = "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a"


@contextmanager
def start_local(executable, weights):
    with weights.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != MODEL_SHA256:
            raise ValueError("Expected the pinned Qwen3-1.7B-Q8_0.gguf")
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        port = candidate.getsockname()[1]
    token = secrets.token_hex(32)
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "TEMP", "TMP", "USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "WINDIR"}}
    with TemporaryDirectory(prefix="playtest-qwen-") as folder:
        key = Path(folder) / "api-key"
        key.write_text(token, encoding="ascii")
        flags = [executable, "--offline", "--model", weights, "--alias", "Qwen3-1.7B-Q8_0",
                 "--host", "127.0.0.1", "--port", str(port), "--api-key-file", key, "--no-webui",
                 "--no-warmup", "--threads", "5", "--parallel", "1", "--ctx-size", "2048",
                 "--gpu-layers", "0", "--jinja", "--reasoning-budget", "0",
                 "--chat-template-kwargs", '{"enable_thinking":false}']
        with (Path(folder) / "model.log").open("wb") as log:
            process = subprocess.Popen(flags, env=env, stderr=log, stdout=log, stdin=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                                  headers={"Authorization": "Bearer " + token}, timeout=2) as client:
                    for _ in range(120):
                        if process.poll() is not None:
                            raise RuntimeError("llama-server failed to start")
                        try:
                            if client.get("/health").status_code == 200:
                                break
                        except httpx.HTTPError:
                            pass
                        time.sleep(0.5)
                    else:
                        raise TimeoutError("Local model never became ready")
                yield port, token
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=15)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists. Supply a new output file.")
    with start_local(args.server.resolve(), args.weights.resolve()) as (port, token):
        subprocess.run([sys.executable, "-B", "-u", "-m", "tools.model_evaluation", "--backend", "local",
                        "--port", str(port), "--output", str(args.output.resolve())],
                       env={**os.environ, "EVAL_LOCAL_TOKEN": token}, check=True, timeout=1200)


if __name__ == "__main__":
    main()
