"""Check that a merged checkpoint matches the Section E training export."""
import argparse
import hashlib
import json
from pathlib import Path

MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
REVISION = "989aa7980e4cf806f80c7fef2b1adb7bc71aa306"


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("training_data", type=Path)
    parser.add_argument("checkpoint", type=Path)
    args = parser.parse_args()
    root = args.checkpoint
    try:
        settings = json.loads((root / "settings.json").read_text())
        expected = {"base_model": MODEL, "revision": REVISION, "rank": 8, "target_modules": ["q_proj", "v_proj"],
                    "training_sha256": sha256(args.training_data)}
        if any(settings.get(key) != value for key, value in expected.items()) or settings.get("precision") not in ("bf16", "fp16"):
            raise ValueError("Training settings differ from the pinned LoRA configuration or dataset checksum.")
        if not isinstance(settings.get("train_rows"), int) or not isinstance(settings.get("validation_rows"), int):
            raise TypeError("Training row counts are missing.")
        if settings["train_rows"] + settings["validation_rows"] < 300 or min(settings["train_rows"], settings["validation_rows"]) < 1:
            raise ValueError("Expected at least 300 examples across grouped training and validation.")
        merged = root / "merged"
        weights = sorted(merged.glob("*.safetensors"))
        config = json.loads((merged / "config.json").read_text())
        if config.get("model_type") != "qwen2" or config.get("quantization_config") is not None:
            raise ValueError("The merged model must be an unquantized Qwen2 checkpoint.")
        if not weights or not (root / "adapter" / "adapter_model.safetensors").is_file():
            raise ValueError("Merged weights and the saved LoRA adapter are required.")
        if not (merged / "tokenizer_config.json").is_file():
            raise ValueError("The merged checkpoint has no tokenizer configuration.")
        files = {str(path.relative_to(root)): sha256(path) for path in sorted(merged.iterdir()) if path.is_file()}
        print(json.dumps({"settings": settings, "settings_sha256": sha256(root / "settings.json"),
                          "merged_files_sha256": files}, indent=2))
    except (OSError, ValueError, TypeError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
