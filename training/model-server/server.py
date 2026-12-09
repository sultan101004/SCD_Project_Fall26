"""Offline OpenAI-compatible inference for an operator-mounted, merged local checkpoint."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


class Message(BaseModel):
    role: Literal["system", "user"]
    content: Annotated[str, Field(min_length=1, max_length=50_000)]


class CompletionRequest(BaseModel):
    model: Annotated[str, Field(min_length=1, max_length=160)]
    messages: Annotated[list[Message], Field(min_length=2, max_length=2)]
    max_tokens: Annotated[int, Field(ge=1, le=400)] = 400
    temperature: Literal[0] = 0


def create_app(model_id: str, checkpoint: Path, load_model=None) -> FastAPI:
    slot = BoundedSemaphore(1)

    @asynccontextmanager
    async def lifespan(api: FastAPI) -> AsyncIterator[None]:
        if not checkpoint.is_dir() or not (checkpoint / "config.json").is_file():
            raise RuntimeError("Mount a merged local checkpoint containing config.json.")
        loader = load_model or load_cpu_model
        api.state.tokenizer, api.state.model, api.state.inference_mode = loader(checkpoint)
        yield

    api = FastAPI(title="Local rubric model", lifespan=lifespan)

    @api.get("/ready")
    def ready() -> dict[str, str]:
        return {"status": "ready", "model": model_id}

    @api.post("/v1/chat/completions")
    def complete(request: CompletionRequest) -> dict:
        if request.model != model_id:
            raise HTTPException(404, "The requested model is not mounted on this instance.")
        if [message.role for message in request.messages] != ["system", "user"]:
            raise HTTPException(422, "Supply a system message followed by a user message.")
        if not slot.acquire(blocking=False):
            raise HTTPException(429, "The local model is already processing a request.")
        try:
            tokenizer = api.state.tokenizer
            inputs = tokenizer.apply_chat_template(
                [message.model_dump() for message in request.messages],
                add_generation_prompt=True, tokenize=True, return_dict=True, return_tensors="pt",
            )
            prompt_tokens = inputs["input_ids"].shape[-1]
            if prompt_tokens + request.max_tokens > 4096:
                raise HTTPException(422, "The prompt and completion exceed 4096 tokens.")
            with api.state.inference_mode():
                output = api.state.model.generate(
                    **inputs, max_new_tokens=request.max_tokens, do_sample=False,
                    pad_token_id=(
                        tokenizer.eos_token_id if tokenizer.pad_token_id is None else tokenizer.pad_token_id
                    ),
                )
            generated = output[0][prompt_tokens:]
            return {
                "model": model_id, "choices": [{"message": {
                    "role": "assistant", "content": tokenizer.decode(generated, skip_special_tokens=True),
                }}], "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": len(generated),
                              "total_tokens": prompt_tokens + len(generated)},
            }
        finally:
            slot.release()

    return api


def load_cpu_model(path: Path):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        path, local_files_only=True, trust_remote_code=False,
    )
    model = AutoModelForCausalLM.from_pretrained(
        path, local_files_only=True, trust_remote_code=False, use_safetensors=True,
        dtype=torch.float32,
    )
    return tokenizer, model.eval(), torch.inference_mode


app = create_app(os.environ.get("MODEL_ID", "rubric-local"), Path("/model"))
