import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from argon2 import PasswordHasher
from fastapi import Request
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException
from starlette.middleware.sessions import SessionMiddleware

from app.dependencies import get_mongo_mediator, get_optional_postgres, get_postgres_mediator, get_qdrant
from app.embeddings import montar_texto_poi
from app.main import app
from app.mediators.qdrant_mediator import QdrantMediator

if not any(middleware.cls is SessionMiddleware for middleware in app.user_middleware):
    app.add_middleware(SessionMiddleware, secret_key="test-secret-for-session-authentication-only")


class QdrantApiTests(unittest.TestCase):
    def setUp(self):
        self.client_q = QdrantClient(":memory:")
        self.client_q.create_collection("pois", vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE))
        self.qdrant = QdrantMediator(self.client_q)
        self.mongo = MagicMock()
        self.postgres = MagicMock()
        self.user = {"utilizador_id": 1, "nome": "Ana", "tipo_utilizador": "Administrador"}
        self.postgres.obter_utilizador.return_value = self.user
        self.postgres.obter_utilizador_por_email.return_value = {
            **self.user, "password_hash": PasswordHasher().hash("senha-segura"),
        }
        self.pois = [
            {"id": "p1", "nome": "Museu", "tipo": "museu", "destino_id": "porto", "localizacao": {"coordinates": [-8, 41]}},
            {"id": "p2", "nome": "Torre", "tipo": "monumento", "destino_id": "porto", "localizacao": {"coordinates": [-8, 41]}},
            {"id": "p3", "nome": "Galeria", "tipo": "museu", "destino_id": "braga", "localizacao": {"coordinates": [-8, 41]}},
        ]
        self.qdrant.indexar_pois([
            {"poi": poi, "vetor": vetor, "texto_hash": "h"}
            for poi, vetor in zip(self.pois, [[1.0, 0.0, 0.0], [0.8, 0.2, 0.0], [0.0, 1.0, 0.0]])
        ])
        self.mongo.obter_pois.side_effect = lambda ids, limite: [p for p in reversed(self.pois) if p["id"] in ids]
        app.dependency_overrides[get_mongo_mediator] = lambda: self.mongo
        app.dependency_overrides[get_postgres_mediator] = lambda: self.postgres
        app.dependency_overrides[get_qdrant] = lambda: self.qdrant

        def optional_postgres(request: Request):
            return self.postgres if request.scope.get("session", {}).get("utilizador_id") else None

        app.dependency_overrides[get_optional_postgres] = optional_postgres
        self.embedder = MagicMock()
        self.embedder.codificar_um.return_value = [1.0, 0.0, 0.0]
        self.embedding_patch = patch("app.semantic.get_embedder", return_value=self.embedder)
        self.embedding_patch.start()
        self.http = TestClient(app)
        self.addCleanup(self.http.close)
        self.addCleanup(self.client_q.close)
        self.addCleanup(app.dependency_overrides.clear)
        self.addCleanup(self.embedding_patch.stop)

    def login(self):
        response = self.http.post("/api/auth/login", json={"email": "ana@example.com", "password": "senha-segura"})
        self.assertEqual(response.status_code, 200)

    def test_texto_do_embedding_inclui_destino_quando_disponivel(self):
        poi = {"nome": "Museu", "tipo": "museu", "destino_nome": "Porto", "categorias": ["arte"]}
        self.assertIn("Porto", montar_texto_poi(poi))
        del poi["destino_nome"]
        self.assertNotIn("None", montar_texto_poi(poi))

    def test_experiencia_com_pois_reais_exige_urls_locais_sem_credenciais(self):
        path = Path(__file__).resolve().parents[2] / "qdrant" / "experiencia_pois_reais.py"
        spec = importlib.util.spec_from_file_location("experiencia_pois_reais", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.url_local("http://127.0.0.1:8000/"), "http://127.0.0.1:8000")
        for url in (
            "https://example.com", "http://example.com", "http://user:password@localhost:8000",
            "http://localhost:8000/path", "http://localhost:8000/?token=value",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                module.url_local(url)

    def test_pesquisa_order_filters_missing_and_history(self):
        self.pois.pop()
        response = self.http.get("/api/search", params={"q": "arte", "destino_id": "porto"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p["id"] for p in response.json()], ["p1", "p2"])
        self.assertGreater(response.json()[0]["score"], response.json()[1]["score"])
        self.postgres.registar_pesquisa.assert_not_called()
        response = self.http.get("/api/search", params={"q": "arte", "tipo": "museu"})
        self.assertEqual([p["id"] for p in response.json()], ["p1"])
        self.assertEqual(self.http.get("/api/search", params={"q": "  "}).status_code, 422)
        self.login()
        self.assertEqual(self.http.get("/api/search", params={"q": "  arte  "}).status_code, 200)
        self.postgres.registar_pesquisa.assert_called_once_with(1, "arte")

    def test_recommendations_require_session_and_exclude_all_ratings(self):
        self.assertEqual(self.http.get("/api/me/recommendations").status_code, 401)
        self.login()
        self.mongo.reviews_do_utilizador.return_value = [
            {"alvo_id": "p1", "rating": 5}, {"alvo_id": "p2", "rating": 2},
        ]
        response = self.http.get("/api/me/recommendations")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p["id"] for p in response.json()], ["p3"])
        self.postgres.preferencias_do_utilizador.assert_not_called()

    def test_recommendations_use_top_preferences_when_no_positive_review(self):
        self.login()
        self.mongo.reviews_do_utilizador.return_value = [{"alvo_id": "p1", "rating": 2}]
        self.postgres.preferencias_do_utilizador.return_value = [
            {"nome": "arte", "peso": 3}, {"nome": "história", "peso": 5},
            {"nome": "natureza", "peso": 4}, {"nome": "comida", "peso": 1},
        ]
        response = self.http.get("/api/me/recommendations")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p["id"] for p in response.json()], ["p2", "p3"])
        self.embedder.codificar_um.assert_called_once_with("história natureza arte")
        self.postgres.registar_pesquisa.assert_not_called()

    def test_missing_index_and_qdrant_failure_are_explicit(self):
        self.login()
        self.mongo.reviews_do_utilizador.return_value = [{"alvo_id": "missing", "rating": 5}]
        response = self.http.get("/api/me/recommendations")
        self.assertEqual(response.status_code, 503)
        self.mongo.reviews_do_utilizador.return_value.append({"alvo_id": "p1", "rating": 4})
        self.assertEqual(self.http.get("/api/me/recommendations").status_code, 503)
        with patch.object(self.qdrant, "pesquisar", side_effect=ResponseHandlingException(OSError("offline"))):
            with self.assertLogs("app.main", level="ERROR"):
                response = self.http.get("/api/search", params={"q": "arte"})
        self.assertEqual(response.status_code, 503)

    def test_admin_index_and_delete_with_retry(self):
        self.login()
        app.state.qdrant = self.qdrant
        self.addCleanup(delattr, app.state, "qdrant")
        novo = {**self.pois[0], "id": "new", "descricao": "Arte"}
        self.mongo.criar_poi.return_value = novo
        self.mongo.obter_poi.return_value = novo
        self.mongo.eliminar_poi.return_value = "eliminado"
        with patch("app.admin.get_embedder", return_value=self.embedder):
            response = self.http.post("/api/admin/pois", json={
                "destino_id": "porto", "nome": "Museu", "tipo": "museu",
                "descricao": "Arte", "latitude": 41, "longitude": -8,
            })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.qdrant.ids_existentes(["new"]), ["new"])
        with patch.object(self.qdrant, "remover_poi", side_effect=ResponseHandlingException(OSError("offline"))):
            with self.assertLogs("app.admin", level="ERROR"):
                response = self.http.delete("/api/admin/pois/new")
        self.assertEqual(response.status_code, 503)
        self.mongo.eliminar_poi.return_value = "ausente"
        self.assertEqual(self.http.delete("/api/admin/pois/new").status_code, 404)
        self.assertEqual(self.qdrant.ids_existentes(["new"]), [])

    def test_create_reports_indexing_failure_without_duplicate_creation(self):
        self.login()
        app.state.qdrant = self.qdrant
        self.addCleanup(delattr, app.state, "qdrant")
        novo = {**self.pois[0], "id": "new", "descricao": "Arte"}
        self.mongo.criar_poi.return_value = novo
        self.mongo.obter_poi.return_value = novo
        with patch("app.admin.get_embedder", return_value=self.embedder), \
             patch.object(self.qdrant, "indexar_pois", side_effect=ResponseHandlingException(OSError("offline"))), \
             self.assertLogs("app.admin", level="ERROR"):
            response = self.http.post("/api/admin/pois", json={
                "destino_id": "porto", "nome": "Museu", "tipo": "museu", "latitude": 41, "longitude": -8,
            })
        self.assertEqual(response.status_code, 201)
        self.assertIn("não indexado", response.json()["aviso"])
        self.mongo.criar_poi.assert_called_once()


class QdrantStartupTests(unittest.TestCase):
    def setUp(self):
        for attribute in ("mongo_client", "qdrant"):
            state_patch = patch.object(app.state, attribute, None, create=True)
            state_patch.start()
            self.addCleanup(state_patch.stop)

    def test_arranque_sincroniza_antes_de_aceitar_pedidos(self):
        variables = {"MONGODB_URI": "mongodb://127.0.0.1:27017", "QDRANT_URL": "http://127.0.0.1:6333"}
        root = Path(__file__).resolve().parents[2]
        with (
            patch.dict(os.environ, variables),
            patch("app.main.MongoClient") as mongo,
            patch("app.main.QdrantClient") as qdrant,
            patch("app.main.subprocess.run") as sincronizar,
        ):
            with TestClient(app):
                sincronizar.assert_called_once_with(
                    [sys.executable, str(root / "qdrant" / "carregar_pois.py")], cwd=root, check=True,
                )
            mongo.return_value.close.assert_called_once()
            qdrant.return_value.close.assert_called_once()

    def test_arranque_falha_se_a_sincronizacao_falhar(self):
        variables = {"MONGODB_URI": "mongodb://127.0.0.1:27017", "QDRANT_URL": "http://127.0.0.1:6333"}
        erro = subprocess.CalledProcessError(1, "sincronizacao")
        with (
            patch.dict(os.environ, variables),
            patch("app.main.MongoClient") as mongo,
            patch("app.main.QdrantClient") as qdrant,
            patch("app.main.subprocess.run", side_effect=erro),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            try:
                with TestClient(app):
                    self.fail("A aplicação não deve iniciar se a sincronização falhar.")
            finally:
                mongo.return_value.close.assert_called_once()
                qdrant.return_value.close.assert_called_once()

    def test_arranque_sem_qdrant_nao_tenta_sincronizar(self):
        with (
            patch.dict(os.environ, {"MONGODB_URI": "mongodb://127.0.0.1:27017", "QDRANT_URL": ""}),
            patch("app.main.MongoClient"),
            patch("app.main.subprocess.run") as sincronizar,
        ):
            with TestClient(app):
                sincronizar.assert_not_called()


if __name__ == "__main__":
    unittest.main()
