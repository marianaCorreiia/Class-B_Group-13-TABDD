import os
import sys
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import psycopg
from psycopg import sql
from pymongo import MongoClient
from pymongo.errors import OperationFailure
from PIL import Image
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.dependencies import get_mongo_mediator, get_postgres_for_reviews, get_postgres_mediator, get_qdrant
from app.main import app
from app.mediators.mongo_mediator import MongoMediator
from app.mediators.postgres_mediator import PostgresMediator
from app.mediators.qdrant_mediator import QdrantMediator
from qdrant_client import QdrantClient, models

if not any(middleware.cls is SessionMiddleware for middleware in app.user_middleware):
    app.add_middleware(SessionMiddleware, secret_key="test-secret-for-session-authentication-only")


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL não configurada")
class PostgresIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.url = os.environ["TEST_DATABASE_URL"]
        cls.schema = "tabdd_test_" + uuid.uuid4().hex
        root = Path(__file__).resolve().parents[2]
        with psycopg.connect(cls.url, autocommit=True) as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
            try:
                connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(cls.schema)))
                connection.execute((root / "postgresql/create_tables.sql").read_text())
                connection.execute((root / "postgresql/insert_initial_data.sql").read_text())
                connection.execute((root / "postgresql/create_favorito_poi.sql").read_text())
                connection.execute((root / "postgresql/create_favorito_poi.sql").read_text())
            except Exception:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))
                raise

    @classmethod
    def tearDownClass(cls) -> None:
        with psycopg.connect(cls.url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))

    def setUp(self) -> None:
        def postgres():
            with psycopg.connect(self.url, autocommit=True) as connection:
                connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
                yield PostgresMediator(connection)

        self.mongo = MagicMock()
        self.mongo.obter_destino.return_value = {"id": "dest_porto"}
        self.mongo.obter_poi.return_value = {"id": "poi_lello", "nome": "Livraria Lello"}
        self.mongo.obter_pois.return_value = [{"id": "poi_lello", "nome": "Livraria Lello"}]
        self.mongo.guardar_review.return_value = {"id": "review_1", "rating": 5}
        app.dependency_overrides[get_postgres_mediator] = postgres
        app.dependency_overrides[get_postgres_for_reviews] = postgres
        app.dependency_overrides[get_mongo_mediator] = lambda: self.mongo
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.addCleanup(app.dependency_overrides.clear)

    def test_account_preferences_favorites_activity_and_reviews(self) -> None:
        credentials = {"email": "ana@example.com", "password": "senha-segura"}
        registration = self.client.post("/api/auth/register", json={"nome": "Ana", **credentials})
        self.assertEqual(registration.status_code, 201, registration.text)
        user_id = registration.json()["utilizador_id"]
        self.assertEqual(self.client.post("/api/auth/register", json={"nome": "Ana", **credentials}).status_code, 409)
        self.assertEqual(self.client.post("/api/auth/login", json=credentials).status_code, 200)
        self.assertEqual(self.client.get("/api/me").json()["utilizador_id"], user_id)
        response = self.client.put("/api/me", json={
            "nome": "Ana Silva", "email": "ana@example.com", "pais_origem": "PT",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/me").json()["nome"], "Ana Silva")
        preference = self.client.get("/api/preferences").json()[0]["preferencia_id"]
        response = self.client.put(
            "/api/me/preferences", json={"preferencias": [{"preferencia_id": preference, "peso": 5}]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()[0]["peso"], 5)
        response = self.client.put(
            "/api/me/preferences", json={"preferencias": [{"preferencia_id": 32767, "peso": 2}]},
        )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.get("/api/me/preferences").json()[0]["peso"], 5)
        self.assertEqual(self.client.put("/api/me/favorites/dest_porto").status_code, 200)
        self.assertEqual(self.client.put("/api/me/favorites/dest_porto").status_code, 200)
        self.assertEqual(len(self.client.get("/api/me/favorites").json()), 1)
        self.assertEqual(self.client.put("/api/me/favorite-pois/poi_lello").status_code, 200)
        self.assertEqual(self.client.put("/api/me/favorite-pois/poi_lello").status_code, 200)
        favorites = self.client.get("/api/me/favorite-pois").json()
        self.assertEqual([(item["poi_id"], item["nome"]) for item in favorites], [
            ("poi_lello", "Livraria Lello"),
        ])
        self.assertEqual(
            self.client.put("/api/me/reviews/POI/poi_clerigos", json={"rating": 5, "comentario": "Bom"}).status_code,
            200,
        )
        activity = self.client.get("/api/me/activity").json()
        self.assertEqual([item["tipo"] for item in activity], ["REVIEW", "FAVORITO", "FAVORITO"])
        self.assertEqual((activity[1]["alvo_tipo"], activity[1]["alvo_id"]), ("POI", "poi_lello"))
        other = TestClient(app)
        try:
            other_credentials = {"email": "outro@example.com", "password": "senha-segura"}
            self.assertEqual(
                other.post("/api/auth/register", json={"nome": "Outro", **other_credentials}).status_code,
                201,
            )
            self.assertEqual(other.post("/api/auth/login", json=other_credentials).status_code, 200)
            duplicate = self.client.put("/api/me", json={
                "nome": "Ana Silva", "email": other_credentials["email"], "pais_origem": "PT",
            })
            self.assertEqual(duplicate.status_code, 409)
            self.assertEqual(self.client.get("/api/me").json()["email"], credentials["email"])
            self.assertEqual(other.get("/api/me/favorites").json(), [])
            self.assertEqual(other.get("/api/me/favorite-pois").json(), [])
            self.assertEqual(other.get("/api/me/activity").json(), [])
            self.assertEqual(other.delete("/api/me/favorites/dest_porto").status_code, 404)
            self.assertEqual(other.delete("/api/me/favorite-pois/poi_lello").status_code, 404)
            self.assertEqual(len(self.client.get("/api/me/favorites").json()), 1)
            self.assertEqual(len(self.client.get("/api/me/favorite-pois").json()), 1)
        finally:
            other.close()
        self.assertEqual(self.client.delete("/api/me/favorites/dest_porto").status_code, 200)
        self.assertEqual(self.client.get("/api/me/favorites").json(), [])
        self.assertEqual(self.client.delete("/api/me/favorite-pois/poi_lello").status_code, 200)
        self.assertEqual(self.client.get("/api/me/favorite-pois").json(), [])
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    @unittest.skipUnless(os.getenv("TEST_MONGODB_URI") and os.getenv("TEST_QDRANT_URL"), "MongoDB e Qdrant de teste necessários")
    def test_pesquisa_recomendacao_e_eliminacao_nas_tres_bases(self) -> None:
        mongo_client = MongoClient(os.environ["TEST_MONGODB_URI"])
        qclient = QdrantClient(url=os.environ["TEST_QDRANT_URL"], check_compatibility=False)
        name = "test_" + uuid.uuid4().hex
        self.addCleanup(mongo_client.close)
        self.addCleanup(qclient.close)
        self.addCleanup(mongo_client.drop_database, name)
        self.addCleanup(qclient.delete_collection, name)
        qclient.create_collection(name, vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE))
        mongo = MongoMediator(mongo_client[name])
        qdrant = QdrantMediator(qclient, name)
        app.dependency_overrides[get_mongo_mediator] = lambda: mongo
        app.dependency_overrides[get_qdrant] = lambda: qdrant
        embedder = MagicMock()
        embedder.codificar_um.return_value = [1.0, 0.0, 0.0]
        credentials = {"email": "tres-bases@example.com", "password": "senha-segura"}
        registration = self.client.post("/api/auth/register", json={"nome": "Teste", **credentials})
        self.assertEqual(registration.status_code, 201)
        self.assertEqual(self.client.post("/api/auth/login", json=credentials).status_code, 200)
        with psycopg.connect(self.url, autocommit=True) as connection:
            connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
            connection.execute(
                """UPDATE utilizador SET tipo_utilizador_id =
                   (SELECT tipo_utilizador_id FROM tipo_utilizador WHERE nome = 'Administrador')
                   WHERE utilizador_id = %s""", (registration.json()["utilizador_id"],),
            )
        with (
            patch.object(app.state, "qdrant", qdrant, create=True),
            patch("app.admin.get_embedder", return_value=embedder),
            patch("app.semantic.get_embedder", return_value=embedder),
            patch("app.dependencies.get_postgres_mediator", app.dependency_overrides[get_postgres_mediator]),
        ):
            destination = self.client.post("/api/admin/destinations", json={
                "nome": "Teste", "pais": "Portugal", "latitude": 41, "longitude": -8,
            }).json()["id"]
            data = {"destino_id": destination, "nome": "Museu", "tipo": "museu", "latitude": 41, "longitude": -8}
            primeiro = self.client.post("/api/admin/pois", json=data).json()["id"]
            segundo = self.client.post("/api/admin/pois", json={**data, "nome": "Galeria"}).json()["id"]
            self.assertEqual(set(qdrant.ids_existentes([primeiro, segundo])), {primeiro, segundo})
            pesquisa = self.client.get("/api/search", params={"q": "arte"})
            self.assertEqual(pesquisa.status_code, 200, pesquisa.text)
            self.assertEqual({p["id"] for p in pesquisa.json()}, {primeiro, segundo})
            self.assertEqual(self.client.get("/api/me/activity").json()[0]["termo_pesquisa"], "arte")
            self.assertEqual(self.client.post(
                f"/api/me/reviews/POI/{primeiro}", json={"rating": 5, "comentario": "Bom"},
            ).status_code, 201)
            recomendacoes = self.client.get("/api/me/recommendations")
            self.assertEqual(recomendacoes.status_code, 200, recomendacoes.text)
            self.assertEqual([p["id"] for p in recomendacoes.json()], [segundo])
            self.assertEqual(self.client.delete(f"/api/admin/pois/{primeiro}").status_code, 200)
            self.assertEqual(qdrant.ids_existentes([primeiro]), [])
            self.assertIsNone(mongo.obter_poi(primeiro))
            self.assertEqual(mongo.reviews_do_utilizador(registration.json()["utilizador_id"]), [])

    @unittest.skipUnless(os.getenv("TEST_MONGODB_URI"), "TEST_MONGODB_URI não configurada")
    def test_admin_destinos_e_restricoes(self) -> None:
        mongo_client = MongoClient(os.environ["TEST_MONGODB_URI"])
        dbname = "test_" + uuid.uuid4().hex
        database = mongo_client[dbname]
        created = False
        try:
            if database.list_collection_names():
                raise RuntimeError("A base temporária já existe.")
            created = True
            database.destinos.create_index("nome", unique=True)
            app.dependency_overrides[get_mongo_mediator] = lambda: MongoMediator(database)
            credentials = {"email": "admin-teste@example.com", "password": "senha-segura"}
            registered = self.client.post("/api/auth/register", json={"nome": "Admin", **credentials})
            self.assertEqual(registered.status_code, 201, registered.text)
            self.assertEqual(self.client.post("/api/auth/login", json=credentials).status_code, 200)
            url = "/api/admin/destinations"
            self.assertEqual(self.client.get(url).status_code, 403)
            with psycopg.connect(self.url, autocommit=True) as connection:
                connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
                connection.execute(
                    """UPDATE utilizador SET tipo_utilizador_id =
                       (SELECT tipo_utilizador_id FROM tipo_utilizador WHERE nome = 'Administrador')
                       WHERE utilizador_id = %s""",
                    (registered.json()["utilizador_id"],),
                )
            data = {"nome": "Braga", "pais": "Portugal", "latitude": 41.55, "longitude": -8.42}
            response = self.client.post(url, json=data)
            self.assertEqual(response.status_code, 201, response.text)
            destination = response.json()
            destination_id = destination["id"]
            self.assertEqual(destination["centro"]["coordinates"], [-8.42, 41.55])
            self.assertEqual(self.client.post(url, json=data).status_code, 409)
            self.assertEqual(len(self.client.get(url).json()), 1)
            poi_url = "/api/admin/pois"
            poi_data = {
                "destino_id": destination_id, "nome": "Museu", "tipo": "museu",
                "latitude": 41.55, "longitude": -8.42,
            }
            self.assertEqual(self.client.post(poi_url, json={**poi_data, "destino_id": "ausente"}).status_code, 404)
            response = self.client.post(poi_url, json=poi_data)
            self.assertEqual(response.status_code, 201, response.text)
            poi_id = response.json()["id"]
            self.assertEqual(response.json()["localizacao"]["coordinates"], [-8.42, 41.55])
            self.assertEqual(database.destinos.find_one({"_id": destination_id})["n_pois"], 1)
            self.assertEqual(self.client.get("/api/pois/" + poi_id).json()["nome"], "Museu")
            cover_url = f"{poi_url}/{poi_id}/cover"
            database.pois.update_one({"_id": poi_id}, {"$set": {"capa_url": "https://example.com/old.jpg"}})
            self.assertEqual(self.client.get("/api/pois/" + poi_id).json()["capa_url"], "https://example.com/old.jpg")
            ficheiro = BytesIO()
            Image.new("RGB", (50, 25), "red").save(ficheiro, format="PNG")
            self.assertEqual(self.client.put(cover_url, content=ficheiro.getvalue()).status_code, 200)
            first_url = self.client.get("/api/pois/" + poi_id).json()["capa_url"]
            ficheiro = BytesIO()
            Image.new("RGB", (50, 25), "blue").save(ficheiro, format="PNG")
            self.assertEqual(self.client.put(cover_url, content=ficheiro.getvalue()).status_code, 200)
            saved_url = self.client.get("/api/pois/" + poi_id).json()["capa_url"]
            self.assertNotEqual(first_url, saved_url)
            self.assertEqual(database.poi_capas.count_documents({"_id": poi_id}), 1)
            self.assertIsInstance(database.poi_capas.find_one({"_id": poi_id})["dados"], bytes)
            with TestClient(app) as visitor:
                response = visitor.get(saved_url)
                self.assertEqual(response.status_code, 200)
                with Image.open(BytesIO(response.content)) as image:
                    self.assertEqual(image.size, (50, 25))
                    self.assertEqual(image.format, "JPEG")
            self.assertNotIn("dados", self.client.get(poi_url).json()[0])
            self.assertEqual(self.client.delete(f"{url}/{destination_id}").status_code, 409)
            self.assertEqual(self.client.put(f"/api/me/favorite-pois/{poi_id}").status_code, 200)
            review = self.client.post(
                f"/api/me/reviews/POI/{poi_id}", json={"rating": 5, "comentario": "Bom"},
            )
            self.assertEqual(review.status_code, 201, review.text)
            other_poi = self.client.post(poi_url, json={**poi_data, "nome": "Outro"}).json()["id"]
            self.assertEqual(self.client.put(f"/api/me/favorite-pois/{other_poi}").status_code, 200)
            self.assertEqual(
                self.client.post(f"/api/me/reviews/POI/{other_poi}", json={"rating": 4, "comentario": ""}).status_code,
                201,
            )
            other = TestClient(app)
            self.addCleanup(other.close)
            other_credentials = {"email": "segundo-admin-teste@example.com", "password": "senha-segura"}
            self.assertEqual(other.post("/api/auth/register", json={"nome": "Outro", **other_credentials}).status_code, 201)
            self.assertEqual(other.post("/api/auth/login", json=other_credentials).status_code, 200)
            self.assertEqual(other.put(f"/api/me/favorite-pois/{poi_id}").status_code, 200)
            self.assertEqual(other.post(
                f"/api/me/reviews/POI/{poi_id}", json={"rating": 3, "comentario": "Visita"},
            ).status_code, 201)
            database.reviews.insert_one({"alvo_tipo": "DESTINO", "alvo_id": poi_id})
            with psycopg.connect(self.url, autocommit=True) as connection:
                connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
                connection.execute(
                    """INSERT INTO historico_atividade (utilizador_id, tipo, alvo_tipo, alvo_id)
                       VALUES (%s, 'FAVORITO', 'DESTINO', %s)""",
                    (registered.json()["utilizador_id"], poi_id),
                )
            with patch.object(MongoMediator, "eliminar_poi", side_effect=OperationFailure("teste")):
                with self.assertLogs("app.admin", level="ERROR"):
                    self.assertEqual(self.client.delete(f"{poi_url}/{poi_id}").status_code, 503)
            self.assertEqual(len(other.get("/api/me/favorite-pois").json()), 1)
            self.assertEqual(len(other.get("/api/me/reviews").json()), 1)
            self.assertEqual(self.client.delete(f"{poi_url}/{poi_id}").status_code, 200)
            self.assertEqual(other.get("/api/me/favorite-pois").json(), [])
            self.assertEqual(other.get("/api/me/reviews").json(), [])
            self.assertEqual(other.get("/api/me/activity").json(), [])
            self.assertEqual([item["poi_id"] for item in self.client.get("/api/me/favorite-pois").json()], [other_poi])
            self.assertEqual([item["alvo_id"] for item in self.client.get("/api/me/reviews").json()], [other_poi])
            self.assertEqual(database.reviews.count_documents({"alvo_tipo": "POI", "alvo_id": poi_id}), 0)
            self.assertEqual(database.reviews.count_documents({"alvo_tipo": "DESTINO", "alvo_id": poi_id}), 1)
            with psycopg.connect(self.url, autocommit=True) as connection:
                connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM historico_atividade WHERE alvo_tipo = 'POI' AND alvo_id = %s",
                    (poi_id,),
                ).fetchone()[0], 0)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM historico_atividade WHERE alvo_tipo = 'DESTINO' AND alvo_id = %s",
                    (poi_id,),
                ).fetchone()[0], 1)
            self.assertEqual(database.poi_capas.count_documents({"_id": poi_id}), 0)
            self.assertEqual(self.client.get(saved_url).status_code, 404)
            self.assertEqual(self.client.delete(f"{poi_url}/{poi_id}").status_code, 404)
            self.assertEqual(self.client.delete(f"{poi_url}/{other_poi}").status_code, 200)
            self.assertEqual(database.destinos.find_one({"_id": destination_id})["n_pois"], 0)
            retry_poi = self.client.post(poi_url, json={**poi_data, "nome": "Recuperação"}).json()["id"]
            self.assertEqual(self.client.put(f"/api/me/favorite-pois/{retry_poi}").status_code, 200)
            self.assertEqual(self.client.post(
                f"/api/me/reviews/POI/{retry_poi}", json={"rating": 4, "comentario": "Teste"},
            ).status_code, 201)
            bloquear_poi = PostgresMediator.bloquear_poi

            @contextmanager
            def falhar_antes_do_commit(postgres, alvo):
                with bloquear_poi(postgres, alvo):
                    yield
                    raise psycopg.OperationalError("falha simulada no commit")

            with patch.object(PostgresMediator, "bloquear_poi", falhar_antes_do_commit):
                with self.assertLogs("app.admin", level="ERROR"):
                    self.assertEqual(self.client.delete(f"{poi_url}/{retry_poi}").status_code, 503)
            self.assertIsNone(database.pois.find_one({"_id": retry_poi}))
            self.assertEqual(len(self.client.get("/api/me/favorite-pois").json()), 1)
            self.assertEqual(self.client.delete(f"{poi_url}/{retry_poi}").status_code, 404)
            self.assertEqual(self.client.get("/api/me/favorite-pois").json(), [])
            self.assertFalse(any(
                item["alvo_tipo"] == "POI" and item["alvo_id"] == retry_poi
                for item in self.client.get("/api/me/activity").json()
            ))
            database.pois.insert_one({"_id": "p1", "destino_id": destination_id})
            self.assertEqual(self.client.delete(f"{url}/{destination_id}").status_code, 409)
            database.pois.delete_one({"_id": "p1"})
            database.reviews.insert_one({"alvo_tipo": "DESTINO", "alvo_id": destination_id})
            self.assertEqual(self.client.delete(f"{url}/{destination_id}").status_code, 409)
            database.reviews.delete_one({"alvo_id": destination_id})
            self.assertEqual(self.client.put(f"/api/me/favorites/{destination_id}").status_code, 200)
            self.assertEqual(self.client.delete(f"{url}/{destination_id}").status_code, 409)
            self.assertEqual(self.client.delete(f"/api/me/favorites/{destination_id}").status_code, 200)
            self.assertEqual(self.client.delete(f"{url}/{destination_id}").status_code, 200)
            self.assertEqual(self.client.delete(f"{url}/{destination_id}").status_code, 404)
            with psycopg.connect(self.url, autocommit=True) as connection:
                connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
                connection.execute(
                    """UPDATE utilizador SET tipo_utilizador_id =
                       (SELECT tipo_utilizador_id FROM tipo_utilizador WHERE nome = 'Turista')
                       WHERE utilizador_id = %s""",
                    (registered.json()["utilizador_id"],),
                )
            self.assertEqual(self.client.get(url).status_code, 403)
        finally:
            if created:
                mongo_client.drop_database(dbname)
            mongo_client.close()

    @unittest.skipUnless(os.getenv("TEST_MONGODB_URI"), "TEST_MONGODB_URI não configurada")
    def test_eliminacao_aguarda_review_para_apagar_historico(self) -> None:
        mongo_client = MongoClient(os.environ["TEST_MONGODB_URI"])
        dbname = "test_" + uuid.uuid4().hex
        database = mongo_client[dbname]
        if database.list_collection_names():
            mongo_client.close()
            self.fail("A base temporária já existe.")
        self.addCleanup(mongo_client.close)
        self.addCleanup(mongo_client.drop_database, dbname)
        database.destinos.insert_one({"_id": "dest_concurrent", "nome": "Destino", "n_pois": 1})
        database.pois.insert_one({"_id": "poi_concurrent", "nome": "Lugar", "destino_id": "dest_concurrent"})
        app.dependency_overrides[get_mongo_mediator] = lambda: MongoMediator(database)
        credentials = {"email": "concurrent@example.com", "password": "senha-segura"}
        registered = self.client.post("/api/auth/register", json={"nome": "Admin", **credentials})
        self.assertEqual(registered.status_code, 201)
        self.assertEqual(self.client.post("/api/auth/login", json=credentials).status_code, 200)
        with psycopg.connect(self.url, autocommit=True) as connection:
            connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
            connection.execute(
                """UPDATE utilizador SET tipo_utilizador_id =
                   (SELECT tipo_utilizador_id FROM tipo_utilizador WHERE nome = 'Administrador')
                   WHERE utilizador_id = %s""",
                (registered.json()["utilizador_id"],),
            )
        reviewer = TestClient(app)
        self.addCleanup(reviewer.close)
        self.assertEqual(reviewer.post("/api/auth/login", json=credentials).status_code, 200)
        review_written = threading.Event()
        allow_history = threading.Event()
        delete_has_lock = threading.Event()
        criar_review = MongoMediator.criar_review
        remover_dados = PostgresMediator.remover_dados_poi

        def review_aguarda(mediator, *args):
            review = criar_review(mediator, *args)
            review_written.set()
            if not allow_history.wait(10):
                raise TimeoutError("Teste não libertou a review.")
            return review

        def remover_apos_lock(mediator, poi_id):
            delete_has_lock.set()
            return remover_dados(mediator, poi_id)

        with patch.object(MongoMediator, "criar_review", review_aguarda), \
             patch.object(PostgresMediator, "remover_dados_poi", remover_apos_lock), \
             ThreadPoolExecutor(max_workers=2) as executor:
            future_review = executor.submit(
                reviewer.post, "/api/me/reviews/POI/poi_concurrent",
                json={"rating": 5, "comentario": "Teste"},
            )
            try:
                self.assertTrue(review_written.wait(10))
                future_delete = executor.submit(self.client.delete, "/api/admin/pois/poi_concurrent")
                self.assertFalse(delete_has_lock.wait(0.5))
            finally:
                allow_history.set()
            self.assertEqual(future_review.result(timeout=10).status_code, 201)
            self.assertEqual(future_delete.result(timeout=10).status_code, 200)
        self.assertTrue(delete_has_lock.is_set())
        self.assertEqual(database.reviews.count_documents({"alvo_tipo": "POI", "alvo_id": "poi_concurrent"}), 0)
        self.assertEqual(self.client.get("/api/me/activity").json(), [])

    @unittest.skipUnless(os.getenv("TEST_MONGODB_URI"), "TEST_MONGODB_URI não configurada")
    def test_real_postgres_and_mongo_review(self) -> None:
        mongo_client = MongoClient(os.environ["TEST_MONGODB_URI"])
        dbname = "test_" + uuid.uuid4().hex
        database = mongo_client[dbname]
        created = False
        try:
            if database.list_collection_names():
                raise RuntimeError("A base temporária já existe.")
            created = True
            database.reviews.create_index(
                [("utilizador_id", 1), ("alvo_tipo", 1), ("alvo_id", 1)],
            )
            database.pois.insert_one({"_id": "poi_test", "nome": "Teste"})
            database.destinos.insert_one({"_id": "dest_test", "nome": "Destino teste"})
            app.dependency_overrides[get_mongo_mediator] = lambda: MongoMediator(database)
            credentials = {"email": "integracao@example.com", "password": "senha-segura"}
            registered = self.client.post("/api/auth/register", json={"nome": "Teste", **credentials})
            self.assertEqual(registered.status_code, 201, registered.text)
            user_id = registered.json()["utilizador_id"]
            self.assertEqual(self.client.post("/api/auth/login", json=credentials).status_code, 200)
            response = self.client.post(
                "/api/me/reviews/POI/poi_test", json={"rating": 5, "comentario": "Teste"},
            )
            self.assertEqual(response.status_code, 201, response.text)
            first_review_id = response.json()["id"]
            response = self.client.post(
                "/api/me/reviews/POI/poi_test", json={"rating": 3, "comentario": "Outra visita"},
            )
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(database.reviews.count_documents({"utilizador_id": user_id}), 2)
            poi = database.pois.find_one({"_id": "poi_test"})
            self.assertEqual((poi["n_reviews"], poi["rating_medio"]), (2, 4))
            own_reviews = self.client.get("/api/me/reviews").json()
            self.assertEqual([item["rating"] for item in own_reviews], [3, 5])
            self.assertTrue(all(item["alvo_nome"] == "Teste" for item in own_reviews))
            destination_review = self.client.post(
                "/api/me/reviews/DESTINO/dest_test", json={"rating": 1, "comentario": "Destino"},
            )
            self.assertEqual(destination_review.status_code, 201, destination_review.text)
            self.assertIn("Destino teste", [item["alvo_nome"] for item in self.client.get("/api/me/reviews").json()])
            self.assertEqual(database.destinos.find_one({"_id": "dest_test"})["rating_medio"], 1)
            self.assertEqual(self.client.get(
                "/api/reviews", params={"alvo_tipo": "DESTINO", "alvo_id": "dest_test"},
            ).json()[0]["comentario"], "Destino")
            updated = self.client.put("/api/me", json={
                "nome": "Nome atualizado", "email": credentials["email"], "pais_origem": None,
            })
            self.assertEqual(updated.status_code, 200, updated.text)
            for tipo, alvo in (("POI", "poi_test"), ("DESTINO", "dest_test")):
                reviews = self.client.get("/api/reviews", params={"alvo_tipo": tipo, "alvo_id": alvo})
                self.assertEqual(reviews.status_code, 200, reviews.text)
                self.assertTrue(all(review["utilizador_nome"] == "Nome atualizado" for review in reviews.json()))
            self.assertTrue(all(
                review["utilizador_nome"] == "Nome atualizado" for review in self.client.get("/api/me/reviews").json()
            ))
            self.assertEqual(database.reviews.find_one({"utilizador_id": user_id})["utilizador_nome"], "Teste")
            self.assertEqual(self.client.delete(f"/api/me/reviews/{destination_review.json()['id']}").status_code, 200)
            self.assertEqual(database.destinos.find_one({"_id": "dest_test"})["n_reviews"], 0)
            self.assertEqual(self.client.get("/api/me/activity").json()[0]["tipo"], "REVIEW")
            other = TestClient(app)
            try:
                public_reviews = other.get("/api/reviews", params={"alvo_tipo": "POI", "alvo_id": "poi_test"})
                self.assertEqual(public_reviews.status_code, 200, public_reviews.text)
                self.assertTrue(all(review["utilizador_nome"] == "Nome atualizado" for review in public_reviews.json()))
                self.assertEqual(other.get("/api/me/activity").status_code, 401)
                self.assertEqual(other.delete(f"/api/me/reviews/{first_review_id}").status_code, 401)
                other_credentials = {"email": "outra-review@example.com", "password": "senha-segura"}
                self.assertEqual(
                    other.post("/api/auth/register", json={"nome": "Outra", **other_credentials}).status_code,
                    201,
                )
                self.assertEqual(other.post("/api/auth/login", json=other_credentials).status_code, 200)
                self.assertEqual(other.get("/api/me/reviews").json(), [])
                self.assertEqual(other.delete(f"/api/me/reviews/{first_review_id}").status_code, 404)
                self.assertEqual(database.reviews.count_documents({"utilizador_id": user_id, "alvo_tipo": "POI"}), 2)
            finally:
                other.close()
            with patch.object(MongoMediator, "_recalcular_rating", side_effect=RuntimeError("falhou")):
                with self.assertRaises(RuntimeError):
                    MongoMediator(database).eliminar_review(first_review_id, user_id)
            self.assertEqual(database.reviews.count_documents({"utilizador_id": user_id, "alvo_tipo": "POI"}), 2)
            self.assertEqual(self.client.delete(f"/api/me/reviews/{first_review_id}").status_code, 200)
            self.assertEqual(self.client.delete(f"/api/me/reviews/{first_review_id}").status_code, 404)
            poi = database.pois.find_one({"_id": "poi_test"})
            self.assertEqual((poi["n_reviews"], poi["rating_medio"]), (1, 3))
            second_review_id = response.json()["id"]
            self.assertEqual(self.client.delete(f"/api/me/reviews/{second_review_id}").status_code, 200)
            poi = database.pois.find_one({"_id": "poi_test"})
            self.assertEqual((poi["n_reviews"], poi["rating_medio"], poi["reviews_recentes"]), (0, None, []))
        finally:
            if created:
                mongo_client.drop_database(dbname)
            mongo_client.close()


if __name__ == "__main__":
    unittest.main()
