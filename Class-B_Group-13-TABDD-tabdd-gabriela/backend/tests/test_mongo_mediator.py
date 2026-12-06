import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.mediators.mongo_mediator import MongoMediator


class MongoMediatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.database = MagicMock()
        self.session = self.database.client.start_session.return_value.__enter__.return_value
        self.session.with_transaction.side_effect = lambda callback, **kwargs: callback(self.session)
        self.database.pois.update_one.return_value.matched_count = 1
        self.database.destinos.update_one.return_value.matched_count = 1
        self.database.reviews.aggregate.return_value = []
        self.database.reviews.find.return_value.sort.return_value.limit.return_value = []
        self.mediator = MongoMediator(self.database)

    def test_pois_filtra_tipo_termo_e_destino(self) -> None:
        cursor = self.database.pois.find.return_value.sort.return_value
        cursor.limit.return_value = [{"_id": "poi_1", "nome": "Museu"}]

        resultado = self.mediator.obter_pois(
            destino_id="dest_porto",
            tipo="museu",
            termo="arte",
        )

        self.database.pois.find.assert_called_once_with(
            {
                "destino_id": "dest_porto",
                "tipo": "museu",
                "$or": [
                    {"nome": {"$regex": "arte", "$options": "i"}},
                    {"descricao": {"$regex": "arte", "$options": "i"}},
                    {"tipo": {"$regex": "arte", "$options": "i"}},
                ],
            }
        )
        self.assertEqual(resultado, [{"id": "poi_1", "nome": "Museu"}])

    def test_pesquisar_pois_prioriza_nome_e_nao_devolve_matches_semanticos(self) -> None:
        cursor = self.database.pois.find.return_value.sort.return_value
        cursor.limit.return_value = [{"_id": "poi_1", "nome": "Torre dos Clérigos"}]

        resultado = self.mediator.pesquisar_pois("torre")

        self.database.pois.find.assert_called_once_with(
            {"$or": [{"nome": {"$regex": "torre", "$options": "i"}}]}
        )
        self.assertEqual(resultado, [{"id": "poi_1", "nome": "Torre dos Clérigos"}])

    def test_pesquisar_pois_procura_localizacao_antes_do_tipo(self) -> None:
        nome_cursor = MagicMock()
        nome_cursor.sort.return_value.limit.return_value = []
        local_cursor = MagicMock()
        local_cursor.sort.return_value.limit.return_value = [
            {"_id": "poi_1", "nome": "Livraria Lello"}
        ]
        self.database.pois.find.side_effect = [nome_cursor, local_cursor]

        resultado = self.mediator.pesquisar_pois("porto", destino_id="dest_porto")

        self.assertEqual(
            self.database.pois.find.call_args_list,
            [
                call(
                    {
                        "destino_id": "dest_porto",
                        "$or": [{"nome": {"$regex": "porto", "$options": "i"}}],
                    }
                ),
                call(
                    {
                        "destino_id": "dest_porto",
                        "$or": [
                            {"destino_nome": {"$regex": "porto", "$options": "i"}},
                            {"morada.cidade": {"$regex": "porto", "$options": "i"}},
                        ],
                    }
                ),
            ],
        )
        self.assertEqual(resultado, [{"id": "poi_1", "nome": "Livraria Lello"}])

    def test_pesquisar_pois_recua_para_tipo_se_nome_e_local_nao_corresponderem(self) -> None:
        cursors = [MagicMock(), MagicMock(), MagicMock()]
        for cursor in cursors[:2]:
            cursor.sort.return_value.limit.return_value = []
        cursors[2].sort.return_value.limit.return_value = [
            {"_id": "poi_1", "nome": "Museu"}
        ]
        self.database.pois.find.side_effect = cursors

        resultado = self.mediator.pesquisar_pois("museu")

        self.assertEqual(self.database.pois.find.call_count, 3)
        self.assertEqual(
            self.database.pois.find.call_args_list[2].args[0],
            {"$or": [{"tipo": {"$regex": "museu", "$options": "i"}}]},
        )
        self.assertEqual(resultado, [{"id": "poi_1", "nome": "Museu"}])

    def test_pois_perto_usa_geojson_longitude_latitude(self) -> None:
        self.database.pois.find.return_value.limit.return_value = []

        self.mediator.pois_perto(41.15, -8.61, 2000, "museu")

        self.database.pois.find.assert_called_once_with(
            {
                "localizacao": {
                    "$near": {
                        "$geometry": {
                            "type": "Point",
                            "coordinates": [-8.61, 41.15],
                        },
                        "$maxDistance": 2000,
                    }
                },
                "tipo": "museu",
            }
        )

    def test_reviews_sao_ordenadas_da_mais_recente(self) -> None:
        self.database.reviews.find.return_value.sort.return_value.limit.return_value = []

        self.mediator.reviews_do_alvo("POI", "poi_1")

        self.database.reviews.find.return_value.sort.assert_called_once_with("criado_em", -1)

    def test_guardar_review_valida_alvo_e_faz_upsert(self) -> None:
        self.database.pois.find_one.return_value = {"_id": "poi_1"}
        self.database.reviews.find_one_and_update.return_value = {
            "_id": "review_1",
            "rating": 5,
        }

        resultado = self.mediator.guardar_review(
            42,
            "Ana",
            "POI",
            "poi_1",
            5,
            "Vale a visita.",
        )

        self.database.reviews.find_one_and_update.assert_called_once()
        args, kwargs = self.database.reviews.find_one_and_update.call_args
        self.assertEqual(
            args[0],
            {"utilizador_id": 42, "alvo_tipo": "POI", "alvo_id": "poi_1"},
        )
        self.assertEqual(args[1]["$set"]["rating"], 5)
        self.assertIsInstance(args[1]["$set"]["atualizado_em"], datetime)
        self.assertEqual(args[1]["$setOnInsert"]["criado_em"], args[1]["$set"]["atualizado_em"])
        self.assertTrue(kwargs["upsert"])
        self.assertIs(kwargs["session"], self.session)
        self.assertEqual(self.session.with_transaction.call_count, 1)
        transacao = self.session.with_transaction.call_args.kwargs
        self.assertEqual(transacao["read_concern"].level, "snapshot")
        self.assertEqual(transacao["write_concern"].document, {"w": "majority"})
        self.database.pois.find_one.assert_called_once_with(
            {"_id": "poi_1"}, {"_id": 1}, session=self.session,
        )
        self.database.reviews.aggregate.assert_called_once()
        self.assertIs(self.database.reviews.aggregate.call_args.kwargs["session"], self.session)
        self.assertIs(self.database.reviews.find.call_args.kwargs["session"], self.session)
        self.assertIs(self.database.pois.update_one.call_args.kwargs["session"], self.session)
        self.assertEqual(resultado, {"id": "review_1", "rating": 5})

    def test_guardar_review_nao_insere_se_alvo_nao_existir(self) -> None:
        self.database.pois.find_one.return_value = None

        resultado = self.mediator.guardar_review(42, "Ana", "POI", "poi_missing", 5, "Comentário")

        self.assertIsNone(resultado)
        self.database.reviews.find_one_and_update.assert_not_called()
        self.database.reviews.aggregate.assert_not_called()

    def test_criar_review_insere_nova_review_em_transacao(self) -> None:
        self.database.pois.find_one.return_value = {"_id": "poi_1"}
        self.database.reviews.insert_one.return_value.inserted_id = "review_1"

        resultado = self.mediator.criar_review(42, "Ana", "POI", "poi_1", 5, "Gostei")

        documento = self.database.reviews.insert_one.call_args.args[0]
        self.assertEqual(documento["comentario"], "Gostei")
        self.assertEqual(documento["utilizador_id"], 42)
        self.assertIsInstance(documento["criado_em"], datetime)
        self.assertEqual(documento["criado_em"], documento["atualizado_em"])
        self.assertIs(self.database.reviews.insert_one.call_args.kwargs["session"], self.session)
        self.assertEqual(resultado["id"], "review_1")
        self.database.reviews.find_one_and_update.assert_not_called()
        self.assertIs(self.database.pois.update_one.call_args.kwargs["session"], self.session)

    def test_criar_review_nao_insere_se_alvo_nao_existir(self) -> None:
        self.database.pois.find_one.return_value = None
        self.assertIsNone(self.mediator.criar_review(42, "Ana", "POI", "ausente", 5, "Teste"))
        self.database.reviews.insert_one.assert_not_called()

    def test_recalcular_rating_atualiza_agregado_e_subset(self) -> None:
        self.database.reviews.aggregate.return_value = [
            {"rating_medio": 4.5, "n_reviews": 2}
        ]
        self.database.reviews.find.return_value.sort.return_value.limit.return_value = [
            {"utilizador_nome": "Ana", "rating": 5}
        ]

        resultado = self.mediator.recalcular_rating("POI", "poi_1")

        self.assertEqual(
            resultado,
            {
                "rating_medio": 4.5,
                "n_reviews": 2,
                "reviews_recentes": [{"utilizador_nome": "Ana", "rating": 5}],
            },
        )
        self.database.pois.update_one.assert_called_once_with(
            {"_id": "poi_1"},
            {"$set": resultado},
            session=self.session,
        )

    def test_recalcular_rating_limpa_agregado_sem_reviews(self) -> None:
        self.database.reviews.aggregate.return_value = []
        self.database.reviews.find.return_value.sort.return_value.limit.return_value = []

        resultado = self.mediator.recalcular_rating("DESTINO", "dest_1")

        self.assertEqual(
            resultado,
            {"rating_medio": None, "n_reviews": 0, "reviews_recentes": []},
        )
        self.database.destinos.update_one.assert_called_once_with(
            {"_id": "dest_1"},
            {"$set": resultado},
            session=self.session,
        )

    def test_recalcular_rating_falha_se_alvo_nao_existir(self) -> None:
        self.database.pois.update_one.return_value.matched_count = 0

        with self.assertRaises(LookupError):
            self.mediator.recalcular_rating("POI", "poi_missing")

    def test_reviews_do_utilizador_filtra_pois_com_rating_minimo(self) -> None:
        self.database.reviews.find.return_value = [
            {"_id": "review_1", "alvo_id": "poi_1", "rating": 4}
        ]

        resultado = self.mediator.reviews_do_utilizador(42, rating_min=4)

        self.database.reviews.find.assert_called_once_with(
            {
                "utilizador_id": 42,
                "alvo_tipo": "POI",
                "rating": {"$gte": 4},
            }
        )
        self.assertEqual(
            resultado,
            [{"id": "review_1", "alvo_id": "poi_1", "rating": 4}],
        )


if __name__ == "__main__":
    unittest.main()
