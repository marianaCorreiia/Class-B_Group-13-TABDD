from typing import Any, Literal

from app.mediators.mongo_mediator import MongoMediator
from app.mediators.postgres_mediator import PostgresMediator


def adicionar_favorito(
    postgres: PostgresMediator, mongo: MongoMediator, utilizador_id: int, destino_id: str,
) -> bool:
    if mongo.obter_destino(destino_id) is None:
        return False
    postgres.adicionar_favorito(utilizador_id, destino_id)
    return True


def adicionar_favorito_poi(
    postgres: PostgresMediator, mongo: MongoMediator, utilizador_id: int, poi_id: str,
) -> bool:
    if mongo.obter_poi(poi_id) is None:
        return False
    postgres.adicionar_favorito_poi(utilizador_id, poi_id)
    return True


def listar_favoritos_poi(
    postgres: PostgresMediator, mongo: MongoMediator, utilizador_id: int,
) -> list[dict[str, Any]]:
    favoritos = postgres.listar_favoritos_poi(utilizador_id)
    if not favoritos:
        return favoritos
    ids = [favorito["poi_id"] for favorito in favoritos]
    pois = mongo.obter_pois(ids=ids, limite=len(ids))
    nomes = {poi["id"]: poi["nome"] for poi in pois}
    return [{**favorito, "nome": nomes.get(favorito["poi_id"])} for favorito in favoritos]


def guardar_review(
    postgres: PostgresMediator,
    mongo: MongoMediator,
    utilizador: dict[str, Any],
    alvo_tipo: Literal["POI", "DESTINO"],
    alvo_id: str,
    rating: int,
    comentario: str,
) -> dict[str, Any] | None:
    review = mongo.guardar_review(
        utilizador["utilizador_id"], utilizador["nome"], alvo_tipo, alvo_id, rating, comentario,
    )
    if review is None:
        return None
    postgres.registar_review(utilizador["utilizador_id"], alvo_tipo, alvo_id)
    return review


def criar_review(
    postgres: PostgresMediator,
    mongo: MongoMediator,
    utilizador: dict[str, Any],
    alvo_tipo: Literal["POI", "DESTINO"],
    alvo_id: str,
    rating: int,
    comentario: str,
) -> dict[str, Any] | None:
    review = mongo.criar_review(
        utilizador["utilizador_id"], utilizador["nome"], alvo_tipo, alvo_id, rating, comentario,
    )
    if review is None:
        return None
    postgres.registar_review(utilizador["utilizador_id"], alvo_tipo, alvo_id)
    return review
