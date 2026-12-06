import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import search_pois


class SearchApiTests(unittest.TestCase):
    def test_search_uses_literal_ordered_search_in_mongo(self) -> None:
        mongo = MagicMock()
        mongo.pesquisar_pois.return_value = [{"id": "poi_2", "nome": "Torre dos Clérigos"}]

        resultado = search_pois(
            q="torre",
            destino_id="dest_porto",
            tipo="livraria",
            categoria="cultura",
            limite=10,
            mongo=mongo,
        )

        mongo.pesquisar_pois.assert_called_once_with(
            termo="torre",
            destino_id="dest_porto",
            tipo="livraria",
            categoria="cultura",
            limite=10,
        )
        self.assertEqual(resultado, [{"id": "poi_2", "nome": "Torre dos Clérigos"}])


if __name__ == "__main__":
    unittest.main()
