import argparse
import os
import sys
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient
from qdrant_client import QdrantClient, models

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "backend"))
load_dotenv(RAIZ / "mongo" / "atlas-credentials.env")
load_dotenv(RAIZ / ".env")

from app.embeddings import Embedder, hash_texto, montar_texto_poi
from app.mediators.mongo_mediator import MongoMediator
from app.mediators.qdrant_mediator import COLECAO, QdrantMediator, poi_uuid


def preparar_colecao(client: QdrantClient, colecao: str) -> None:
    hnsw = models.HnswConfigDiff(m=16, ef_construct=100, full_scan_threshold=10)
    optimizers = models.OptimizersConfigDiff(indexing_threshold=10, default_segment_number=1)
    if not client.collection_exists(colecao):
        client.create_collection(
            collection_name=colecao,
            vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE),
            hnsw_config=hnsw,
            optimizers_config=optimizers,
        )
        for campo, tipo in (("destino_id", models.PayloadSchemaType.KEYWORD), ("tipo", models.PayloadSchemaType.KEYWORD)):
            client.create_payload_index(colecao, field_name=campo, field_schema=tipo, wait=True)
    else:
        config = client.get_collection(colecao).config
        if (
            config.hnsw_config.m != 16
            or config.hnsw_config.ef_construct != 100
            or config.hnsw_config.full_scan_threshold != 10
            or config.optimizer_config.indexing_threshold != 10
            or config.optimizer_config.default_segment_number != 1
        ):
            client.update_collection(colecao, hnsw_config=hnsw, optimizers_config=optimizers)


def main() -> None:
    parser = argparse.ArgumentParser(description="Indexar os lugares do MongoDB no Qdrant.")
    parser.add_argument("--prune", action="store_true", help="Remover pontos cujo POI já não existe no MongoDB.")
    parser.add_argument("--reindexar", action="store_true", help="Recalcular todos os embeddings.")
    args = parser.parse_args()
    uri, url = os.getenv("MONGODB_URI"), os.getenv("QDRANT_URL")
    if not uri or not url:
        raise RuntimeError("Configura MONGODB_URI e QDRANT_URL antes de indexar.")
    with MongoClient(uri) as mongo_client, closing(QdrantClient(url=url, api_key=os.getenv("QDRANT_API_KEY") or None, timeout=30)) as client:
        mongo = MongoMediator(mongo_client[os.getenv("MONGODB_DATABASE", "smart_tourism")])
        pois = mongo.listar_pois_admin()
        if args.prune and not pois:
            raise RuntimeError("MongoDB não tem POIs; a remoção de pontos foi cancelada por segurança.")
        preparar_colecao(client, COLECAO)
        qdrant = QdrantMediator(client)
        embedder = None
        recalculados = atualizados = 0
        for inicio in range(0, len(pois), 64):
            lote = pois[inicio:inicio + 64]
            existentes = qdrant.obter_pontos([poi["id"] for poi in lote])
            pendentes = []
            for poi in lote:
                texto = montar_texto_poi(poi)
                texto_hash = hash_texto(texto)
                payload = qdrant.payload_poi(poi, texto_hash)
                ponto = existentes.get(poi_uuid(poi["id"]))
                anterior = ponto.payload if ponto and ponto.payload else {}
                if (
                    args.reindexar or ponto is None or not ponto.vector
                    or any(anterior.get(campo) != payload[campo] for campo in (
                        "poi_id", "texto_hash", "modelo_embedding", "versao_embedding",
                    ))
                ):
                    pendentes.append((poi, texto, texto_hash))
                elif any(anterior.get(campo) != valor for campo, valor in payload.items()):
                    qdrant.atualizar_payload_poi(poi, texto_hash)
                    atualizados += 1
            if pendentes:
                if embedder is None:
                    embedder = Embedder()
                vetores = embedder.codificar([texto for _, texto, _ in pendentes])
                if len(vetores) != len(pendentes):
                    raise RuntimeError("O modelo devolveu um número incorreto de embeddings.")
                qdrant.indexar_pois([
                    {"poi": poi, "vetor": vetor, "texto_hash": texto_hash}
                    for (poi, _, texto_hash), vetor in zip(pendentes, vetores, strict=True)
                ])
                recalculados += len(pendentes)
        print(f"Embeddings recalculados: {recalculados}; payloads atualizados sem recálculo: {atualizados}.")
        if args.prune:
            ids = {poi["id"] for poi in pois}
            offset = None
            removidos = 0
            while True:
                pontos, offset = client.scroll(COLECAO, offset=offset, limit=256, with_payload=True, with_vectors=False)
                obsoletos = [p.id for p in pontos if p.payload and p.payload.get("poi_id") not in ids and p.payload.get("poi_id")]
                if obsoletos:
                    client.delete(COLECAO, points_selector=models.PointIdsList(points=obsoletos), wait=True)
                    removidos += len(obsoletos)
                if offset is None:
                    break
            print(f"{removidos} pontos obsoletos removidos")
        print(f"Sincronização concluída: {client.count(COLECAO, exact=True).count} pontos. A indexação HNSW decorre em segundo plano.")


if __name__ == "__main__":
    main()
