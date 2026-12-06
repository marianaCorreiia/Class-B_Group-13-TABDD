import uuid
from typing import Any

from qdrant_client import QdrantClient, models

COLECAO = "pois"
NAMESPACE = uuid.UUID("12345678-1234-5678-1234-567812345678")  # igual para toda a equipa


def poi_uuid(poi_id: str) -> str:
    return str(uuid.uuid5(NAMESPACE, str(poi_id)))


class QdrantMediator:
    def __init__(self, client: QdrantClient, colecao: str = COLECAO) -> None:
        self._client = client
        self._colecao = colecao

    def indexar_pois(self, itens: list[dict[str, Any]], batch_size: int = 256) -> None:
        """itens: [{"poi": doc_mongo, "vetor": list[float], "texto_hash": str}]"""
        for i in range(0, len(itens), batch_size):
            pontos = []
            for item in itens[i : i + batch_size]:
                poi = item["poi"]
                lon, lat = poi["localizacao"]["coordinates"]
                pontos.append(
                    models.PointStruct(
                        id=poi_uuid(poi["_id"]),
                        vector=item["vetor"],
                        payload={
                            "poi_id": str(poi["_id"]),
                            "destino_id": str(poi["destino_id"]),
                            "tipo": poi["tipo"],
                            "categorias": poi.get("categorias", []),
                            "localizacao": {"lat": lat, "lon": lon},
                            "rating_medio": poi.get("rating_medio"),
                            "texto_hash": item["texto_hash"],
                        },
                    )
                )
            self._client.upsert(collection_name=self._colecao, points=pontos)

    def hashes_existentes(self, poi_ids: list[str]) -> dict[str, str]:
        """poi_id -> texto_hash dos pontos que já estão no Qdrant."""
        if not poi_ids:
            return {}
        pontos = self._client.retrieve(
            collection_name=self._colecao,
            ids=[poi_uuid(p) for p in poi_ids],
            with_payload=["poi_id", "texto_hash"],
            with_vectors=False,
        )
        return {p.payload["poi_id"]: p.payload.get("texto_hash") for p in pontos}

    @staticmethod
    def _filtro(filtros: dict[str, Any] | None) -> models.Filter | None:
        if not filtros:
            return None
        must = []
        if filtros.get("tipo"):
            must.append(models.FieldCondition(key="tipo", match=models.MatchValue(value=filtros["tipo"])))
        if filtros.get("destino_id"):
            must.append(models.FieldCondition(key="destino_id", match=models.MatchValue(value=filtros["destino_id"])))
        if filtros.get("categoria"):
            must.append(models.FieldCondition(key="categorias", match=models.MatchValue(value=filtros["categoria"])))
        if filtros.get("lat") is not None and filtros.get("lon") is not None and filtros.get("raio_m"):
            must.append(
                models.FieldCondition(
                    key="localizacao",
                    geo_radius=models.GeoRadius(
                        center=models.GeoPoint(lat=filtros["lat"], lon=filtros["lon"]),
                        radius=filtros["raio_m"],
                    ),
                )
            )
        return models.Filter(must=must) if must else None

    def pesquisar(
        self,
        vetor: list[float],
        filtros: dict[str, Any] | None = None,
        limite: int = 20,
        hnsw_ef: int | None = None,
        exato: bool = False,
    ) -> list[dict[str, Any]]:
        res = self._client.query_points(
            collection_name=self._colecao,
            query=vetor,
            query_filter=self._filtro(filtros),
            search_params=models.SearchParams(hnsw_ef=hnsw_ef, exact=exato),
            limit=limite,
        )
        return [{"poi_id": p.payload["poi_id"], "score": p.score} for p in res.points]

    def recomendar(
        self,
        positivos: list[str],
        negativos: list[str] | None = None,
        limite: int = 20,
        filtros: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        if not positivos:
            return []
        res = self._client.query_points(
            collection_name=self._colecao,
            query=models.RecommendQuery(
                recommend=models.RecommendInput(
                    positive=[poi_uuid(p) for p in positivos],
                    negative=[poi_uuid(p) for p in (negativos or [])],
                )
            ),
            query_filter=self._filtro(filtros),
            limit=limite,
        )
        return [{"poi_id": p.payload["poi_id"], "score": p.score} for p in res.points]

    def contar(self) -> int:
        return self._client.count(collection_name=self._colecao, exact=True).count