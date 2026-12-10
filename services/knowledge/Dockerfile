FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
WORKDIR /app
COPY services/verdict/requirements.txt services/verdict/
COPY services/requirements-postgres.txt services/
COPY services/requirements-cache.txt services/
COPY services/requirements-client.txt services/
RUN pip install --no-cache-dir --prefix=/install -r services/requirements-client.txt -r services/requirements-postgres.txt -r services/requirements-cache.txt

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /install /usr/local
COPY services/verdict/contracts.py services/verdict/
COPY services/validation_contracts.py services/evidence_contracts.py services/niche_contracts.py services/
COPY services/cache.py services/
COPY services/knowledge/*.py services/knowledge/schema.sql services/knowledge/
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "services.knowledge.api:app", "--host", "0.0.0.0", "--port", "8000"]
