import os
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock

import psycopg
from psycopg import sql
from pymongo import MongoClient
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.dependencies import get_mongo_mediator, get_postgres_mediator
from app.main import app
from app.mediators.mongo_mediator import MongoMediator
from app.mediators.postgres_mediator import PostgresMediator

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
            response = self.client.post(
                "/api/me/reviews/POI/poi_test", json={"rating": 3, "comentario": "Outra visita"},
            )
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(database.reviews.count_documents({"utilizador_id": user_id}), 2)
            poi = database.pois.find_one({"_id": "poi_test"})
            self.assertEqual((poi["n_reviews"], poi["rating_medio"]), (2, 4))
            self.assertEqual(self.client.get("/api/me/activity").json()[0]["tipo"], "REVIEW")
            other = TestClient(app)
            try:
                self.assertEqual(other.get("/api/me/activity").status_code, 401)
            finally:
                other.close()
        finally:
            if created:
                mongo_client.drop_database(dbname)
            mongo_client.close()


if __name__ == "__main__":
    unittest.main()
