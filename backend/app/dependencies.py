import os
from collections.abc import Iterator

import psycopg
from fastapi import Depends, HTTPException, Request
from app.mediators.mongo_mediator import MongoMediator
from app.mediators.postgres_mediator import PostgresMediator
from app.mediators.qdrant_mediator import QdrantMediator


def get_mongo_mediator(request: Request) -> MongoMediator:
    client = request.app.state.mongo_client
    if client is None:
        raise HTTPException(status_code=503, detail="MONGODB_URI não está configurada.")
    return MongoMediator(client[os.getenv("MONGODB_DATABASE", "smart_tourism")])


def get_postgres_mediator() -> Iterator[PostgresMediator]:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise HTTPException(status_code=503, detail="DATABASE_URL não está configurada.")
    with psycopg.connect(url, autocommit=True) as connection:
        yield PostgresMediator(connection)


def get_postgres_for_reviews() -> Iterator[PostgresMediator | None]:
    if not os.getenv("DATABASE_URL"):
        yield None
        return
    yield from get_postgres_mediator()


def get_optional_postgres(request: Request) -> Iterator[PostgresMediator | None]:
    session = request.scope.get("session")
    if session is None or not isinstance(session.get("utilizador_id"), int):
        yield None
        return
    yield from get_postgres_mediator()


def get_qdrant(request: Request) -> QdrantMediator:
    mediator = getattr(request.app.state, "qdrant", None)
    if mediator is None:
        raise HTTPException(status_code=503, detail="QDRANT_URL não está configurada.")
    return mediator


def get_session(request: Request) -> dict:
    session = request.scope.get("session")
    if session is None:
        raise HTTPException(status_code=503, detail="SESSION_SECRET não está configurada.")
    return session


def session_utilizador_id(session: dict = Depends(get_session)) -> int:
    utilizador_id = session.get("utilizador_id")
    if not isinstance(utilizador_id, int):
        raise HTTPException(status_code=401, detail="Inicia sessão.")
    return utilizador_id


def utilizador_atual(
    utilizador_id: int = Depends(session_utilizador_id),
    session: dict = Depends(get_session),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> dict:
    utilizador = postgres.obter_utilizador(utilizador_id)
    if utilizador is None:
        session.clear()
        raise HTTPException(status_code=401, detail="Sessão inválida.")
    return utilizador


def administrador_atual(utilizador: dict = Depends(utilizador_atual)) -> dict:
    if utilizador.get("tipo_utilizador") != "Administrador":
        raise HTTPException(status_code=403, detail="Acesso reservado a administradores.")
    return utilizador
