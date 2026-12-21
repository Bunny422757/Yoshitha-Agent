"""Install an allowlisted public ONNX model in the ignored local model directory."""
import argparse
import hashlib
import json
import os
import ssl
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import ProxyHandler, HTTPSHandler, build_opener

import truststore

MODELS = {
    "e5-small": ("Xenova/multilingual-e5-small", "761b726dd34fb83930e26aab4e9ac3899aa1fa78",
                 "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
                 "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
    "minilm": ("Xenova/paraphrase-multilingual-MiniLM-L12-v2", "2c4055b12046f11709e9df2c122e59ffbdc2f900",
               "66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc",
               "b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441"),
}
MODEL_ROOT = Path(__file__).resolve().parents[3] / ".local" / "embeddings"


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(opener, url, target, expected):
    if target.is_file() and checksum(target) == expected:
        return
    with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        pending = Path(temp.name)
    try:
        with opener.open(url, timeout=30) as response, pending.open("wb") as stream:
            total = 0
            while block := response.read(1024 * 1024):
                total += len(block)
                if total > 200 * 1024 * 1024:
                    raise ValueError("The model file exceeded its download size limit")
                stream.write(block)
        if checksum(pending) != expected:
            raise ValueError("The model file did not match the pinned SHA-256 digest")
        os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=MODELS, nargs="?", default="e5-small")
    args = parser.parse_args()
    repo, revision, model_hash, tokenizer_hash = MODELS[args.name]
    target = MODEL_ROOT / args.name
    target.mkdir(parents=True, exist_ok=True)
    tls = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    opener = build_opener(ProxyHandler(), HTTPSHandler(context=tls))
    base = f"https://huggingface.co/{repo}/resolve/{revision}/"
    fetch(opener, base + "onnx/model_quantized.onnx", target / "model.onnx", model_hash)
    fetch(opener, base + "tokenizer.json", target / "tokenizer.json", tokenizer_hash)
    (target / "artifact.json").write_text(json.dumps({"repo": repo, "revision": revision}), encoding="utf-8")
    print(f"Verified {args.name} model and tokenizer in {target}")


if __name__ == "__main__":
    main()
