import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from psycopg import OperationalError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.dependencies import get_mongo_mediator
from app.main import app, pois


class MongoApiTests(unittest.TestCase):
    def test_reviews_mostram_nome_atual_sem_alterar_copia_mongo(self) -> None:
        mongo = MagicMock()
        armazenadas = [
            {"id": "r1", "utilizador_id": 1, "utilizador_nome": "Nome anterior"},
            {"id": "r2", "utilizador_id": 1, "utilizador_nome": "Nome anterior"},
            {"id": "r3", "utilizador_id": 99, "utilizador_nome": "Autor histórico"},
        ]
        mongo.reviews_do_alvo.return_value = armazenadas
        app.dependency_overrides[get_mongo_mediator] = lambda: mongo
        self.addCleanup(app.dependency_overrides.clear)
        with (
            patch.dict("os.environ", {"DATABASE_URL": "postgresql://teste", "MONGODB_URI": "", "QDRANT_URL": ""}),
            patch("app.dependencies.psycopg.connect") as connect,
            TestClient(app) as client,
        ):
            cursor = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value = [{"utilizador_id": 1, "nome": "Nome atual"}]
            response = client.get("/api/reviews", params={"alvo_tipo": "POI", "alvo_id": "p1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([r["utilizador_nome"] for r in response.json()], [
            "Nome atual", "Nome atual", "Autor histórico",
        ])
        self.assertEqual(armazenadas[0]["utilizador_nome"], "Nome anterior")
        cursor.execute.assert_called_once()

    def test_reviews_sem_postgres_usam_copia_e_registam_aviso(self) -> None:
        mongo = MagicMock()
        mongo.reviews_do_alvo.return_value = [{"utilizador_id": 1, "utilizador_nome": "Nome anterior"}]
        app.dependency_overrides[get_mongo_mediator] = lambda: mongo
        self.addCleanup(app.dependency_overrides.clear)
        with (
            patch.dict("os.environ", {"DATABASE_URL": "", "MONGODB_URI": "", "QDRANT_URL": ""}),
            TestClient(app) as client,
            self.assertLogs("app.main", level="WARNING"),
        ):
            response = client.get("/api/reviews", params={"alvo_tipo": "POI", "alvo_id": "p1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["utilizador_nome"], "Nome anterior")

    def test_reviews_com_postgres_indisponivel_indicam_erro(self) -> None:
        app.dependency_overrides[get_mongo_mediator] = lambda: MagicMock()
        self.addCleanup(app.dependency_overrides.clear)
        with (
            patch.dict("os.environ", {"DATABASE_URL": "postgresql://teste", "MONGODB_URI": "", "QDRANT_URL": ""}),
            patch("app.dependencies.psycopg.connect", side_effect=OperationalError("indisponível")),
            TestClient(app) as client,
            self.assertLogs("app.main", level="ERROR"),
        ):
            response = client.get("/api/reviews", params={"alvo_tipo": "POI", "alvo_id": "p1"})
        self.assertEqual(response.status_code, 503)

    def test_pois_encaminha_filtros_por_nome(self) -> None:
        mediator = MagicMock()
        mediator.obter_pois.return_value = [{"id": "poi_1"}]

        resultado = pois(
            destino_id="dest_porto",
            tipo="museu",
            termo="arte",
            limite=10,
            mediator=mediator,
        )

        mediator.obter_pois.assert_called_once_with(
            destino_id="dest_porto",
            tipo="museu",
            termo="arte",
            limite=10,
        )
        self.assertEqual(resultado, [{"id": "poi_1"}])
