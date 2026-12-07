import uuid
from typing import Any

from qdrant_client import QdrantClient, models

from app.embeddings import MODELO, VERSAO_EMBEDDING

COLECAO = "pois"
NAMESPACE = uuid.UUID("12345678-1234-5678-1234-567812345678")


def poi_uuid(poi_id: str) -> str:
    return str(uuid.uuid5(NAMESPACE, poi_id))


class QdrantMediator:
    def __init__(self, client: QdrantClient, colecao: str = COLECAO) -> None:
        self._client = client
        self._colecao = colecao

    @staticmethod
    def payload_poi(poi: dict[str, Any], texto_hash: str) -> dict[str, Any]:
        lon, lat = poi["localizacao"]["coordinates"]
        return {
            "poi_id": poi["id"], "destino_id": poi["destino_id"], "tipo": poi["tipo"],
            "categorias": poi.get("categorias", []), "localizacao": {"lat": lat, "lon": lon},
            "texto_hash": texto_hash, "modelo_embedding": MODELO, "versao_embedding": VERSAO_EMBEDDING,
        }

    def obter_pontos(self, poi_ids: list[str]) -> dict[str, models.Record]:
        if not poi_ids:
            return {}
        pontos = self._client.retrieve(
            collection_name=self._colecao, ids=[poi_uuid(p) for p in poi_ids],
            with_payload=True, with_vectors=True,
        )
        return {str(p.id): p for p in pontos}

    def atualizar_payload_poi(self, poi: dict[str, Any], texto_hash: str) -> None:
        self._client.set_payload(
            collection_name=self._colecao, payload=self.payload_poi(poi, texto_hash),
            points=[poi_uuid(poi["id"])], wait=True,
        )

    def indexar_pois(self, itens: list[dict[str, Any]]) -> None:
        pontos = []
        for item in itens:
            poi = item["poi"]
            pontos.append(models.PointStruct(
                id=poi_uuid(poi["id"]), vector=item["vetor"],
                payload=self.payload_poi(poi, item["texto_hash"]),
            ))
        if pontos:
            self._client.upsert(collection_name=self._colecao, points=pontos, wait=True)

    def remover_poi(self, poi_id: str) -> None:
        self._client.delete(
            collection_name=self._colecao,
            points_selector=models.PointIdsList(points=[poi_uuid(poi_id)]),
            wait=True,
        )

    def ids_existentes(self, poi_ids: list[str]) -> list[str]:
        if not poi_ids:
            return []
        pontos = self._client.retrieve(
            collection_name=self._colecao, ids=[poi_uuid(p) for p in poi_ids],
            with_payload=True, with_vectors=False,
        )
        return [p.payload["poi_id"] for p in pontos if p.payload and "poi_id" in p.payload]

    @staticmethod
    def _filtro(destino_id: str | None, tipo: str | None, excluir: list[str] | None = None) -> models.Filter | None:
        condicoes = []
        if destino_id:
            condicoes.append(models.FieldCondition(key="destino_id", match=models.MatchValue(value=destino_id)))
        if tipo:
            condicoes.append(models.FieldCondition(key="tipo", match=models.MatchValue(value=tipo)))
        excluidos = [models.HasIdCondition(has_id=[poi_uuid(p) for p in excluir])] if excluir else None
        return models.Filter(must=condicoes, must_not=excluidos) if condicoes or excluidos else None

    def pesquisar(
        self, vetor: list[float], destino_id: str | None = None, tipo: str | None = None,
        limite: int = 20, excluir: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        resultado = self._client.query_points(
            collection_name=self._colecao, query=vetor, query_filter=self._filtro(destino_id, tipo, excluir),
            limit=limite, with_payload=True,
        )
        return [{"poi_id": p.payload["poi_id"], "score": p.score} for p in resultado.points if p.payload]

    def recomendar(self, positivos: list[str], limite: int, excluir: list[str]) -> list[dict[str, Any]]:
        resultado = self._client.query_points(
            collection_name=self._colecao,
            query=models.RecommendQuery(recommend=models.RecommendInput(positive=[poi_uuid(p) for p in positivos])),
            query_filter=self._filtro(None, None, excluir), limit=limite, with_payload=True,
        )
        return [{"poi_id": p.payload["poi_id"], "score": p.score} for p in resultado.points if p.payload]
