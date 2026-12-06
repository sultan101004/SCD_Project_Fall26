FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
WORKDIR /app
COPY services/verdict/requirements.txt services/verdict/
COPY services/requirements-client.txt services/
RUN pip install --no-cache-dir --prefix=/install -r services/requirements-client.txt

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /install /usr/local
COPY services/verdict/contracts.py services/verdict/
COPY services/evidence_contracts.py services/
COPY services/scout/*.py services/scout/
COPY data/cards-snapshot.jsonl data/
COPY eval/__init__.py eval/
COPY eval/retrieval/*.py eval/retrieval/*.json eval/retrieval/*.jsonl eval/retrieval/
USER 10001:10001
ENTRYPOINT ["python", "-m", "services.scout.main"]
