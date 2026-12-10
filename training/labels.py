"""Label a draft set with the configured hosted scorer and export checked labels for training."""

import argparse
import asyncio
import fcntl
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx

from services.scorer.judge import (
    SYSTEM,
    Completer,
    GroqCompleter,
    build_prompt,
    completer_from_environment,
    free_hosted_enabled,
    judge,
)
from services.scoring_contracts import ModelJudgment, ScoreRequest

from .prepare import write_rows


def read_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def checkpoint(output: Path, rows: list[dict[str, Any]]) -> None:
    with TemporaryDirectory(dir=output.parent) as directory:
        staged = Path(directory) / output.name
        write_rows(staged, rows)
        staged.replace(output)


@contextmanager
def label_file_lock(path: Path) -> Iterator[None]:
    with path.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("This label file is already in use.") from None
        yield


def describe_api_error(error: httpx.HTTPStatusError) -> str:
    response = error.response
    provider = {"api.groq.com": "Groq"}.get(
        error.request.url.host, "Hosted scorer",
    )
    prefix = f"{provider} returned HTTP {response.status_code}."
    try:
        payload = response.json()
    except ValueError:
        payload = None
    detail = payload.get("error") if isinstance(payload, dict) else None
    message = detail.get("message") if isinstance(detail, dict) else None
    if not isinstance(message, str) or not message.strip():
        message = response.text.strip() or "The response body was empty."
    content_type = response.headers.get("content-type", "unknown content type").split(";", 1)[0]
    request_id = response.headers.get("request-id", "no request ID")
    key = error.request.headers.get("x-api-key") or error.request.headers.get(
        "authorization", "",
    ).removeprefix("Bearer ")
    metadata = f"({content_type}, {request_id})"
    if key:
        message = message.replace(key, "[redacted]")
        metadata = metadata.replace(key, "[redacted]")
    readable = f"{message.strip()[:400]} {metadata}"
    if response.status_code == 429:
        retry_after = response.headers.get("retry-after", "")
        readable += f" Retry after {retry_after} seconds." if retry_after.isdecimal() else ""
        readable += " Rerun to continue from the saved labels."
    safe_detail = "".join(char if char.isprintable() else " " for char in readable)
    return f"{prefix} {safe_detail}"


async def label(
    source: Path, output: Path, limit: int | None = None, *, completer: Completer | None = None,
    wait_for_quota: bool = False,
) -> None:
    if source.resolve() == output.resolve():
        raise SystemExit("Choose a separate output file for draft labels.")
    completer = completer or completer_from_environment()
    if completer is None:
        raise SystemExit("Hosted labels are disabled. Confirm the Groq workspace is Free, then set SCORER_HOSTED_POLICY=groq-free-confirmed with GROQ_API_KEY.")
    rows = read_rows(source)
    if output.exists():
        saved = read_rows(output)
        keys = ("idea_id", "split", "request")
        if len(saved) != len(rows) or any(
            previous[key] != original[key]
            for previous, original in zip(saved, rows, strict=True) for key in keys
        ):
            raise SystemExit("Existing labels belong to a different input. Choose a new output file.")
        rows = saved

    pending = [
        (row, ScoreRequest.model_validate(row["request"]))
        for row in rows if row["label"] is None
    ][:limit]
    completed = len(rows) - sum(row["label"] is None for row in rows)
    print(f"Using {completer.model} for {len(pending)} unlabelled rows.", flush=True)
    if not output.exists():
        checkpoint(output, rows)
    failed = 0
    for row, request in pending:
        try:
            result = await label_judgment(completer, request, wait_for_quota)
        except httpx.HTTPStatusError as error:
            raise SystemExit(describe_api_error(error)) from None
        except httpx.RequestError:
            raise SystemExit("The hosted scoring API could not be reached. Rerun to resume.") from None
        if result is None:
            print(
                f"No valid judgment after two attempts for {row['idea_id']} / "
                f"{request.dimension.value}.", flush=True,
            )
            failed += 1
            continue
        row["label"] = result.model_dump(mode="json")
        checkpoint(output, rows)
        completed += 1
        print(f"Saved {request.dimension.value} for {row['idea_id']} ({completed}/{len(rows)}).", flush=True)
    print(f"{completed} of {len(rows)} rows labelled in {output}.")
    if failed:
        raise SystemExit(f"{failed} attempted rows still need labels. Rerun to retry them.")


async def label_judgment(
    completer: Completer, request: ScoreRequest, wait_for_quota: bool,
) -> ModelJudgment | None:
    remaining_waits = 6 if wait_for_quota else 0
    while True:
        try:
            return await judge(completer, request, raise_http_errors=True)
        except httpx.HTTPStatusError as error:
            retry_after = error.response.headers.get("retry-after", "")
            if not remaining_waits or error.response.status_code != 429 or not retry_after.isdecimal():
                raise
            delay = int(retry_after)
            if delay > 120:
                raise
            delay = max(delay + 1, 5)
            remaining_waits -= 1
            print(f"Groq quota reached. Waiting {delay} seconds before retrying this row.", flush=True)
            await asyncio.sleep(delay)


def export(source: Path, output: Path, review: bool) -> None:
    from .review import checked_label

    if source.resolve() == output.resolve():
        raise ValueError("Export must use a separate output file.")
    selected = []
    seen = set()
    for row in read_rows(source):
        if row["split"] != ("review" if review else "train"):
            raise ValueError("Training and review inputs must use separate ideas.")
        request = ScoreRequest.model_validate(row["request"])
        idea_id = row["idea_id"]
        identifier = (idea_id, request.dimension.value)
        if not isinstance(idea_id, str) or not idea_id.strip() or identifier in seen:
            raise ValueError(f"Invalid or duplicate example: {identifier}")
        seen.add(identifier)
        reviewer = row["reviewed_by"]
        if row["label"] is None or (review and not (isinstance(reviewer, str) and reviewer.strip())):
            continue
        result = checked_label(request, row["label"])
        example = {
            "idea_id": row["idea_id"],
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": build_prompt(request)},
                {"role": "assistant", "content": result.model_dump_json(exclude={"model"})},
            ],
        }
        for field in ("label_origin", "label_provenance"):
            if row.get(field):
                example[field] = row[field]
        selected.append(example)
    minimum = 60 if review else 300
    if len(selected) < minimum:
        raise SystemExit(f"Need {minimum} {'human-checked' if review else 'labelled training'} rows. Have {len(selected)}.")
    write_rows(output, selected)
    print(f"Exported {len(selected)} examples.")


async def check_groq(completer: GroqCompleter) -> None:
    try:
        available = await completer.available_models()
    except httpx.HTTPStatusError as error:
        raise SystemExit(f"Groq key check failed. {describe_api_error(error)}") from None
    except httpx.RequestError:
        raise SystemExit("The Groq key check could not reach api.groq.com.") from None
    if completer.model not in available:
        raise SystemExit(f"Groq accepted the key, but the project does not list {completer.model}.")
    print(f"Groq accepted the key and lists {completer.model}.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("label", "export-train", "export-review"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--limit", type=int, help="Maximum unlabelled rows to attempt in this run")
    parser.add_argument("--prompt-groq-key", action="store_true", help="Enter and check a Groq key for this run")
    parser.add_argument("--wait-for-quota", action="store_true", help="Wait through short Groq quota resets")
    args = parser.parse_args()
    if args.limit is not None and (args.command != "label" or args.limit < 1):
        parser.error("--limit requires the label command and a positive number")
    if args.wait_for_quota and args.command != "label":
        parser.error("--wait-for-quota requires the label command")
    completer = None
    if args.prompt_groq_key:
        if not free_hosted_enabled():
            parser.error("Confirm Free plan, then set SCORER_HOSTED_POLICY=groq-free-confirmed.")
        if args.command != "label" or not sys.stdin.isatty():
            parser.error("--prompt-groq-key requires the label command in an interactive terminal")
        key = getpass("Groq API key: ").strip()
        if not key:
            parser.error("No key was entered. In Ubuntu Terminal, paste with Ctrl+Shift+V and press Enter.")
        if not key.isascii() or not key.isprintable() or " " in key:
            parser.error("Copy the key from GroqCloud and paste just the key, without the Authorization header.")
        completer = GroqCompleter(key)
        asyncio.run(check_groq(completer))
    if args.command == "label":
        with label_file_lock(args.output):
            asyncio.run(label(
                args.source, args.output, args.limit, completer=completer, wait_for_quota=args.wait_for_quota,
            ))
    else:
        export(args.source, args.output, review=args.command == "export-review")


if __name__ == "__main__":
    main()
