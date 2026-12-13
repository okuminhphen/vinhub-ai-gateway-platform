"""Encoder câu: intfloat/multilingual-e5-small, chế độ B1 (nối cả request, cắt ở 512 token), mean pooling, chuẩn hóa L2.

Nạp tiết kiệm RAM (meta device + mmap state_dict). Tùy chọn chạy 12 lớp Transformer bằng ONNX Runtime
(giữ bảng từ vựng ở torch để không phải nhân đôi RAM).
"""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

from .. import paths

paths.setup_cache_env()

import torch  # noqa: E402

paths.enforce_torch_threads()  # ngay sau import, trước mọi forward

ALLOW_PATTERNS = ["config.json", "pytorch_model.bin", "model.safetensors", "tokenizer*", "sentencepiece*",
                  "special_tokens_map.json", "vocab*", "merges.txt"]


def load_hf_encoder(hf_model: str, revision: str | None = None):
    from huggingface_hub import snapshot_download
    from transformers import AutoConfig, AutoModel, AutoTokenizer

    paths.enforce_torch_threads()
    try:
        snap = Path(snapshot_download(hf_model, revision=revision, allow_patterns=ALLOW_PATTERNS, local_files_only=True))
    except Exception:
        snap = Path(snapshot_download(hf_model, revision=revision, allow_patterns=ALLOW_PATTERNS))
    tok = AutoTokenizer.from_pretrained(snap)
    tok.model_max_length = 10**9

    bin_path = snap / "pytorch_model.bin"
    if bin_path.exists():
        cfg = AutoConfig.from_pretrained(snap)
        with torch.device("meta"):
            model = AutoModel.from_config(cfg)
        sd = torch.load(bin_path, map_location="cpu", weights_only=True, mmap=True)
        model.load_state_dict(sd, strict=False, assign=True)
        emb = getattr(model, "embeddings", None)
        if emb is not None:
            if hasattr(emb, "position_ids") and emb.position_ids.device.type == "meta":
                emb.register_buffer("position_ids",
                                    torch.arange(cfg.max_position_embeddings, dtype=torch.long).expand((1, -1)),
                                    persistent=False)
            if hasattr(emb, "token_type_ids") and emb.token_type_ids.device.type == "meta":
                emb.register_buffer("token_type_ids",
                                    torch.zeros((1, cfg.max_position_embeddings), dtype=torch.long), persistent=False)
    else:
        model = AutoModel.from_pretrained(snap, torch_dtype=torch.float32)
    model.eval()
    return tok, model


class _OnnxSplitEncoder:
    """12 lớp Transformer qua ONNX Runtime; bảng từ vựng vẫn ở torch (mmap)."""

    def __init__(self, onnx_path: Path, torch_encoder: Any, num_threads: int = 1) -> None:
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.intra_op_num_threads = int(num_threads)
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.sess = ort.InferenceSession(str(onnx_path), sess_options=so, providers=["CPUExecutionProvider"])
        self.word_emb = torch_encoder.embeddings.word_embeddings

    def __call__(self, input_ids: torch.Tensor, attention_mask: torch.Tensor, **_: Any):
        with torch.inference_mode():
            w = self.word_emb(input_ids).float().cpu().numpy()
        out = self.sess.run(["last_hidden_state"],
                            {"inputs_embeds": w, "attention_mask": attention_mask.cpu().numpy().astype(np.int64)})[0]
        return SimpleNamespace(last_hidden_state=torch.from_numpy(out))


def export_onnx(torch_encoder: Any, onnx_path: Path) -> Path:
    """Xuất phần Transformer (vào inputs_embeds) sang ONNX fp32, opset 17."""
    onnx_path.parent.mkdir(parents=True, exist_ok=True)

    class _Wrap(torch.nn.Module):
        def __init__(self, e):
            super().__init__()
            self.e = e

        def forward(self, inputs_embeds, attention_mask):
            return self.e(inputs_embeds=inputs_embeds, attention_mask=attention_mask).last_hidden_state

    ids = torch.tensor([[0] + [100] * 30 + [2]], dtype=torch.long)
    with torch.inference_mode():
        emb = torch_encoder.embeddings.word_embeddings(ids).clone()
    torch.onnx.export(_Wrap(torch_encoder).eval(), (emb, torch.ones_like(ids)), str(onnx_path),
                      input_names=["inputs_embeds", "attention_mask"], output_names=["last_hidden_state"],
                      dynamic_axes={"inputs_embeds": {0: "b", 1: "s"}, "attention_mask": {0: "b", 1: "s"},
                                    "last_hidden_state": {0: "b", 1: "s"}},
                      opset_version=17, do_constant_folding=False, dynamo=False)
    return onnx_path


class SentenceEncoder:
    """Mã hóa một chuỗi thành vector 384 chiều (mean pooling, chuẩn hóa L2), chế độ B1."""

    def __init__(self, hf_model: str, max_length: int = 512, prefix: str = "query: ", pooling: str = "mean",
                 revision: str | None = None, backend: str = "torch", onnx_path: Path | None = None) -> None:
        t0 = time.perf_counter()
        self.hf_model, self.max_length, self.prefix, self.pooling = hf_model, int(max_length), prefix, pooling
        self.tokenizer, torch_enc = load_hf_encoder(hf_model, revision=revision)
        self.hidden_size = int(torch_enc.config.hidden_size)
        self.pad_id = self.tokenizer.pad_token_id if self.tokenizer.pad_token_id is not None else 0
        self.sep_id = self.tokenizer.sep_token_id
        self.backend = backend
        if backend == "onnx":
            p = onnx_path or (paths.ARTIFACTS / "onnx" / f"{hf_model.split('/')[-1]}_fp32.onnx")
            if not p.exists():
                export_onnx(torch_enc, p)
            self.encoder: Any = _OnnxSplitEncoder(p, torch_enc, num_threads=paths.NUM_THREADS)
        else:
            self.encoder = torch_enc
        self.load_time_s = time.perf_counter() - t0

    def count_tokens(self, text: str) -> int:
        return len(self.tokenizer.encode(text, truncation=False, add_special_tokens=True))

    def sequence_b1(self, text: str) -> list[int]:
        ids = self.tokenizer.encode(text, truncation=False, add_special_tokens=True)
        if len(ids) > self.max_length:
            return ids[: self.max_length - 1] + [self.sep_id]
        return ids

    def encode_sequences(self, seqs: list[list[int]], *, limit_padding: bool = False) -> np.ndarray:
        """[n, hidden]; mỗi dòng đã chuẩn hóa L2 (vector 0 giữ nguyên)."""
        if not seqs:
            return np.zeros((0, self.hidden_size), dtype=np.float32)
        out = np.zeros((len(seqs), self.hidden_size), dtype=np.float32)
        order = sorted(range(len(seqs)), key=lambda i: len(seqs[i]))
        with torch.inference_mode():
            start = 0
            while start < len(order):
                end = min(start + 16, len(order))
                if limit_padding:
                    max_length = 2 * len(seqs[order[start]])
                    # Attention cost grows with padded length. Keep long prompts out of short groups.
                    while end > start + 1 and len(seqs[order[end - 1]]) > max_length:
                        end -= 1
                idx = order[start:end]
                max_l = len(seqs[idx[-1]])
                inp = torch.full((len(idx), max_l), self.pad_id, dtype=torch.long)
                msk = torch.zeros((len(idx), max_l), dtype=torch.long)
                for k, i in enumerate(idx):
                    inp[k, :len(seqs[i])] = torch.tensor(seqs[i], dtype=torch.long)
                    msk[k, :len(seqs[i])] = 1
                h = self.encoder(input_ids=inp, attention_mask=msk).last_hidden_state
                if self.pooling == "cls":
                    pooled = h[:, 0]
                else:
                    masked = h.masked_fill(~msk[..., None].bool(), 0.0)
                    pooled = masked.sum(dim=1) / msk.sum(dim=1)[..., None].clamp(min=1e-9)
                arr = pooled.cpu().numpy().astype(np.float32)
                for k, i in enumerate(idx):
                    v = arr[k]
                    n = float(np.linalg.norm(v))
                    out[i] = v / n if n > 0 else v
                start = end
        return out

    def encode_text(self, text: str) -> np.ndarray:
        return self.encode_sequences([self.sequence_b1(text)])[0]
