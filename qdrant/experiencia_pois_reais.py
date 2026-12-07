"""Comparar pesquisa exata e HNSW com os POIs reais da aplicação, num Qdrant local de teste."""

import argparse
import json
import statistics
import sys
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from qdrant_client import QdrantClient, models

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.embeddings import Embedder, montar_texto_poi

PERGUNTAS = [
    "jardins para passear no Porto",
    "museus no Porto",
    "igrejas com azulejos",
    "locais históricos junto ao Douro",
    "espaços verdes perto da praia",
    "café histórico no centro do Porto",
    "sala de concertos na Boavista",
    "passeio cultural com arte",
    "locais para conhecer a história dos transportes",
    "arquitetura e monumentos na cidade",
]


def url_local(url):
    partes = urlsplit(url)
    if partes.scheme != "http" or partes.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("A experiência aceita apenas URLs HTTP locais para a API e o Qdrant de teste.")
    if partes.username or partes.password or partes.query or partes.fragment or partes.path not in ("", "/"):
        raise ValueError("Usa URLs locais sem credenciais, caminhos ou parâmetros.")
    return url.rstrip("/")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True, help="URL local da API da aplicação")
    parser.add_argument("--qdrant", required=True, help="URL local de um Qdrant dedicado a testes")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    api_url, qdrant_url = url_local(args.api), url_local(args.qdrant)

    with httpx.Client(timeout=30, trust_env=False) as http:
        response = http.get(f"{api_url}/api/pois", params={"limite": 100})
        response.raise_for_status()
        pois = response.json()
    if not pois:
        raise RuntimeError("Não existem POIs para a experiência.")
    if len(pois) == 100:
        raise RuntimeError("A API devolveu o limite de 100 POIs; é necessário implementar paginação para esta experiência.")

    embedder = Embedder()
    vetores = embedder.codificar([montar_texto_poi(poi) for poi in pois])
    perguntas = embedder.codificar(PERGUNTAS)
    colecao = "bench_reais_" + uuid.uuid4().hex

    with closing(QdrantClient(url=qdrant_url, timeout=60, check_compatibility=False)) as client:
        client.create_collection(
            colecao,
            vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE),
            hnsw_config=models.HnswConfigDiff(m=0, ef_construct=100, full_scan_threshold=10),
            optimizers_config=models.OptimizersConfigDiff(indexing_threshold=0, default_segment_number=1),
        )
        client.upsert(colecao, points=[
            models.PointStruct(id=index, vector=vetor, payload={"poi_id": poi["id"]})
            for index, (poi, vetor) in enumerate(zip(pois, vetores))
        ], wait=True)
        info_sem = client.get_collection(colecao)
        if info_sem.indexed_vectors_count != 0 or info_sem.config.hnsw_config.m != 0:
            raise RuntimeError("A coleção não está no estado esperado sem HNSW.")

        def consultar(vetor, exato):
            return client.query_points(
                colecao, query=vetor, limit=min(10, len(pois)), with_payload=False,
                search_params=models.SearchParams(exact=exato, hnsw_ef=64),
            ).points

        def medir(exato):
            consultar(perguntas[0], exato)
            latencias, resultados = [], []
            for vetor in perguntas:
                for repeticao in range(3):
                    inicio = time.perf_counter()
                    pontos = consultar(vetor, exato)
                    latencias.append(round((time.perf_counter() - inicio) * 1000, 3))
                    if repeticao == 0:
                        resultados.append([p.id for p in pontos])
            return {"mediana_ms": round(statistics.median(latencias), 3), "latencias_ms": latencias}, resultados

        sem, referencia = medir(True)
        client.update_collection(
            colecao, hnsw_config=models.HnswConfigDiff(m=16, ef_construct=100, full_scan_threshold=10),
            optimizers_config=models.OptimizersConfigDiff(indexing_threshold=10, default_segment_number=1),
        )
        prazo = time.monotonic() + 180
        while True:
            info = client.get_collection(colecao)
            if info.indexed_vectors_count == len(pois) and info.status == models.CollectionStatus.GREEN:
                break
            if time.monotonic() >= prazo:
                raise TimeoutError(f"HNSW incompleto: {info.indexed_vectors_count}/{len(pois)} vetores indexados.")
            time.sleep(1)
        com, resultados = medir(False)
        com["recall_at_10"] = round(statistics.mean(
            len(set(esperado) & set(obtido)) / len(esperado)
            for esperado, obtido in zip(referencia, resultados)
        ), 4)
        resultado = {
            "data": datetime.now(timezone.utc).isoformat(),
            "descricao": "Embeddings dos POIs reais da API, copiados para uma coleção de teste local.",
            "versao_qdrant": client.info().version,
            "total_pois": len(pois),
            "dimensoes": 384,
            "consultas": PERGUNTAS,
            "repeticoes_por_consulta": 3,
            "cache": "Uma consulta de aquecimento antes de cada série; cache não controlada.",
            "indexacao_antes": info_sem.indexed_vectors_count,
            "indexacao_depois": info.indexed_vectors_count,
            "configuracao": {"indexing_threshold_kb": 10, "full_scan_threshold_kb": 10, "m": 16, "hnsw_ef": 64},
            "sem_indice": sem,
            "com_indice": com,
        }
    Path(args.output).write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n")
    print(f"Resultados de {len(pois)} POIs guardados em {args.output}.")


if __name__ == "__main__":
    main()
