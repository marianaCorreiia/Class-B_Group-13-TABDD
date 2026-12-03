import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import pois


class MongoApiTests(unittest.TestCase):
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
