"""Experiências de índices em bases dedicadas e descartáveis."""

import argparse
import statistics
import sys
import time
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import psycopg
from bson.json_util import dumps
from psycopg import sql
from pymongo import MongoClient
from qdrant_client import QdrantClient, models

ROOT = Path(__file__).resolve().parent


def medir(operacao, repeticoes):
    operacao()
    tempos = []
    for _ in range(repeticoes):
        inicio = time.perf_counter()
        operacao()
        tempos.append(round((time.perf_counter() - inicio) * 1000, 3))
    return {"mediana_ms": round(statistics.median(tempos), 3), "latencias_ms": tempos}


def postgres(url, repeticoes):
    schema = "bench_" + uuid.uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        conn.execute((ROOT / "postgresql/create_tables.sql").read_text())
        conn.execute((ROOT / "postgresql/insert_initial_data.sql").read_text())
        conn.execute("""
            INSERT INTO utilizador(tipo_utilizador_id,nome,email,password_hash)
            SELECT (SELECT tipo_utilizador_id FROM tipo_utilizador WHERE nome='Turista'),
                   'Utilizador ' || i, 'teste' || i || '@example.test', 'nao-utilizado'
            FROM generate_series(1,1000) AS i
        """)
        conn.execute("""
            INSERT INTO historico_atividade(utilizador_id,tipo,termo_pesquisa,criado_em)
            SELECT ((i-1) % 1000) + 1, 'PESQUISA', 'museus',
                   '2026-01-01'::timestamptz + i * interval '1 second'
            FROM generate_series(1,200000) AS i
        """)
        conn.execute("ANALYZE historico_atividade")
        query = """SELECT atividade_id, tipo, alvo_tipo, alvo_id, termo_pesquisa, criado_em
                   FROM historico_atividade WHERE utilizador_id = %s
                   ORDER BY criado_em DESC, atividade_id DESC LIMIT %s"""

        def caso():
            plano = conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, (501, 50)).fetchone()[0][0]
            return {"plano": plano, **medir(lambda: conn.execute(query, (501, 50)).fetchall(), repeticoes)}

        referencia = conn.execute(query, (501, 50)).fetchall()
        sem = caso()
        conn.execute("CREATE INDEX idx_hist_user_data ON historico_atividade(utilizador_id, criado_em DESC)")
        conn.execute("ANALYZE historico_atividade")
        com = caso()
        if conn.execute(query, (501, 50)).fetchall() != referencia:
            raise RuntimeError("Os resultados PostgreSQL diferem entre as medições.")
        return {
            "versao": conn.execute("SHOW server_version").fetchone()[0],
            "total": 200000, "utilizadores": 1000, "por_utilizador": 200,
            "query": query, "parametros": [501, 50], "sem_indice": sem, "com_indice": com,
        }


def mongo(url, repeticoes):
    with MongoClient(url) as client:
        db = client["bench_" + uuid.uuid4().hex]
        reviews = db.reviews
        inicio = datetime(2026, 1, 1, tzinfo=timezone.utc)
        total = 150000
        for offset in range(0, total, 5000):
            reviews.insert_many([
                {
                    "utilizador_id": i % 1000 + 1, "utilizador_nome": f"Utilizador {i % 1000 + 1}",
                    "alvo_tipo": "POI", "alvo_id": f"poi_{i % 1000}", "rating": i % 5 + 1,
                    "comentario": "Visita de teste", "criado_em": inicio + timedelta(seconds=i),
                }
                for i in range(offset, min(offset + 5000, total))
            ])
        filtro = {"alvo_tipo": "POI", "alvo_id": "poi_501"}
        comando = {"find": "reviews", "filter": filtro, "sort": {"criado_em": -1}, "limit": 20}

        def caso():
            plano = db.command("explain", comando, verbosity="executionStats")
            return {
                "plano": plano["queryPlanner"]["winningPlan"],
                "estatisticas": {
                    chave: plano["executionStats"][chave]
                    for chave in ("nReturned", "totalDocsExamined", "totalKeysExamined", "executionTimeMillis")
                },
                **medir(lambda: list(reviews.find(filtro).sort("criado_em", -1).limit(20)), repeticoes),
            }

        referencia = list(reviews.find(filtro).sort("criado_em", -1).limit(20))
        sem = caso()
        reviews.create_index([("alvo_tipo", 1), ("alvo_id", 1), ("criado_em", -1)], name="idx_reviews_alvo_data")
        com = caso()
        if list(reviews.find(filtro).sort("criado_em", -1).limit(20)) != referencia:
            raise RuntimeError("Os resultados MongoDB diferem entre as medições.")
        return {
            "versao": client.server_info()["version"], "total": total,
            "reviews_por_alvo": reviews.count_documents(filtro), "query": comando,
            "sem_indice": sem, "com_indice": com,
        }


def qdrant(url, repeticoes, total):
    sys.path.insert(0, str(ROOT / "backend"))
    from app.embeddings import Embedder

    nome = "bench_" + uuid.uuid4().hex
    gerador = np.random.default_rng(42)
    cidades = ("Porto", "Braga", "Lisboa", "Coimbra", "Aveiro", "Faro", "Évora", "Viseu", "Leiria", "Setúbal")
    temas = ("museus de arte", "monumentos históricos", "restaurantes tradicionais",
             "praias tranquilas", "jardins e parques", "mercados locais")
    textos = [f"{tema} em {cidade}, para visitar durante uma viagem." for cidade in cidades for tema in temas]
    perguntas = [f"O que visitar: {temas[i % len(temas)]} em {cidades[(i // len(temas)) % len(cidades)]}?"
                 for i in range(repeticoes)]
    modelo = Embedder()
    bases = np.asarray(modelo.codificar(textos), dtype=np.float32)
    consultas = np.asarray(modelo.codificar(perguntas), dtype=np.float32)
    vetores = bases[np.arange(total) % len(bases)] + gerador.normal(0, 0.02, (total, 384)).astype(np.float32)
    with closing(QdrantClient(url=url, timeout=120, check_compatibility=False)) as client:
        client.create_collection(
            nome, vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE),
            hnsw_config=models.HnswConfigDiff(m=0, ef_construct=100, full_scan_threshold=1000),
            optimizers_config=models.OptimizersConfigDiff(indexing_threshold=0),
        )
        for offset in range(0, total, 128):
            pontos = [
                models.PointStruct(id=i, vector=vetores[i].tolist(), payload={"poi_id": f"poi_{i}"})
                for i in range(offset, min(offset + 128, total))
            ]
            client.upsert(nome, points=pontos, wait=True)

        def executar(vetor, exact):
            return client.query_points(
                nome, query=vetor.tolist(), limit=10, with_payload=False,
                search_params=models.SearchParams(exact=exact, hnsw_ef=64),
            ).points

        def caso(exact):
            executar(consultas[0], exact)
            tempos, resultados = [], []
            for vetor in consultas:
                inicio = time.perf_counter()
                pontos = executar(vetor, exact)
                tempos.append(round((time.perf_counter() - inicio) * 1000, 3))
                resultados.append([p.id for p in pontos])
            return {"mediana_ms": round(statistics.median(tempos), 3), "latencias_ms": tempos}, resultados

        info_sem = client.get_collection(nome)
        if info_sem.config.hnsw_config.m != 0 or info_sem.indexed_vectors_count != 0:
            raise RuntimeError("A coleção não está no estado esperado sem HNSW.")
        sem, referencia = caso(True)
        client.update_collection(
            nome, hnsw_config=models.HnswConfigDiff(m=16, ef_construct=100, full_scan_threshold=1000),
            optimizers_config=models.OptimizersConfigDiff(indexing_threshold=1000),
        )
        limite = time.monotonic() + 600
        while True:
            info = client.get_collection(nome)
            if info.indexed_vectors_count >= total * 0.95 and info.status == models.CollectionStatus.GREEN:
                break
            if time.monotonic() >= limite:
                raise TimeoutError(f"HNSW incompleto: {info.indexed_vectors_count}/{total} vetores indexados.")
            time.sleep(2)
        com, resultados = caso(False)
        com["recall_at_10"] = round(statistics.mean(
            len(set(esperado) & set(obtido)) / 10 for esperado, obtido in zip(referencia, resultados)
        ), 4)
        return {
            "versao": client.info().version, "total": total, "dimensoes": 384,
            "vetores_indexados_sem": info_sem.indexed_vectors_count, "vetores_indexados": info.indexed_vectors_count,
            "dados": "Vetores sintéticos com seed 42, obtidos por perturbação dos embeddings de 60 textos turísticos; não são embeddings de POIs reais.",
            "consultas": perguntas,
            "configuracao": {"m": 16, "ef_construct": 100, "hnsw_ef": 64, "full_scan_threshold_kb": 1000},
            "sem_indice": sem, "com_indice": com,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", required=True, help="URL de PostgreSQL dedicado a testes")
    parser.add_argument("--mongo", required=True, help="URL de MongoDB dedicado a testes")
    parser.add_argument("--qdrant", required=True, help="URL de Qdrant dedicado a testes")
    parser.add_argument("--output", required=True)
    parser.add_argument("--repeticoes", type=int, default=20)
    parser.add_argument("--vetores", type=int, default=25000)
    args = parser.parse_args()
    if args.repeticoes < 2 or args.vetores < 1000:
        parser.error("Usa pelo menos 2 repetições e 1000 vetores.")
    resultado = {
        "data": datetime.now(timezone.utc).isoformat(),
        "cache": "Uma consulta de aquecimento antes de cada série; cache não controlada.",
        "repeticoes": args.repeticoes,
    }
    for nome, funcao, parametros in (
        ("postgresql", postgres, (args.postgres, args.repeticoes)),
        ("mongodb", mongo, (args.mongo, args.repeticoes)),
        ("qdrant", qdrant, (args.qdrant, args.repeticoes, args.vetores)),
    ):
        print(f"A executar {nome}...", flush=True)
        resultado[nome] = funcao(*parametros)
    Path(args.output).write_text(dumps(resultado, ensure_ascii=False, indent=2) + "\n")
    print(f"Resultados guardados em {args.output}.", flush=True)


if __name__ == "__main__":
    main()
