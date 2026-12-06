import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from pymongo.errors import DuplicateKeyError
from starlette.middleware.sessions import SessionMiddleware

from app.dependencies import get_mongo_mediator, get_postgres_mediator
from app.main import app
from app.mediators.postgres_mediator import EmailExistenteError, HistoricoError

if not any(middleware.cls is SessionMiddleware for middleware in app.user_middleware):
    app.add_middleware(SessionMiddleware, secret_key="test-secret-for-session-authentication-only")


class UserApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.postgres = MagicMock()
        self.mongo = MagicMock()
        self.user = {"utilizador_id": 1, "nome": "Ana", "email": "ana@example.com"}
        self.postgres.obter_utilizador.return_value = self.user
        self.postgres.obter_utilizador_por_email.return_value = {
            **self.user, "password_hash": PasswordHasher().hash("senha-segura"),
        }
        app.dependency_overrides[get_postgres_mediator] = lambda: self.postgres
        app.dependency_overrides[get_mongo_mediator] = lambda: self.mongo
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.addCleanup(app.dependency_overrides.clear)

    def login(self) -> None:
        response = self.client.post(
            "/api/auth/login", json={"email": "ana@example.com", "password": "senha-segura"},
        )
        self.assertEqual(response.status_code, 200)

    def test_authentication_and_session_isolation(self) -> None:
        self.assertEqual(self.client.get("/api/me").status_code, 401)
        response = self.client.post(
            "/api/auth/login", json={"email": "ana@example.com", "password": "senha-errada"},
        )
        self.assertEqual(response.status_code, 401)
        self.login()
        self.assertEqual(self.client.get("/api/me").json(), self.user)
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    def test_registration_hashes_password_and_reports_duplicate(self) -> None:
        self.postgres.criar_utilizador.return_value = self.user
        data = {"nome": "Ana", "email": "ANA@example.com", "password": "senha-segura"}
        self.assertEqual(self.client.post("/api/auth/register", json=data).status_code, 201)
        args = self.postgres.criar_utilizador.call_args.args
        self.assertEqual(args[1], "ana@example.com")
        self.assertNotEqual(args[2], data["password"])
        self.assertTrue(PasswordHasher().verify(args[2], data["password"]))
        self.postgres.criar_utilizador.side_effect = EmailExistenteError
        self.assertEqual(self.client.post("/api/auth/register", json=data).status_code, 409)

    def test_favorite_validates_mongo_and_uses_logged_in_user(self) -> None:
        self.login()
        self.mongo.obter_destino.return_value = None
        self.assertEqual(self.client.put("/api/me/favorites/inexistente").status_code, 404)
        self.postgres.adicionar_favorito.assert_not_called()
        self.mongo.obter_destino.return_value = {"id": "dest_porto"}
        self.assertEqual(self.client.put("/api/me/favorites/dest_porto").status_code, 200)
        self.postgres.adicionar_favorito.assert_called_once_with(1, "dest_porto")

    def test_poi_favorite_requires_session_and_valid_target(self) -> None:
        url = "/api/me/favorite-pois/poi_lello"
        self.assertEqual(self.client.put(url).status_code, 401)
        self.login()
        self.mongo.obter_poi.return_value = None
        self.assertEqual(self.client.put(url).status_code, 404)
        self.postgres.adicionar_favorito_poi.assert_not_called()
        self.mongo.obter_poi.return_value = {"id": "poi_lello"}
        self.assertEqual(self.client.put(url).status_code, 200)
        self.postgres.adicionar_favorito_poi.assert_called_once_with(1, "poi_lello")
        self.postgres.remover_favorito_poi.return_value = False
        self.assertEqual(self.client.delete(url).status_code, 404)

    def test_poi_favorites_show_names_and_keep_removed_pois_removable(self) -> None:
        self.login()
        self.postgres.listar_favoritos_poi.return_value = [
            {"poi_id": "poi_lello"}, {"poi_id": "poi_removido"},
        ]
        self.mongo.obter_pois.return_value = [{"id": "poi_lello", "nome": "Livraria Lello"}]
        response = self.client.get("/api/me/favorite-pois")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [
            {"poi_id": "poi_lello", "nome": "Livraria Lello"},
            {"poi_id": "poi_removido", "nome": None},
        ])

    def test_review_and_history_failure_are_explicit(self) -> None:
        self.login()
        self.mongo.guardar_review.return_value = {"id": "review_1"}
        url = "/api/me/reviews/POI/poi_clerigos"
        self.assertEqual(self.client.put(url, json={"rating": 6, "comentario": ""}).status_code, 422)
        self.assertEqual(self.client.put(url, json={"rating": 5, "comentario": "Bom"}).status_code, 200)
        self.mongo.guardar_review.assert_called_once_with(1, "Ana", "POI", "poi_clerigos", 5, "Bom")
        self.postgres.registar_review.assert_called_once_with(1, "POI", "poi_clerigos")
        self.postgres.registar_review.side_effect = HistoricoError("falhou")
        with self.assertLogs("app.users", level="ERROR"):
            response = self.client.put(url, json={"rating": 4, "comentario": "Bom"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("Review guardada", response.json()["detail"])

    def test_nova_review_exige_sessao_e_regista_historico(self) -> None:
        url = "/api/me/reviews/POI/poi_clerigos"
        data = {"rating": 5, "comentario": "Bom"}
        self.assertEqual(self.client.post(url, json=data).status_code, 401)
        self.login()
        self.mongo.criar_review.return_value = {"id": "review_1"}
        self.assertEqual(self.client.post(url, json=data).status_code, 201)
        self.mongo.criar_review.assert_called_once_with(1, "Ana", "POI", "poi_clerigos", 5, "Bom")
        self.postgres.registar_review.assert_called_once_with(1, "POI", "poi_clerigos")
        self.mongo.criar_review.return_value = None
        self.assertEqual(self.client.post(url, json=data).status_code, 404)
        self.postgres.registar_review.assert_called_once()

    def test_nova_review_indica_erro_de_indice_e_falha_do_historico(self) -> None:
        self.login()
        url = "/api/me/reviews/POI/poi_clerigos"
        data = {"rating": 5, "comentario": "Bom"}
        self.mongo.criar_review.side_effect = DuplicateKeyError("índice único")
        with self.assertLogs("app.users", level="ERROR"):
            response = self.client.post(url, json=data)
        self.assertEqual(response.status_code, 409)
        self.assertIn("índices", response.json()["detail"])
        self.postgres.registar_review.assert_not_called()
        self.mongo.criar_review.side_effect = None
        self.mongo.criar_review.return_value = {"id": "review_1"}
        self.postgres.registar_review.side_effect = HistoricoError("falhou")
        with self.assertLogs("app.users", level="ERROR"):
            response = self.client.post(url, json=data)
        self.assertEqual(response.status_code, 503)
        self.assertIn("Review guardada", response.json()["detail"])

    def test_preferences_reject_duplicates(self) -> None:
        self.login()
        response = self.client.put(
            "/api/me/preferences",
            json={"preferencias": [{"preferencia_id": 1, "peso": 3}, {"preferencia_id": 1, "peso": 4}]},
        )
        self.assertEqual(response.status_code, 422)
        self.postgres.guardar_preferencias.assert_not_called()


if __name__ == "__main__":
    unittest.main()
