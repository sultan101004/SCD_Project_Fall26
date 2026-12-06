"""Index new and changed evidence cards using the configured local embedding service."""

import argparse
import os

from .embeddings import embeddings_from_environment
from .repository import EvidenceRepository


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--max-batches", type=int)
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 100 or (args.max_batches is not None and args.max_batches < 1):
        parser.error("Use a batch size between 1 and 100 and a positive batch limit.")
    embeddings = embeddings_from_environment()
    if embeddings is None:
        raise SystemExit("Set EMBEDDING_URL to your local Ollama endpoint.")
    database_url = os.environ.get("EVIDENCE_DATABASE_URL", "postgresql://idea_evidence@127.0.0.1:5432/idea_evidence")
    repository = EvidenceRepository(database_url)
    repository.initialize()
    total = batches = 0
    while args.max_batches is None or batches < args.max_batches:
        indexed = repository.index_batch(embeddings, args.batch_size)
        if not indexed:
            break
        total += indexed
        batches += 1
        print(f"Indexed {total} cards with {embeddings.model}.", flush=True)


if __name__ == "__main__":
    main()
