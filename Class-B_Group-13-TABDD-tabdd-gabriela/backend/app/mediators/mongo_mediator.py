import re
from datetime import datetime, timezone
from typing import Any, Literal

from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern


class MongoMediator:
    def __init__(self, database: Any) -> None:
        self._database = database

    @staticmethod
    def _document(document: dict[str, Any]) -> dict[str, Any]:
        result = dict(document)
        result["id"] = str(result.pop("_id"))
        return result

    def obter_destinos(self, limite: int = 100) -> list[dict[str, Any]]:
        documentos = self._database.destinos.find({}).sort("nome", 1).limit(limite)
        return [self._document(documento) for documento in documentos]

    def obter_destino(self, destino_id: str) -> dict[str, Any] | None:
        documento = self._database.destinos.find_one({"_id": destino_id})
        if documento is None:
            return None
        return self._document(documento)

    def obter_pois(
        self,
        ids: list[str] | None = None,
        destino_id: str | None = None,
        tipo: str | None = None,
        termo: str | None = None,
        limite: int = 100,
    ) -> list[dict[str, Any]]:
        filtro: dict[str, Any] = {}
        if ids is not None:
            filtro["_id"] = {"$in": ids}
        if destino_id:
            filtro["destino_id"] = destino_id
        if tipo:
            filtro["tipo"] = tipo
        if termo:
            expressao = {"$regex": re.escape(termo), "$options": "i"}
            filtro["$or"] = [{"nome": expressao}, {"descricao": expressao}, {"tipo": expressao}]
        documentos = self._database.pois.find(filtro).sort("nome", 1).limit(limite)
        return [self._document(documento) for documento in documentos]

    def pesquisar_pois(
        self,
        termo: str,
        destino_id: str | None = None,
        tipo: str | None = None,
        categoria: str | None = None,
        limite: int = 100,
    ) -> list[dict[str, Any]]:
        expressao = {"$regex": re.escape(termo), "$options": "i"}
        filtros: dict[str, Any] = {}
        if destino_id:
            filtros["destino_id"] = destino_id
        if tipo:
            filtros["tipo"] = tipo
        if categoria:
            filtros["categorias"] = categoria

        for campos in (
            ("nome",),
            ("destino_nome", "morada.cidade"),
            ("tipo",),
        ):
            filtro = dict(filtros)
            filtro["$or"] = [{campo: expressao} for campo in campos]
            documentos = list(
                self._database.pois.find(filtro).sort("nome", 1).limit(limite)
            )
            if documentos:
                return [self._document(documento) for documento in documentos]
        return []

    def obter_poi(self, poi_id: str) -> dict[str, Any] | None:
        documento = self._database.pois.find_one({"_id": poi_id})
        if documento is None:
            return None
        return self._document(documento)

    def pois_perto(
        self,
        latitude: float,
        longitude: float,
        raio_m: int,
        tipo: str | None = None,
        limite: int = 100,
    ) -> list[dict[str, Any]]:
        filtro: dict[str, Any] = {
            "localizacao": {
                "$near": {
                    "$geometry": {
                        "type": "Point",
                        "coordinates": [longitude, latitude],
                    },
                    "$maxDistance": raio_m,
                }
            }
        }
        if tipo:
            filtro["tipo"] = tipo
        documentos = self._database.pois.find(filtro).limit(limite)
        return [self._document(documento) for documento in documentos]

    def reviews_do_alvo(
        self,
        alvo_tipo: str,
        alvo_id: str,
        limite: int = 20,
    ) -> list[dict[str, Any]]:
        filtro = {"alvo_tipo": alvo_tipo, "alvo_id": alvo_id}
        documentos = self._database.reviews.find(filtro).sort("criado_em", -1).limit(limite)
        return [self._document(documento) for documento in documentos]

    @staticmethod
    def _colecao_alvo(alvo_tipo: Literal["DESTINO", "POI"]) -> str:
        colecoes = {"DESTINO": "destinos", "POI": "pois"}
        try:
            return colecoes[alvo_tipo]
        except KeyError as error:
            raise ValueError(f"Tipo de alvo inválido: {alvo_tipo}") from error

    def criar_review(
        self,
        utilizador_id: int,
        utilizador_nome: str,
        alvo_tipo: Literal["DESTINO", "POI"],
        alvo_id: str,
        rating: int,
        comentario: str,
    ) -> dict[str, Any] | None:
        colecao_alvo = self._colecao_alvo(alvo_tipo)
        with self._database.client.start_session() as sessao:
            return sessao.with_transaction(
                lambda sessao: self._criar_review(
                    sessao, colecao_alvo, utilizador_id, utilizador_nome,
                    alvo_tipo, alvo_id, rating, comentario,
                ),
                read_concern=ReadConcern("snapshot"),
                write_concern=WriteConcern("majority"),
            )

    def _criar_review(
        self,
        sessao: Any,
        colecao_alvo: str,
        utilizador_id: int,
        utilizador_nome: str,
        alvo_tipo: Literal["DESTINO", "POI"],
        alvo_id: str,
        rating: int,
        comentario: str,
    ) -> dict[str, Any] | None:
        if getattr(self._database, colecao_alvo).find_one(
            {"_id": alvo_id}, {"_id": 1}, session=sessao,
        ) is None:
            return None
        agora = datetime.now(timezone.utc)
        review = {
            "utilizador_id": utilizador_id,
            "utilizador_nome": utilizador_nome,
            "alvo_tipo": alvo_tipo,
            "alvo_id": alvo_id,
            "rating": rating,
            "comentario": comentario,
            "criado_em": agora,
            "atualizado_em": agora,
        }
        result = self._database.reviews.insert_one(review, session=sessao)
        review["_id"] = result.inserted_id
        self._recalcular_rating(sessao, colecao_alvo, alvo_tipo, alvo_id)
        return self._document(review)

    def guardar_review(
        self,
        utilizador_id: int,
        utilizador_nome: str,
        alvo_tipo: Literal["DESTINO", "POI"],
        alvo_id: str,
        rating: int,
        comentario: str,
    ) -> dict[str, Any] | None:
        colecao_alvo = self._colecao_alvo(alvo_tipo)
        with self._database.client.start_session() as sessao:
            return sessao.with_transaction(
                lambda sessao: self._guardar_review(
                    sessao, colecao_alvo, utilizador_id, utilizador_nome,
                    alvo_tipo, alvo_id, rating, comentario,
                ),
                read_concern=ReadConcern("snapshot"),
                write_concern=WriteConcern("majority"),
            )

    def _guardar_review(
        self,
        sessao: Any,
        colecao_alvo: str,
        utilizador_id: int,
        utilizador_nome: str,
        alvo_tipo: Literal["DESTINO", "POI"],
        alvo_id: str,
        rating: int,
        comentario: str,
    ) -> dict[str, Any] | None:
        if getattr(self._database, colecao_alvo).find_one(
            {"_id": alvo_id},
            {"_id": 1},
            session=sessao,
        ) is None:
            return None

        agora = datetime.now(timezone.utc)
        review = self._database.reviews.find_one_and_update(
            {
                "utilizador_id": utilizador_id,
                "alvo_tipo": alvo_tipo,
                "alvo_id": alvo_id,
            },
            {
                "$set": {
                    "utilizador_nome": utilizador_nome,
                    "rating": rating,
                    "comentario": comentario,
                    "atualizado_em": agora,
                },
                "$setOnInsert": {"criado_em": agora},
            },
            upsert=True,
            return_document=True,
            sort=[("criado_em", -1), ("_id", -1)],
            session=sessao,
        )
        if review is None:
            raise RuntimeError("A review não foi devolvida após o upsert.")
        self._recalcular_rating(sessao, colecao_alvo, alvo_tipo, alvo_id)
        return self._document(review)

    def recalcular_rating(
        self,
        alvo_tipo: Literal["DESTINO", "POI"],
        alvo_id: str,
    ) -> dict[str, Any]:
        colecao_alvo = self._colecao_alvo(alvo_tipo)
        with self._database.client.start_session() as sessao:
            return sessao.with_transaction(
                lambda sessao: self._recalcular_rating(
                    sessao, colecao_alvo, alvo_tipo, alvo_id,
                ),
                read_concern=ReadConcern("snapshot"),
                write_concern=WriteConcern("majority"),
            )

    def _recalcular_rating(
        self,
        sessao: Any,
        colecao_alvo: str,
        alvo_tipo: Literal["DESTINO", "POI"],
        alvo_id: str,
    ) -> dict[str, Any]:
        filtro = {"alvo_tipo": alvo_tipo, "alvo_id": alvo_id}
        agregados = list(
            self._database.reviews.aggregate(
                [
                    {"$match": filtro},
                    {
                        "$group": {
                            "_id": None,
                            "rating_medio": {"$avg": "$rating"},
                            "n_reviews": {"$sum": 1},
                        }
                    },
                    {"$set": {"rating_medio": {"$round": ["$rating_medio", 2]}}},
                ],
                session=sessao,
            )
        )
        estatisticas = agregados[0] if agregados else {
            "rating_medio": None,
            "n_reviews": 0,
        }
        recentes = list(
            self._database.reviews.find(
                filtro,
                {
                    "_id": 0,
                    "utilizador_nome": 1,
                    "rating": 1,
                    "comentario": 1,
                    "criado_em": 1,
                },
                session=sessao,
            )
            .sort("criado_em", -1)
            .limit(3)
        )
        resultado = {
            "rating_medio": estatisticas["rating_medio"],
            "n_reviews": estatisticas["n_reviews"],
            "reviews_recentes": recentes,
        }
        atualizacao = getattr(self._database, colecao_alvo).update_one(
            {"_id": alvo_id},
            {"$set": resultado},
            session=sessao,
        )
        if atualizacao.matched_count == 0:
            raise LookupError(f"Alvo não encontrado: {alvo_tipo} {alvo_id}")
        return resultado

    def reviews_do_utilizador(
        self,
        utilizador_id: int,
        rating_min: int = 4,
    ) -> list[dict[str, Any]]:
        documentos = self._database.reviews.find(
            {
                "utilizador_id": utilizador_id,
                "alvo_tipo": "POI",
                "rating": {"$gte": rating_min},
            }
        )
        return [self._document(documento) for documento in documentos]
