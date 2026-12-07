import importlib.util
import os
import sys
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from pymongo import MongoClient
from qdrant_client import QdrantClient, models

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.mediators.qdrant_mediator import QdrantMediator, poi_uuid


@unittest.skipUnless(os.getenv("TEST_QDRANT_URL"), "TEST_QDRANT_URL não configurada")
class QdrantIndexIntegrationTests(unittest.TestCase):
    def test_colecao_nova_e_existente_indexam_vetores(self):
        caminho = Path(__file__).resolve().parents[2] / "qdrant" / "carregar_pois.py"
        spec = importlib.util.spec_from_file_location("carregar_pois_index_test", caminho)
        module = importlib.util.module_from_spec(spec)
        with patch("dotenv.load_dotenv"):
            spec.loader.exec_module(module)
        client = QdrantClient(url=os.environ["TEST_QDRANT_URL"], check_compatibility=False)
        self.addCleanup(client.close)

        for existente in (False, True):
            with self.subTest(existente=existente):
                name = "tabdd_index_test_" + uuid.uuid4().hex
                if existente:
                    client.create_collection(
                        name, vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE)
                    )
                self.addCleanup(client.delete_collection, name)
                pontos = [
                    models.PointStruct(id=i, vector=[float(i + 1), *([1.0] * 383)])
                    for i in range(17)
                ]
                if existente:
                    client.upsert(name, points=pontos, wait=True)
                module.preparar_colecao(client, name)
                if not existente:
                    client.upsert(name, points=pontos, wait=True)
                with patch.object(client, "update_collection", wraps=client.update_collection) as update:
                    module.preparar_colecao(client, name)
                    update.assert_not_called()
                prazo = time.monotonic() + 180
                while True:
                    info = client.get_collection(name)
                    if info.indexed_vectors_count == 17 and info.status == models.CollectionStatus.GREEN:
                        break
                    if time.monotonic() >= prazo:
                        self.fail(f"HNSW incompleto: {info.indexed_vectors_count}/17 vetores indexados")
                    time.sleep(1)
                self.assertEqual(info.config.hnsw_config.m, 16)
                self.assertEqual(info.config.hnsw_config.full_scan_threshold, 10)
                self.assertEqual(info.config.optimizer_config.indexing_threshold, 10)
                self.assertEqual(info.points_count, 17)
                self.assertTrue(client.query_points(name, query=[1.0] * 384, limit=3).points)


@unittest.skipUnless(
    os.getenv("TEST_MONGODB_URI") and os.getenv("TEST_QDRANT_URL"),
    "TEST_MONGODB_URI e TEST_QDRANT_URL não configuradas",
)
class QdrantIntegrationTests(unittest.TestCase):
    def test_ingestao_reconciliacao_e_pesquisa(self):
        mongo_uri = os.environ["TEST_MONGODB_URI"]
        qdrant_url = os.environ["TEST_QDRANT_URL"]
        name = "tabdd_test_" + uuid.uuid4().hex
        mongo = MongoClient(mongo_uri)
        qdrant_client = QdrantClient(url=qdrant_url, check_compatibility=False)
        self.addCleanup(mongo.close)
        self.addCleanup(qdrant_client.close)
        self.addCleanup(mongo.drop_database, name)
        self.addCleanup(qdrant_client.delete_collection, name)

        pois = mongo[name].pois
        pois.insert_many([
            {"_id": "p1", "nome": "Museu", "tipo": "museu", "destino_id": "porto",
             "descricao": "Arte", "localizacao": {"coordinates": [-8, 41]}},
            {"_id": "p2", "nome": "Torre", "tipo": "monumento", "destino_id": "porto",
             "descricao": "História", "localizacao": {"coordinates": [-8, 41]}},
        ])

        textos_codificados = []

        class FakeEmbedder:
            def codificar(self, textos):
                textos_codificados.extend(textos)
                return [[1.0, *([0.0] * 383)] for _ in textos]

        caminho = Path(__file__).resolve().parents[2] / "qdrant" / "carregar_pois.py"
        spec = importlib.util.spec_from_file_location("carregar_pois_test", caminho)
        module = importlib.util.module_from_spec(spec)
        with patch("dotenv.load_dotenv"):
            spec.loader.exec_module(module)
        settings = {"MONGODB_URI": mongo_uri, "MONGODB_DATABASE": name, "QDRANT_URL": qdrant_url, "QDRANT_API_KEY": ""}
        with (
            patch.dict(os.environ, settings),
            patch.object(module, "COLECAO", name),
            patch.object(module, "QdrantMediator", side_effect=lambda client: QdrantMediator(client, name)),
            patch.object(module, "Embedder", side_effect=FakeEmbedder) as embedder,
            patch.object(sys, "argv", ["carregar_pois.py"]),
        ):
            module.main()
            mediator = QdrantMediator(qdrant_client, name)
            self.assertEqual(len(mediator.pesquisar([1.0, *([0.0] * 383)], destino_id="porto")), 2)
            self.assertEqual(len(textos_codificados), 2)
            textos_codificados.clear()
            embedder.reset_mock()
            module.main()
            embedder.assert_not_called()
            self.assertEqual(textos_codificados, [])

            vetor_original = mediator.obter_pontos(["p2"])[poi_uuid("p2")].vector
            pois.update_one({"_id": "p1"}, {"$set": {"descricao": "Arte contemporânea"}})
            pois.update_one({"_id": "p2"}, {"$set": {
                "destino_id": "braga", "localizacao.coordinates": [-9, 42],
            }})
            pois.insert_one({
                "_id": "p3", "nome": "Jardim", "tipo": "jardim", "destino_id": "porto",
                "descricao": "Natureza", "localizacao": {"coordinates": [-8, 41]},
            })
            module.main()
            self.assertEqual(len(textos_codificados), 2)
            p2 = mediator.obter_pontos(["p2"])[poi_uuid("p2")]
            self.assertEqual(p2.vector, vetor_original)
            self.assertEqual(p2.payload["destino_id"], "braga")
            self.assertEqual(p2.payload["localizacao"], {"lat": 42, "lon": -9})
            self.assertEqual(len(mediator.pesquisar([1.0, *([0.0] * 383)], destino_id="braga")), 1)

            textos_codificados.clear()
            qdrant_client.delete_payload(name, keys=["modelo_embedding"], points=[poi_uuid("p1")], wait=True)
            module.main()
            self.assertEqual(len(textos_codificados), 1)
            textos_codificados.clear()
            with patch("app.mediators.qdrant_mediator.MODELO", "modelo-diferente"):
                module.main()
            self.assertEqual(len(textos_codificados), 3)
            textos_codificados.clear()
            module.main()
            self.assertEqual(len(textos_codificados), 3)
            textos_codificados.clear()
            sys.argv.append("--reindexar")
            module.main()
            self.assertEqual(len(textos_codificados), 3)
            sys.argv.remove("--reindexar")

            pois.delete_one({"_id": "p2"})
            pois.update_one({"_id": "p1"}, {"$set": {"tipo": "galeria"}})
            module.main()
            self.assertEqual(len(mediator.ids_existentes(["p1", "p2"])), 2)
            self.assertEqual(len(mediator.pesquisar([1.0, *([0.0] * 383)], tipo="galeria")), 1)
            sys.argv.append("--prune")
            module.main()
            self.assertEqual(set(mediator.ids_existentes(["p1", "p2", "p3"])), {"p1", "p3"})
            pois.delete_many({})
            with self.assertRaisesRegex(RuntimeError, "cancelada"):
                module.main()
            self.assertEqual(set(mediator.ids_existentes(["p1", "p3"])), {"p1", "p3"})


if __name__ == "__main__":
    unittest.main()
