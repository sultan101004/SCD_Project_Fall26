FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
WORKDIR /app
COPY services/verdict/requirements.txt .
COPY services/requirements-cache.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt -r requirements-cache.txt

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /install /usr/local
COPY config/verdict.json config/verdict.json
COPY services/cache.py services/
COPY services/verdict/*.py services/verdict/
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "services.verdict.api:app", "--host", "0.0.0.0", "--port", "8000"]
