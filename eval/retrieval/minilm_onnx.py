"""Optional loopback-only MiniLM adapter used to validate hybrid retrieval on CPU.

Use approved local copies of the published tokenizer.json and quantized ONNX
weights from sentence-transformers/all-MiniLM-L6-v2. Install onnxruntime and
tokenizers into an evaluation environment first. The project default remains
Ollama; this runner downloads nothing and sends submitted text nowhere.
"""

import argparse
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


class EmbedBody(BaseModel):
    model: str
    input: Annotated[list[str], Field(min_length=1, max_length=100)]


def create_app(model_path: Path, tokenizer_path: Path, model_id: str, threads: int = 2) -> FastAPI:
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
    inputs = {item.name for item in session.get_inputs()}
    app = FastAPI(title="Local MiniLM evaluation")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ready", "model": model_id, "backend": "onnxruntime CPU"}

    @app.post("/api/embed")
    def embed(body: EmbedBody) -> dict[str, list[list[float]]]:
        if body.model != model_id:
            raise HTTPException(status_code=422, detail="Use the model ID supplied when starting this benchmark.")
        # The repository adds task prefixes for Nomic. MiniLM's model card uses plain text.
        texts = [text.removeprefix("search_document: ").removeprefix("search_query: ") for text in body.input]
        rows = tokenizer.encode_batch(texts)
        mask = np.array([row.attention_mask for row in rows], dtype=np.int64)
        feed = {
            "input_ids": np.array([row.ids for row in rows], dtype=np.int64),
            "attention_mask": mask,
            "token_type_ids": np.array([row.type_ids for row in rows], dtype=np.int64),
        }
        tokens = session.run(None, {key: value for key, value in feed.items() if key in inputs})[0]
        pooled = (tokens * mask[:, :, None]).sum(axis=1) / np.maximum(mask.sum(axis=1, keepdims=True), 1)
        # Knowledge's existing embedding client performs L2 normalization on return.
        return {"embeddings": pooled.tolist()}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--port", type=int, default=18154)
    parser.add_argument("--threads", type=int, choices=(1, 2, 3, 4), default=2)
    options = parser.parse_args()
    uvicorn.run(
        create_app(options.model, options.tokenizer, options.model_id, threads=options.threads),
        host="127.0.0.1",
        port=options.port,
    )


if __name__ == "__main__":
    main()
