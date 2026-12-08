import logging
from typing import Annotated, Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, EmailStr, Field, model_validator
from pymongo.errors import DuplicateKeyError

from app.dependencies import get_mongo_mediator, get_postgres_mediator, get_session, utilizador_atual
from app.mediators.mongo_mediator import MongoMediator
from app.mediators.postgres_mediator import (
    EmailExistenteError,
    HistoricoError,
    PostgresMediator,
    PreferenciaInexistenteError,
)
from app import services

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)
hasher = PasswordHasher()
dummy_hash = hasher.hash("dummy-password-for-unknown-user")
Id = Annotated[str, Path(min_length=1, max_length=64)]


class Credenciais(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class Registo(Credenciais):
    nome: str = Field(min_length=1, max_length=100)
    pais_origem: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")


class DadosPerfil(BaseModel):
    nome: str = Field(min_length=1, max_length=100)
    email: EmailStr
    pais_origem: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")


class Preferencia(BaseModel):
    preferencia_id: int = Field(gt=0, le=32767)
    peso: int = Field(ge=1, le=5)


class Preferencias(BaseModel):
    preferencias: list[Preferencia] = Field(max_length=100)

    @model_validator(mode="after")
    def sem_duplicados(self):
        ids = [item.preferencia_id for item in self.preferencias]
        if len(ids) != len(set(ids)):
            raise ValueError("As preferências não podem repetir-se.")
        return self


class Review(BaseModel):
    rating: int = Field(ge=1, le=5, strict=True)
    comentario: str = Field(max_length=2000)


@router.post("/auth/register", status_code=201)
def registar(dados: Registo, postgres: PostgresMediator = Depends(get_postgres_mediator)) -> dict:
    nome = dados.nome.strip()
    if not nome:
        raise HTTPException(status_code=422, detail="O nome não pode estar vazio.")
    try:
        return postgres.criar_utilizador(
            nome, str(dados.email).lower(), hasher.hash(dados.password), dados.pais_origem,
        )
    except EmailExistenteError as error:
        raise HTTPException(status_code=409, detail="E-mail já registado.") from error


@router.post("/auth/login")
def login(
    dados: Credenciais,
    session: dict = Depends(get_session),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> dict:
    utilizador = postgres.obter_utilizador_por_email(str(dados.email).lower())
    password_hash = utilizador["password_hash"] if utilizador else dummy_hash
    try:
        valido = hasher.verify(password_hash, dados.password)
    except VerifyMismatchError:
        valido = False
    except (InvalidHashError, VerificationError):
        logger.warning("Hash de palavra-passe inválido no PostgreSQL.")
        valido = False
    if not valido or utilizador is None:
        raise HTTPException(status_code=401, detail="E-mail ou palavra-passe inválidos.")
    session.clear()
    session["utilizador_id"] = utilizador["utilizador_id"]
    return {"utilizador_id": utilizador["utilizador_id"], "nome": utilizador["nome"]}


@router.post("/auth/logout")
def logout(session: dict = Depends(get_session)) -> dict:
    session.clear()
    return {"detail": "Sessão terminada."}


@router.get("/me")
def perfil(utilizador: dict = Depends(utilizador_atual)) -> dict:
    return utilizador


@router.put("/me")
def atualizar_perfil(
    dados: DadosPerfil,
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> dict:
    nome = dados.nome.strip()
    if not nome:
        raise HTTPException(status_code=422, detail="O nome não pode estar vazio.")
    try:
        atualizado = postgres.atualizar_perfil(
            utilizador["utilizador_id"], nome, str(dados.email).lower(), dados.pais_origem,
        )
    except EmailExistenteError as error:
        raise HTTPException(status_code=409, detail="E-mail já registado.") from error
    if atualizado is None:
        raise HTTPException(status_code=401, detail="Sessão inválida.")
    return atualizado


@router.get("/preferences")
def listar_preferencias(
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> list[dict]:
    return postgres.listar_preferencias()


@router.get("/me/preferences")
def preferencias(
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> list[dict]:
    return postgres.preferencias_do_utilizador(utilizador["utilizador_id"])


@router.put("/me/preferences")
def guardar_preferencias(
    dados: Preferencias,
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> list[dict]:
    try:
        postgres.guardar_preferencias(
            utilizador["utilizador_id"], [(p.preferencia_id, p.peso) for p in dados.preferencias],
        )
    except PreferenciaInexistenteError as error:
        raise HTTPException(status_code=422, detail="Preferência inexistente.") from error
    return postgres.preferencias_do_utilizador(utilizador["utilizador_id"])


@router.get("/me/favorites")
def favoritos(
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> list[dict]:
    return postgres.listar_favoritos(utilizador["utilizador_id"])


@router.put("/me/favorites/{destino_id}")
def adicionar_favorito(
    destino_id: Id,
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
    mongo: MongoMediator = Depends(get_mongo_mediator),
) -> dict:
    if not services.adicionar_favorito(postgres, mongo, utilizador["utilizador_id"], destino_id):
        raise HTTPException(status_code=404, detail="Destino não encontrado.")
    return {"destino_id": destino_id}


@router.delete("/me/favorites/{destino_id}")
def remover_favorito(
    destino_id: Id,
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> dict:
    if not postgres.remover_favorito(utilizador["utilizador_id"], destino_id):
        raise HTTPException(status_code=404, detail="Favorito não encontrado.")
    return {"destino_id": destino_id}


@router.get("/me/favorite-pois")
def favoritos_poi(
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
    mongo: MongoMediator = Depends(get_mongo_mediator),
) -> list[dict]:
    return services.listar_favoritos_poi(postgres, mongo, utilizador["utilizador_id"])


@router.put("/me/favorite-pois/{poi_id}")
def adicionar_favorito_poi(
    poi_id: Id,
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
    mongo: MongoMediator = Depends(get_mongo_mediator),
) -> dict:
    if not services.adicionar_favorito_poi(postgres, mongo, utilizador["utilizador_id"], poi_id):
        raise HTTPException(status_code=404, detail="Lugar não encontrado.")
    return {"poi_id": poi_id}


@router.delete("/me/favorite-pois/{poi_id}")
def remover_favorito_poi(
    poi_id: Id,
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> dict:
    if not postgres.remover_favorito_poi(utilizador["utilizador_id"], poi_id):
        raise HTTPException(status_code=404, detail="Favorito não encontrado.")
    return {"poi_id": poi_id}


@router.get("/me/activity")
def historico(
    limite: int = Query(default=50, ge=1, le=100),
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> list[dict]:
    return postgres.historico_recente(utilizador["utilizador_id"], limite)


@router.get("/me/reviews")
def reviews_do_perfil(
    utilizador: dict = Depends(utilizador_atual),
    mongo: MongoMediator = Depends(get_mongo_mediator),
) -> list[dict]:
    return [
        {**review, "utilizador_nome": utilizador["nome"]}
        for review in mongo.reviews_do_perfil(utilizador["utilizador_id"])
    ]


@router.delete("/me/reviews/{review_id}")
def eliminar_review(
    review_id: Id,
    utilizador: dict = Depends(utilizador_atual),
    mongo: MongoMediator = Depends(get_mongo_mediator),
) -> dict:
    if not mongo.eliminar_review(review_id, utilizador["utilizador_id"]):
        raise HTTPException(status_code=404, detail="Review não encontrada.")
    return {"detail": "Review eliminada."}


@router.put("/me/reviews/{alvo_tipo}/{alvo_id}")
def escrever_review(
    alvo_tipo: Literal["POI", "DESTINO"],
    alvo_id: Id,
    dados: Review,
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
    mongo: MongoMediator = Depends(get_mongo_mediator),
) -> dict:
    try:
        review = services.guardar_review(
            postgres, mongo, utilizador, alvo_tipo, alvo_id, dados.rating, dados.comentario,
        )
    except HistoricoError as error:
        logger.exception("Review guardada, mas o registo no histórico falhou.")
        raise HTTPException(
            status_code=503,
            detail="Review guardada, mas não foi possível registar a atividade no histórico.",
        ) from error
    if review is None:
        raise HTTPException(status_code=404, detail="Alvo não encontrado.")
    return review


@router.post("/me/reviews/{alvo_tipo}/{alvo_id}", status_code=201)
def criar_review(
    alvo_tipo: Literal["POI", "DESTINO"],
    alvo_id: Id,
    dados: Review,
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
    mongo: MongoMediator = Depends(get_mongo_mediator),
) -> dict:
    try:
        review = services.criar_review(
            postgres, mongo, utilizador, alvo_tipo, alvo_id, dados.rating, dados.comentario,
        )
    except DuplicateKeyError as error:
        logger.exception("Não foi possível criar a review devido a um índice único.")
        raise HTTPException(
            status_code=409,
            detail="Não foi possível criar outra review. Verifica os índices da coleção de reviews.",
        ) from error
    except HistoricoError as error:
        logger.exception("Review guardada, mas o registo no histórico falhou.")
        raise HTTPException(
            status_code=503,
            detail="Review guardada, mas não foi possível registar a atividade no histórico.",
        ) from error
    if review is None:
        raise HTTPException(status_code=404, detail="Alvo não encontrado.")
    return review
