import os
import stat
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "local"))
from seed_porto import POIS, preparar_porto
import iniciar


class LocalCredentialsTests(unittest.TestCase):
    def test_cria_credenciais_privadas_e_reutiliza(self):
        with tempfile.TemporaryDirectory() as diretorio:
            caminho = Path(diretorio) / "test-credentials"
            with patch.object(iniciar, "CONFIG", caminho):
                primeira = iniciar.credenciais()
                segunda = iniciar.credenciais()
            self.assertEqual(primeira, segunda)
            self.assertEqual(set(primeira), set(iniciar.KEYS))
            self.assertEqual(stat.S_IMODE(caminho.stat().st_mode), 0o600)

    def test_recusa_ficheiro_incompleto_sem_o_alterar(self):
        with tempfile.TemporaryDirectory() as diretorio:
            caminho = Path(diretorio) / "test-credentials"
            caminho.write_text("INVALIDO=valor\n", encoding="utf-8")
            caminho.chmod(0o600)
            with patch.object(iniciar, "CONFIG", caminho):
                with self.assertRaises(RuntimeError):
                    iniciar.credenciais()
            self.assertEqual(caminho.read_text(encoding="utf-8"), "INVALIDO=valor\n")


@unittest.skipUnless(os.getenv("TEST_MONGODB_URI"), "TEST_MONGODB_URI não configurada")
class LocalSeedTests(unittest.TestCase):
    def test_seed_e_arranques_posteriores_preservam_alteracoes(self):
        client = MongoClient(os.environ["TEST_MONGODB_URI"])
        nome = "tabdd_seed_test_" + uuid.uuid4().hex
        self.addCleanup(client.close)
        self.addCleanup(client.drop_database, nome)
        db = client[nome]

        self.assertTrue(preparar_porto(db))
        self.assertEqual(db.pois.count_documents({}), 17)
        self.assertEqual(db.destinos.find_one({"_id": "dest_porto"})["n_pois"], 17)

        db.pois.update_one({"_id": POIS[0][0]}, {"$set": {"nome": "Alterado"}})
        db.pois.delete_one({"_id": POIS[1][0]})
        self.assertFalse(preparar_porto(db))
        self.assertEqual(db.pois.find_one({"_id": POIS[0][0]})["nome"], "Alterado")
        self.assertEqual(db.pois.count_documents({}), 16)

    def test_seed_nao_substitui_poi_existente(self):
        client = MongoClient(os.environ["TEST_MONGODB_URI"])
        nome = "tabdd_seed_test_" + uuid.uuid4().hex
        self.addCleanup(client.close)
        self.addCleanup(client.drop_database, nome)
        db = client[nome]
        db.pois.insert_one({"_id": POIS[0][0], "nome": "Existente", "destino_id": "dest_porto"})
        self.assertTrue(preparar_porto(db))
        self.assertEqual(db.pois.find_one({"_id": POIS[0][0]})["nome"], "Existente")
        self.assertEqual(db.pois.count_documents({}), 17)
