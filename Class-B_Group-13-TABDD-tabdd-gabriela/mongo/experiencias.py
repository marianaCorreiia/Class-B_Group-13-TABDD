import argparse
import os
from pathlib import Path
from time import perf_counter

from bson.json_util import dumps
from dotenv import load_dotenv
from pymongo import MongoClient


def main() -> None:
    parser = argparse.ArgumentParser(description="Comparar uma query de reviews com e sem índice.")
    parser.add_argument("--alvo-id", default="poi_clerigos")
    parser.add_argument("--alvo-tipo", choices=("POI", "DESTINO"), default="POI")
    parser.add_argument("--repeticoes", type=int, default=5)
    args = parser.parse_args()
    if args.repeticoes < 1:
        parser.error("--repeticoes deve ser pelo menos 1")

    load_dotenv(Path(__file__).with_name("atlas-credentials.env"))
    uri = os.getenv("MONGODB_URI")
    if not uri:
        raise SystemExit("MONGODB_URI não está configurada.")
    nome_base = os.getenv("MONGODB_DATABASE", "smart_tourism")
    filtro = {"alvo_tipo": args.alvo_tipo, "alvo_id": args.alvo_id}
    ordenacao = {"criado_em": -1}

    with MongoClient(uri) as client:
        base = client[nome_base]
        reviews = base.reviews
        indices = list(reviews.list_indexes())
        indice = "idx_reviews_alvo_data"
        if not any(item["name"] == indice for item in indices):
            raise SystemExit(f"Índice {indice} não encontrado. Executa primeiro o schema.")

        resultado = {
            "versao_mongodb": client.server_info()["version"],
            "base": nome_base,
            "total_reviews": reviews.count_documents({}),
            "reviews_do_alvo": reviews.count_documents(filtro),
            "indices_reviews": indices,
            "query": {"filter": filtro, "sort": ordenacao, "limit": 20},
            "cache": "Não controlada; uma leitura de aquecimento antes de cada série.",
            "casos": {},
        }
        referencia = None
        for nome, hint in (("scan", {"$natural": 1}), ("indice", indice)):
            comando = {
                "find": "reviews",
                "filter": filtro,
                "sort": ordenacao,
                "limit": 20,
                "hint": hint,
            }
            plano = base.command("explain", comando, verbosity="executionStats")
            def consultar():
                return list(reviews.find(filtro).sort("criado_em", -1).limit(20).hint(hint))

            aquecimento = consultar()
            if referencia is None:
                referencia = aquecimento
            elif referencia != aquecimento:
                raise RuntimeError("Os dados mudaram durante a experiência; repete a medição.")
            tempos_ms = []
            for _ in range(args.repeticoes):
                inicio = perf_counter()
                documentos = consultar()
                tempos_ms.append(round((perf_counter() - inicio) * 1000, 3))
                if documentos != referencia:
                    raise RuntimeError("Os dados mudaram durante a experiência; repete a medição.")
            estatisticas = plano["executionStats"]
            resultado["casos"][nome] = {
                "hint": hint,
                "plano": plano["queryPlanner"]["winningPlan"],
                "n_returned": estatisticas["nReturned"],
                "documentos_examinados": estatisticas["totalDocsExamined"],
                "chaves_examinadas": estatisticas["totalKeysExamined"],
                "execution_time_ms": estatisticas["executionTimeMillis"],
                "latencias_cliente_ms": tempos_ms,
            }
        print(dumps(resultado, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
