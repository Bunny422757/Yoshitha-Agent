import asyncio
import os
from hashlib import sha256
from pathlib import Path

from app.knowledge.text import digest


class CpuEncoder:
    def __init__(self, path: Path, family="e5"):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.family = family
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("<pad>") or self.tokenizer.token_to_id("[PAD]") or 0)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        model = path / "model.onnx"
        with model.open("rb") as stream:
            checksum = sha256()
            while block := stream.read(1024 * 1024):
                checksum.update(block)
        self.identity = f"{family}:onnx:{checksum.hexdigest()[:20]}:{digest((path / 'tokenizer.json').read_bytes())[:12]}"
        self.session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
        self.inputs = {item.name for item in self.session.get_inputs()}
        self.slots = asyncio.Semaphore(1)

    def encode(self, values: list[str], query=False) -> list[list[float]]:
        import numpy as np

        if not values:
            return []
        prefix = ("query: " if query else "passage: ") if self.family == "e5" else ""
        output = []
        for start in range(0, len(values), 16):
            tokens = self.tokenizer.encode_batch([prefix + value for value in values[start:start + 16]])
            mask = np.array([row.attention_mask for row in tokens], dtype=np.int64)
            tensors = {"input_ids": np.array([row.ids for row in tokens], dtype=np.int64), "attention_mask": mask,
                       "token_type_ids": np.array([row.type_ids for row in tokens], dtype=np.int64)}
            hidden = self.session.run(None, {key: value for key, value in tensors.items() if key in self.inputs})[0]
            vectors = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True).clip(min=1) if hidden.ndim == 3 else hidden
            if vectors.shape[1] != 384 or not np.isfinite(vectors).all():
                raise ValueError("Unexpected embedding shape or values")
            output.extend((vectors / np.linalg.norm(vectors, axis=1, keepdims=True).clip(min=1e-9)).tolist())
        return output

    async def embed(self, values: list[str], query=False) -> list[list[float]]:
        async with self.slots:
            task = asyncio.create_task(asyncio.to_thread(self.encode, values, query))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                # Finish the bounded batch before admitting another CPU job.
                await asyncio.gather(task, return_exceptions=True)
                raise


def local_encoder():
    configured = os.getenv("YA_KNOWLEDGE_MODEL_DIR")
    mounted = Path("/opt/knowledge-models/e5-small")
    native = Path(__file__).resolve().parents[3] / ".local" / "embeddings" / "e5-small"
    path = Path(configured) if configured else mounted if mounted.is_dir() else native
    if not (path / "model.onnx").is_file() or not (path / "tokenizer.json").is_file():
        if configured:
            raise ValueError("Configured knowledge model directory is incomplete")
        return None
    family = os.getenv("YA_KNOWLEDGE_MODEL_FAMILY", "e5")
    if family not in {"e5", "minilm"}:
        raise ValueError("Unsupported knowledge model family")
    return CpuEncoder(path, family)
