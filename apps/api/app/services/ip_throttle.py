"""
Limite di frequenza a finestra fissa per gli endpoint pubblici.

Separato da ``rate_limiter.py`` di proposito: quello protegge i fornitori e i
profili dei promoter dalle NOSTRE pubblicazioni, questo protegge noi da chi
chiama. Stesso Redis, domande diverse.
"""
import hashlib

import redis
from fastapi import Request

from app.core.config import settings


def redis_client() -> "redis.Redis":
    return redis.from_url(settings.REDIS_URL, decode_responses=True, socket_timeout=5)


def client_ip(request: Request) -> str:
    """
    L'indirizzo di chi chiama, secondo il nostro nginx.

    ``X-Real-IP`` lo scrive nginx su ogni vhost a partire dalla connessione vera,
    sovrascrivendo quello che manda il client; le rotte BFF di Next lo inoltrano.
    ``X-Forwarded-For`` invece contiene anche cio' che il client dichiara da se',
    quindi non si usa.
    """
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


def allow(r, bucket: str, subject: str, *, limit: int, window_seconds: int) -> bool:
    """True finche' ``subject`` resta entro ``limit`` richieste per finestra."""
    # L'indirizzo finisce in Redis solo come impronta: serve a contare, non a
    # sapere chi e'.
    digest = hashlib.sha256(subject.encode()).hexdigest()[:32]
    key = f"throttle:{bucket}:{digest}"
    # La chiave nasce gia' con la scadenza: un INCR seguito da EXPIRE la
    # lascerebbe eterna se il processo morisse nel mezzo.
    pipeline = r.pipeline()
    pipeline.set(key, 0, ex=window_seconds, nx=True)
    pipeline.incr(key)
    return int(pipeline.execute()[1]) <= limit
