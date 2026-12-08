import re
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from bson import ObjectId
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern


TIPOS_POI_INICIAIS = {
    "monumento", "livraria", "mercado", "museu", "restaurante",
    "jardim", "parque", "sala de concertos", "café",
}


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

    def listar_destinos_admin(self) -> list[dict[str, Any]]:
        return [self._document(doc) for doc in self._database.destinos.find({}).sort("nome", 1)]

    def criar_destino(self, nome: str, pais: str, regiao: str, descricao: str,
                      latitude: float, longitude: float) -> dict[str, Any]:
        documento = {
            "_id": f"dest_{uuid4().hex}",
            "nome": nome, "pais": pais, "regiao": regiao, "descricao": descricao,
            "centro": {"type": "Point", "coordinates": [longitude, latitude]},
            "n_pois": 0, "n_reviews": 0, "rating_medio": None,
            "reviews_recentes": [], "atualizado_em": datetime.now(timezone.utc),
        }
        self._database.destinos.insert_one(documento)
        return self._document(documento)

    def eliminar_destino(self, destino_id: str) -> str:
        with self._database.client.start_session() as sessao:
            return sessao.with_transaction(
                lambda sessao: self._eliminar_destino(sessao, destino_id),
                read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority"),
            )

    def _eliminar_destino(self, sessao: Any, destino_id: str) -> str:
        if self._database.destinos.find_one({"_id": destino_id}, session=sessao) is None:
            return "ausente"
        if self._database.pois.find_one({"destino_id": destino_id}, {"_id": 1}, session=sessao):
            return "dependencias"
        if self._database.reviews.find_one(
            {"alvo_tipo": "DESTINO", "alvo_id": destino_id}, {"_id": 1}, session=sessao,
        ):
            return "dependencias"
        self._database.destinos.delete_one({"_id": destino_id}, session=sessao)
        return "eliminado"

    def listar_pois_admin(self) -> list[dict[str, Any]]:
        return [self._document(doc) for doc in self._database.pois.find({}).sort("nome", 1)]

    def listar_tipos_poi(self) -> list[str]:
        tipos = TIPOS_POI_INICIAIS | set(self._database.tipos_poi.distinct("_id"))
        tipos.update(self._database.pois.distinct("tipo"))
        return sorted(tipos, key=str.casefold)

    def criar_tipo_poi(self, nome: str) -> None:
        self._database.tipos_poi.insert_one({"_id": nome})

    def criar_poi(self, destino_id: str, nome: str, tipo: str, descricao: str,
                  latitude: float, longitude: float) -> dict[str, Any] | None:
        with self._database.client.start_session() as sessao:
            return sessao.with_transaction(
                lambda sessao: self._criar_poi(sessao, destino_id, nome, tipo, descricao, latitude, longitude),
                read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority"),
            )

    def _criar_poi(self, sessao: Any, destino_id: str, nome: str, tipo: str, descricao: str,
                   latitude: float, longitude: float) -> dict[str, Any] | None:
        destino = self._database.destinos.find_one({"_id": destino_id}, session=sessao)
        if destino is None:
            return None
        documento = {
            "_id": f"poi_{uuid4().hex}", "destino_id": destino_id, "destino_nome": destino["nome"],
            "nome": nome, "tipo": tipo, "descricao": descricao,
            "localizacao": {"type": "Point", "coordinates": [longitude, latitude]},
            "n_reviews": 0, "rating_medio": None, "reviews_recentes": [],
            "atualizado_em": datetime.now(timezone.utc),
        }
        self._database.pois.insert_one(documento, session=sessao)
        self._atualizar_numero_pois(sessao, destino_id)
        return self._document(documento)

    def eliminar_poi(self, poi_id: str) -> str:
        with self._database.client.start_session() as sessao:
            return sessao.with_transaction(
                lambda sessao: self._eliminar_poi(sessao, poi_id),
                read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority"),
            )

    def _eliminar_poi(self, sessao: Any, poi_id: str) -> str:
        poi = self._database.pois.find_one({"_id": poi_id}, session=sessao)
        self._database.reviews.delete_many({"alvo_tipo": "POI", "alvo_id": poi_id}, session=sessao)
        self._database.poi_capas.delete_one({"_id": poi_id}, session=sessao)
        if poi is None:
            return "ausente"
        self._database.pois.delete_one({"_id": poi_id}, session=sessao)
        self._atualizar_numero_pois(sessao, poi["destino_id"])
        return "eliminado"

    def obter_capa_poi(self, poi_id: str) -> dict[str, Any] | None:
        return self._database.poi_capas.find_one({"_id": poi_id})

    def guardar_capa_poi(self, poi_id: str, dados: bytes, content_type: str) -> dict[str, Any] | None:
        with self._database.client.start_session() as sessao:
            return sessao.with_transaction(
                lambda sessao: self._guardar_capa_poi(sessao, poi_id, dados, content_type),
                read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority"),
            )

    def _guardar_capa_poi(
        self, sessao: Any, poi_id: str, dados: bytes, content_type: str,
    ) -> dict[str, Any] | None:
        capa_url = f"/api/pois/{poi_id}/cover?v={uuid4().hex}"
        resultado = self._database.pois.update_one(
            {"_id": poi_id},
            {"$set": {"capa_url": capa_url, "atualizado_em": datetime.now(timezone.utc)}},
            session=sessao,
        )
        if resultado.matched_count == 0:
            return None
        self._database.poi_capas.replace_one(
            {"_id": poi_id}, {"_id": poi_id, "dados": dados, "content_type": content_type},
            upsert=True, session=sessao,
        )
        return {"capa_url": capa_url}

    def _atualizar_numero_pois(self, sessao: Any, destino_id: str) -> None:
        numero = self._database.pois.count_documents({"destino_id": destino_id}, session=sessao)
        self._database.destinos.update_one(
            {"_id": destino_id},
            {"$set": {"n_pois": numero, "atualizado_em": datetime.now(timezone.utc)}},
            session=sessao,
        )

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

    def eliminar_review(self, review_id: str, utilizador_id: int) -> bool:
        mongo_id = ObjectId(review_id) if ObjectId.is_valid(review_id) else review_id
        with self._database.client.start_session() as sessao:
            return sessao.with_transaction(
                lambda sessao: self._eliminar_review(sessao, mongo_id, utilizador_id),
                read_concern=ReadConcern("snapshot"),
                write_concern=WriteConcern("majority"),
            )

    def _eliminar_review(self, sessao: Any, review_id: ObjectId | str, utilizador_id: int) -> bool:
        review = self._database.reviews.find_one_and_delete(
            {"_id": review_id, "utilizador_id": utilizador_id}, session=sessao,
        )
        if review is None:
            return False
        alvo_tipo = review["alvo_tipo"]
        alvo_id = review["alvo_id"]
        colecao_alvo = self._colecao_alvo(alvo_tipo)
        if getattr(self._database, colecao_alvo).find_one(
            {"_id": alvo_id}, {"_id": 1}, session=sessao,
        ) is not None:
            self._recalcular_rating(sessao, colecao_alvo, alvo_tipo, alvo_id)
        return True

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

    def reviews_do_perfil(self, utilizador_id: int) -> list[dict[str, Any]]:
        documentos = self._database.reviews.find({"utilizador_id": utilizador_id}).sort(
            [("criado_em", -1), ("_id", -1)],
        )
        reviews = [self._document(documento) for documento in documentos]
        nomes: dict[tuple[str, str], str] = {}
        for tipo, colecao in (("POI", "pois"), ("DESTINO", "destinos")):
            ids = [review["alvo_id"] for review in reviews if review["alvo_tipo"] == tipo]
            if ids:
                for alvo in getattr(self._database, colecao).find(
                    {"_id": {"$in": ids}}, {"nome": 1},
                ):
                    nomes[(tipo, str(alvo["_id"]))] = alvo["nome"]
        return [
            {**review, "alvo_nome": nomes.get((review["alvo_tipo"], review["alvo_id"]))}
            for review in reviews
        ]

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
