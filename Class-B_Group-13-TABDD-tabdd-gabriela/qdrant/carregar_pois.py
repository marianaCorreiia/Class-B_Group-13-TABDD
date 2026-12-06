import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient
from qdrant_client import QdrantClient

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "backend"))  # para importar o pacote "app"
load_dotenv(RAIZ / "mongo" / "atlas-credentials.env")
load_dotenv(RAIZ / ".env")

from app.embeddings import Embedder, hash_texto, montar_texto_poi
from app.mediators.qdrant_mediator import QdrantMediator

LOTE = 256


def main() -> None:
    uri = os.getenv("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI não está configurada.")
    pois = list(MongoClient(uri)[os.getenv("MONGODB_DATABASE", "smart_tourism")]["pois"].find({}))
    if not pois:
        raise RuntimeError("A coleção 'pois' no MongoDB está vazia.")

    qdrant = QdrantMediator(QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333")))
    embedder = Embedder()

    for i in range(0, len(pois), LOTE):
        lote = pois[i : i + LOTE]
        existentes = qdrant.hashes_existentes([str(p["_id"]) for p in lote])
        por_indexar = []
        for poi in lote:
            texto = montar_texto_poi(poi)
            h = hash_texto(texto)
            if existentes.get(str(poi["_id"])) != h:
                por_indexar.append((poi, texto, h))
        if not por_indexar:
            continue
        vetores = embedder.codificar([t for _, t, _ in por_indexar])
        qdrant.indexar_pois(
            [{"poi": p, "vetor": v, "texto_hash": h} for (p, _, h), v in zip(por_indexar, vetores)]
        )
        print(f"{min(i + LOTE, len(pois))}/{len(pois)} processados")

    print(f"Pontos na coleção 'pois' do Qdrant: {qdrant.contar()}")


if __name__ == "__main__":
    main()