import hashlib
import os

from pydantic import TypeAdapter, ValidationError
from redis import Redis, RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry

CACHE_TTL_SECONDS = 300


class ResultCache:
    def __init__(self, url: str) -> None:
        self.client = Redis.from_url(
            url, socket_connect_timeout=0.2, socket_timeout=0.2, retry=Retry(NoBackoff(), 0),
        )

    def read[T](self, key: str, schema: TypeAdapter[T]) -> T | None:
        try:
            value = self.client.get(key)
            return schema.validate_json(value) if isinstance(value, bytes) else None
        except (RedisError, ValidationError):
            return None

    def write(self, key: str, value: bytes) -> None:
        try:
            self.client.set(key, value, ex=CACHE_TTL_SECONDS)
        except RedisError:
            return


def cache_from_environment() -> ResultCache | None:
    url = os.environ.get("REDIS_URL")
    return ResultCache(url) if url else None


def cache_key(namespace: str, payload: bytes) -> str:
    return f"idea-validator:{namespace}:{hashlib.sha256(payload).hexdigest()}"
