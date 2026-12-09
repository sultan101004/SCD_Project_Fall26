import asyncio
import importlib.util
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest


def factory():
    file = Path(__file__).resolve().parents[1] / "model-server" / "server.py"
    spec = importlib.util.spec_from_file_location("rubric_model_test_server", file)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.create_app


def test_checkpoint_contract_and_response_without_claiming_real_inference(tmp_path):
    create_app = factory()
    tokenizer = SimpleNamespace(
        apply_chat_template=lambda *args, **kwargs: {"input_ids": SimpleNamespace(shape=(1, 2))},
        decode=lambda *args, **kwargs: "Synthetic model test response.",
        pad_token_id=0,
        eos_token_id=1,
    )
    fake = SimpleNamespace(generate=lambda **_: [[11, 12, 13]])
    api = create_app("fixture", tmp_path, lambda path: (tokenizer, fake, nullcontext))

    async def run() -> None:
        with pytest.raises(RuntimeError, match="Mount a merged"):
            async with api.router.lifespan_context(api):
                pass
        (tmp_path / "config.json").write_text("{}")
        async with (
            api.router.lifespan_context(api),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://test") as client,
        ):
            assert (await client.get("/ready")).json()["model"] == "fixture"
            request = {"model": "fixture", "messages": [
                {"role": "system", "content": "instruction"},
                {"role": "user", "content": "data"},
            ]}
            response = await client.post("/v1/chat/completions", json=request)
            assert response.status_code == 200
            assert response.json()["usage"] == {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}
            assert (await client.post("/v1/chat/completions", json=request | {"model": "other"})).status_code == 404

    asyncio.run(run())
