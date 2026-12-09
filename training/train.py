"""Train a LoRA adapter on the labelled training set using a CUDA worker."""

import argparse
import hashlib
import json
from pathlib import Path

import torch
from datasets import Dataset
from peft import LoraConfig, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    Trainer,
    TrainingArguments,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("training_data", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct")
    parser.add_argument("--revision", required=True, help="Pinned Hugging Face model revision")
    parser.add_argument("--epochs", type=float, default=2)
    parser.add_argument("--smoke", action="store_true", help="Run one optimizer step without exporting a model")
    args = parser.parse_args()
    if not torch.cuda.is_available():
        raise SystemExit("Run LoRA training on a CUDA worker.")

    data = args.training_data.read_bytes()
    rows = [json.loads(line) for line in data.splitlines() if line.strip()]
    if len(rows) < 300:
        raise SystemExit("Export at least 300 labelled training examples first.")
    bf16 = torch.cuda.is_bf16_supported(including_emulation=False)
    precision = "bf16" if bf16 else "fp16"
    print(f"Training on {torch.cuda.get_device_name()} with {precision} mixed precision.", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(args.model, revision=args.revision)
    model = AutoModelForCausalLM.from_pretrained(
        args.model, revision=args.revision, dtype=torch.bfloat16 if bf16 else torch.float16,
    )
    model = get_peft_model(model, LoraConfig(
        task_type="CAUSAL_LM", r=8, lora_alpha=16, lora_dropout=0.05, target_modules=["q_proj", "v_proj"],
    ))
    model.config.use_cache = False

    train_rows = []
    validation_rows = []
    for row in rows:
        messages = row["messages"]
        prompt = tokenizer.apply_chat_template(
            messages[:-1], tokenize=True, add_generation_prompt=True, return_dict=False,
        )
        full = tokenizer.apply_chat_template(messages, tokenize=True, return_dict=False)
        if full[:len(prompt)] != prompt or len(full) > 4096:
            raise ValueError(f"Unsupported prompt prefix or sequence length for {row['idea_id']}")
        encoded = {
            "input_ids": full,
            "attention_mask": [1] * len(full),
            "labels": [-100] * len(prompt) + full[len(prompt):],
        }
        group = hashlib.sha256(row["idea_id"].encode()).digest()[0]
        (validation_rows if group < 26 else train_rows).append(encoded)
    if not train_rows or not validation_rows:
        raise ValueError("A grouped training split needs examples in both sets.")

    training = TrainingArguments(
        output_dir=str(args.output_dir),
        learning_rate=2e-4,
        per_device_train_batch_size=1,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=8,
        num_train_epochs=args.epochs,
        bf16=bf16,
        fp16=not bf16,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        max_steps=1 if args.smoke else -1,
        eval_strategy="no" if args.smoke else "epoch",
        save_strategy="no" if args.smoke else "epoch",
        logging_steps=5,
        report_to="none",
        seed=42,
    )
    trainer = Trainer(
        model=model, args=training, train_dataset=Dataset.from_list(train_rows),
        eval_dataset=Dataset.from_list(validation_rows),
        data_collator=DataCollatorForSeq2Seq(tokenizer, padding=True, label_pad_token_id=-100),
    )
    trainer.train()
    if args.smoke:
        return
    trainer.save_model(str(args.output_dir / "adapter"))
    tokenizer.save_pretrained(args.output_dir / "adapter")
    merged = model.merge_and_unload()
    merged.config.use_cache = True
    merged.save_pretrained(args.output_dir / "merged")
    tokenizer.save_pretrained(args.output_dir / "merged")
    (args.output_dir / "settings.json").write_text(json.dumps({
        "base_model": args.model, "revision": args.revision, "epochs": args.epochs, "rank": 8,
        "learning_rate": 2e-4, "batch_size": 1, "gradient_accumulation_steps": 8,
        "precision": precision, "gpu": torch.cuda.get_device_name(),
        "training_sha256": hashlib.sha256(data).hexdigest(), "seed": 42,
        "label_origins": sorted({row.get("label_origin", "unspecified") for row in rows}),
        "lora_alpha": 16, "lora_dropout": 0.05, "target_modules": ["q_proj", "v_proj"],
        "train_rows": len(train_rows), "validation_rows": len(validation_rows),
        "validation_loss": [step for step in trainer.state.log_history if "eval_loss" in step],
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
