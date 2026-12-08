import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from PIL import Image
from pymongo.errors import DuplicateKeyError, OperationFailure
from starlette.middleware.sessions import SessionMiddleware

from app.dependencies import get_mongo_mediator, get_postgres_mediator
from app.main import app
from app.admin import MAX_CAPA_BYTES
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

    def test_tipos_poi_sao_publicos_mas_criacao_exige_administrador(self) -> None:
        self.mongo.listar_tipos_poi.return_value = ["museu"]
        response = self.client.get("/api/poi-types")
        self.assertEqual(response.json(), ["museu"])
        url = "/api/admin/poi-types"
        self.assertEqual(self.client.post(url, json={"nome": "Estádio"}).status_code, 401)
        self.login()
        self.assertEqual(self.client.post(url, json={"nome": "Estádio"}).status_code, 403)
        self.mongo.criar_tipo_poi.assert_not_called()
        self.user["tipo_utilizador"] = "Administrador"
        response = self.client.post(url, json={"nome": " Estádio "})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), {"nome": "estádio"})
        self.mongo.criar_tipo_poi.assert_called_once_with("estádio")
        self.assertEqual(self.client.post(url, json={"nome": "  "}).status_code, 422)
        self.assertEqual(self.client.post(url, json={"nome": "MUSEU"}).status_code, 409)
        self.mongo.criar_tipo_poi.side_effect = DuplicateKeyError("duplicado")
        self.assertEqual(self.client.post(url, json={"nome": "estádio"}).status_code, 409)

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

    def test_atualizar_perfil_exige_sessao_e_valida_dados(self) -> None:
        data = {"nome": " Ana Silva ", "email": "ANA@example.com", "pais_origem": "PT"}
        self.assertEqual(self.client.put("/api/me", json=data).status_code, 401)
        self.login()
        self.assertEqual(self.client.put("/api/me", json={**data, "nome": "  "}).status_code, 422)
        self.assertEqual(self.client.put("/api/me", json={**data, "pais_origem": "Portugal"}).status_code, 422)
        self.postgres.atualizar_perfil.return_value = {**self.user, "nome": "Ana Silva"}
        response = self.client.put("/api/me", json=data)
        self.assertEqual(response.status_code, 200)
        self.postgres.atualizar_perfil.assert_called_once_with(1, "Ana Silva", "ana@example.com", "PT")
        self.postgres.atualizar_perfil.side_effect = EmailExistenteError
        self.assertEqual(self.client.put("/api/me", json=data).status_code, 409)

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

    def test_listar_reviews_do_perfil_exige_sessao_e_usa_utilizador_atual(self) -> None:
        self.assertEqual(self.client.get("/api/me/reviews").status_code, 401)
        self.login()
        self.mongo.reviews_do_perfil.return_value = [
            {"id": "review_1", "rating": 2, "alvo_nome": "Livraria Lello", "utilizador_nome": "Nome antigo"},
        ]
        response = self.client.get("/api/me/reviews")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["rating"], 2)
        self.assertEqual(response.json()[0]["utilizador_nome"], "Ana")
        self.mongo.reviews_do_perfil.assert_called_once_with(1)

    def test_eliminar_review_exige_sessao_e_usa_utilizador_atual(self) -> None:
        url = "/api/me/reviews/review_1"
        self.assertEqual(self.client.delete(url).status_code, 401)
        self.login()
        self.mongo.eliminar_review.return_value = False
        self.assertEqual(self.client.delete(url).status_code, 404)
        self.mongo.eliminar_review.assert_called_with("review_1", 1)
        self.mongo.eliminar_review.return_value = True
        self.assertEqual(self.client.delete(url).status_code, 200)

    def test_preferences_reject_duplicates(self) -> None:
        self.login()
        response = self.client.put(
            "/api/me/preferences",
            json={"preferencias": [{"preferencia_id": 1, "peso": 3}, {"preferencia_id": 1, "peso": 4}]},
        )
        self.assertEqual(response.status_code, 422)
        self.postgres.guardar_preferencias.assert_not_called()

    def test_admin_destinations_require_role_and_validate(self) -> None:
        url = "/api/admin/destinations"
        data = {"nome": " Braga ", "pais": " Portugal ", "latitude": 41.55, "longitude": -8.42}
        self.assertEqual(self.client.get(url).status_code, 401)
        self.login()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, json=data).status_code, 403)
        self.assertEqual(self.client.delete(f"{url}/dest_1").status_code, 403)
        self.user["tipo_utilizador"] = "Administrador"
        self.mongo.listar_destinos_admin.return_value = [{"id": "dest_1", "nome": "Porto"}]
        self.assertEqual(self.client.get(url).json()[0]["id"], "dest_1")
        self.assertEqual(self.client.post(url, json={**data, "latitude": 91}).status_code, 422)
        self.assertEqual(self.client.post(url, json={**data, "nome": "  "}).status_code, 422)
        self.mongo.criar_destino.return_value = {"id": "dest_new", "nome": "Braga"}
        self.assertEqual(self.client.post(url, json=data).status_code, 201)
        self.mongo.criar_destino.assert_called_once_with("Braga", "Portugal", "", "", 41.55, -8.42)
        self.mongo.criar_destino.side_effect = DuplicateKeyError("duplicado")
        self.assertEqual(self.client.post(url, json=data).status_code, 409)

    def test_admin_remove_destino_respeita_dependencias(self) -> None:
        self.login()
        self.user["tipo_utilizador"] = "Administrador"
        url = "/api/admin/destinations/dest_1"
        self.postgres.destino_tem_favoritos.return_value = True
        self.assertEqual(self.client.delete(url).status_code, 409)
        self.mongo.eliminar_destino.assert_not_called()
        self.postgres.destino_tem_favoritos.return_value = False
        for result, status in [("dependencias", 409), ("ausente", 404), ("eliminado", 200)]:
            self.mongo.eliminar_destino.return_value = result
            self.assertEqual(self.client.delete(url).status_code, status)

    def test_admin_pois_exige_permissao_e_valida_dados(self) -> None:
        url = "/api/admin/pois"
        data = {
            "destino_id": "dest_1", "nome": " Museu ", "tipo": " museu ",
            "latitude": 41.15, "longitude": -8.61,
        }
        self.assertEqual(self.client.get(url).status_code, 401)
        self.login()
        for response in (self.client.get(url), self.client.post(url, json=data), self.client.delete(f"{url}/p1")):
            self.assertEqual(response.status_code, 403)
        self.user["tipo_utilizador"] = "Administrador"
        self.mongo.listar_pois_admin.return_value = [{"id": "p1"}]
        self.assertEqual(self.client.get(url).json(), [{"id": "p1"}])
        self.assertEqual(self.client.post(url, json={**data, "longitude": 181}).status_code, 422)
        self.assertEqual(self.client.post(url, json={**data, "tipo": " "}).status_code, 422)
        self.mongo.criar_poi.return_value = None
        self.assertEqual(self.client.post(url, json=data).status_code, 404)
        self.mongo.criar_poi.return_value = {"id": "p1"}
        self.assertEqual(self.client.post(url, json=data).status_code, 201)
        self.mongo.criar_poi.assert_called_with("dest_1", "Museu", "museu", "", 41.15, -8.61)

    def test_admin_remover_poi_apaga_dados_associados(self) -> None:
        self.login()
        self.user["tipo_utilizador"] = "Administrador"
        url = "/api/admin/pois/p1"
        for result, status in [("ausente", 404), ("eliminado", 200)]:
            self.mongo.eliminar_poi.return_value = result
            self.assertEqual(self.client.delete(url).status_code, status)
        self.assertEqual(self.postgres.remover_dados_poi.call_count, 2)
        self.postgres.remover_dados_poi.assert_called_with("p1")
        self.postgres.bloquear_poi.assert_called_with("p1")

    def test_admin_remover_poi_erro_indica_estado_parcial(self) -> None:
        self.login()
        self.user["tipo_utilizador"] = "Administrador"
        self.mongo.eliminar_poi.side_effect = OperationFailure("erro de teste")
        with self.assertLogs("app.admin", level="ERROR"):
            response = self.client.delete("/api/admin/pois/p1")
        self.assertEqual(response.status_code, 503)
        self.assertIn("incompleta", response.json()["detail"])
        self.assertIn("novamente", response.json()["detail"])

    def test_capa_exige_admin_e_normaliza_imagens(self) -> None:
        url = "/api/admin/pois/p1/cover"
        self.assertEqual(self.client.put(url, content=b"").status_code, 401)
        self.login()
        self.assertEqual(self.client.put(url, content=b"").status_code, 403)
        self.user["tipo_utilizador"] = "Administrador"
        self.mongo.guardar_capa_poi.return_value = {"capa_url": "/api/pois/p1/cover?v=1"}
        for formato in ("JPEG", "PNG", "WEBP"):
            with self.subTest(formato=formato):
                ficheiro = BytesIO()
                Image.new("RGB", (1800, 900), "red").save(ficheiro, format=formato)
                response = self.client.put(url, content=ficheiro.getvalue())
                self.assertEqual(response.status_code, 200, response.text)
                args = self.mongo.guardar_capa_poi.call_args.args
                self.assertEqual((args[0], args[2]), ("p1", "image/jpeg"))
                with Image.open(BytesIO(args[1])) as capa:
                    self.assertEqual(capa.format, "JPEG")
                    self.assertEqual(capa.size, (1600, 800))
                    capa.load()
        self.mongo.guardar_capa_poi.return_value = None
        self.assertEqual(self.client.put(url, content=ficheiro.getvalue()).status_code, 404)

    def test_capa_rejeita_ficheiros_invalidos_e_respeita_limites(self) -> None:
        self.login()
        self.user["tipo_utilizador"] = "Administrador"
        url = "/api/admin/pois/p1/cover"
        for dados in (b"", b"<svg></svg>", b"not an image"):
            self.assertEqual(self.client.put(url, content=dados).status_code, 400)
        gif = BytesIO()
        Image.new("RGB", (2, 2)).save(gif, format="GIF")
        self.assertEqual(self.client.put(url, content=gif.getvalue()).status_code, 415)
        grande = BytesIO()
        Image.new("RGB", (4001, 4000)).save(grande, format="PNG")
        self.assertEqual(self.client.put(url, content=grande.getvalue()).status_code, 413)
        self.assertEqual(self.client.put(url, content=b"x" * (MAX_CAPA_BYTES + 1)).status_code, 413)
        self.mongo.guardar_capa_poi.assert_not_called()
        jpeg = BytesIO()
        Image.new("RGB", (2, 2)).save(jpeg, format="JPEG")
        self.mongo.guardar_capa_poi.return_value = {"capa_url": "/api/pois/p1/cover?v=1"}
        dados = jpeg.getvalue()
        self.assertEqual(
            self.client.put(url, content=dados + b"\0" * (MAX_CAPA_BYTES - len(dados))).status_code, 200,
        )

    def test_capa_publica_devolve_binario_sem_sessao(self) -> None:
        self.mongo.obter_capa_poi.return_value = {"dados": b"image bytes", "content_type": "image/jpeg"}
        response = self.client.get("/api/pois/p1/cover")
        self.assertEqual(response.content, b"image bytes")
        self.assertEqual(response.headers["content-type"], "image/jpeg")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.mongo.obter_capa_poi.return_value = None
        self.assertEqual(self.client.get("/api/pois/p1/cover").status_code, 404)


if __name__ == "__main__":
    unittest.main()
