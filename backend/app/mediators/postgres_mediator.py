from contextlib import contextmanager
from typing import Any, ContextManager, Iterator

from psycopg import Connection, Error
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.rows import dict_row


class EmailExistenteError(Exception):
    pass


class PreferenciaInexistenteError(Exception):
    pass


class HistoricoError(Exception):
    pass


class PostgresMediator:
    def __init__(self, connection: Connection[Any]) -> None:
        self._connection = connection

    def criar_utilizador(
        self, nome: str, email: str, password_hash: str, pais_origem: str | None,
    ) -> dict[str, Any]:
        try:
            with self._connection.transaction(), self._connection.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """
                    INSERT INTO utilizador (tipo_utilizador_id, nome, email, password_hash, pais_origem)
                    SELECT tipo_utilizador_id, %s, %s, %s, %s
                    FROM tipo_utilizador WHERE nome = 'Turista'
                    RETURNING utilizador_id, nome, email, pais_origem, criado_em
                    """,
                    (nome, email, password_hash, pais_origem),
                )
                utilizador = cursor.fetchone()
                if utilizador is None:
                    raise RuntimeError("Tipo de utilizador Turista não está configurado.")
                return utilizador
        except UniqueViolation as error:
            if error.diag.constraint_name not in ("uq_utilizador_email", "utilizador_email_key"):
                raise
            raise EmailExistenteError from error

    def obter_utilizador_por_email(self, email: str) -> dict[str, Any] | None:
        with self._connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT utilizador_id, nome, email, password_hash, pais_origem, criado_em
                   FROM utilizador WHERE email = %s""",
                (email,),
            )
            return cursor.fetchone()

    def obter_utilizador(self, utilizador_id: int) -> dict[str, Any] | None:
        with self._connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT u.utilizador_id, u.nome, u.email, u.pais_origem, u.criado_em,
                          t.nome AS tipo_utilizador
                   FROM utilizador u JOIN tipo_utilizador t USING (tipo_utilizador_id)
                   WHERE u.utilizador_id = %s""",
                (utilizador_id,),
            )
            return cursor.fetchone()

    def obter_nomes_utilizadores(self, ids: list[int]) -> dict[int, str]:
        if not ids:
            return {}
        with self._connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT utilizador_id, nome FROM utilizador WHERE utilizador_id = ANY(%s)",
                (ids,),
            )
            return {row["utilizador_id"]: row["nome"] for row in cursor.fetchall()}

    def atualizar_perfil(
        self, utilizador_id: int, nome: str, email: str, pais_origem: str | None,
    ) -> dict[str, Any] | None:
        try:
            with self._connection.transaction(), self._connection.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """UPDATE utilizador u SET nome = %s, email = %s, pais_origem = %s
                       FROM tipo_utilizador t
                       WHERE u.utilizador_id = %s AND t.tipo_utilizador_id = u.tipo_utilizador_id
                       RETURNING u.utilizador_id, u.nome, u.email, u.pais_origem, u.criado_em,
                                 t.nome AS tipo_utilizador""",
                    (nome, email, pais_origem, utilizador_id),
                )
                return cursor.fetchone()
        except UniqueViolation as error:
            if error.diag.constraint_name not in ("uq_utilizador_email", "utilizador_email_key"):
                raise
            raise EmailExistenteError from error

    @contextmanager
    def bloquear_destino(self, destino_id: str) -> Iterator[None]:
        with self._connection.transaction(), self._connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (destino_id,))
            yield

    def destino_tem_favoritos(self, destino_id: str) -> bool:
        with self._connection.cursor() as cursor:
            cursor.execute("SELECT EXISTS (SELECT 1 FROM favorito WHERE destino_id = %s)", (destino_id,))
            return cursor.fetchone()[0]

    def bloquear_poi(self, poi_id: str) -> ContextManager[None]:
        return self.bloquear_destino(poi_id)

    def remover_dados_poi(self, poi_id: str) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute("DELETE FROM favorito_poi WHERE poi_id = %s", (poi_id,))
            cursor.execute(
                "DELETE FROM historico_atividade WHERE alvo_tipo = 'POI' AND alvo_id = %s", (poi_id,),
            )

    def listar_preferencias(self) -> list[dict[str, Any]]:
        with self._connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SELECT preferencia_id, nome FROM preferencia ORDER BY nome")
            return cursor.fetchall()

    def preferencias_do_utilizador(self, utilizador_id: int) -> list[dict[str, Any]]:
        with self._connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT p.preferencia_id, p.nome, up.peso
                   FROM utilizador_preferencia up
                   JOIN preferencia p USING (preferencia_id)
                   WHERE up.utilizador_id = %s ORDER BY p.nome""",
                (utilizador_id,),
            )
            return cursor.fetchall()

    def guardar_preferencias(self, utilizador_id: int, preferencias: list[tuple[int, int]]) -> None:
        try:
            with self._connection.transaction(), self._connection.cursor() as cursor:
                cursor.execute("DELETE FROM utilizador_preferencia WHERE utilizador_id = %s", (utilizador_id,))
                cursor.executemany(
                    """INSERT INTO utilizador_preferencia (utilizador_id, preferencia_id, peso)
                       VALUES (%s, %s, %s)""",
                    [(utilizador_id, preferencia_id, peso) for preferencia_id, peso in preferencias],
                )
        except ForeignKeyViolation as error:
            if error.diag.constraint_name != "fk_up_preferencia":
                raise
            raise PreferenciaInexistenteError from error

    def listar_favoritos(self, utilizador_id: int) -> list[dict[str, Any]]:
        with self._connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT destino_id, criado_em FROM favorito
                   WHERE utilizador_id = %s ORDER BY criado_em DESC, destino_id""",
                (utilizador_id,),
            )
            return cursor.fetchall()

    def adicionar_favorito(self, utilizador_id: int, destino_id: str) -> None:
        with self._connection.transaction(), self._connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO favorito (utilizador_id, destino_id) VALUES (%s, %s)
                   ON CONFLICT DO NOTHING RETURNING destino_id""",
                (utilizador_id, destino_id),
            )
            if cursor.fetchone() is not None:
                cursor.execute(
                    """INSERT INTO historico_atividade (utilizador_id, tipo, alvo_tipo, alvo_id)
                       VALUES (%s, 'FAVORITO', 'DESTINO', %s)""",
                    (utilizador_id, destino_id),
                )

    def remover_favorito(self, utilizador_id: int, destino_id: str) -> bool:
        with self._connection.transaction(), self._connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM favorito WHERE utilizador_id = %s AND destino_id = %s",
                (utilizador_id, destino_id),
            )
            return cursor.rowcount > 0

    def listar_favoritos_poi(self, utilizador_id: int) -> list[dict[str, Any]]:
        with self._connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT poi_id, criado_em FROM favorito_poi
                   WHERE utilizador_id = %s ORDER BY criado_em DESC, poi_id""",
                (utilizador_id,),
            )
            return cursor.fetchall()

    def adicionar_favorito_poi(self, utilizador_id: int, poi_id: str) -> None:
        with self._connection.transaction(), self._connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO favorito_poi (utilizador_id, poi_id) VALUES (%s, %s)
                   ON CONFLICT DO NOTHING RETURNING poi_id""",
                (utilizador_id, poi_id),
            )
            if cursor.fetchone() is not None:
                cursor.execute(
                    """INSERT INTO historico_atividade (utilizador_id, tipo, alvo_tipo, alvo_id)
                       VALUES (%s, 'FAVORITO', 'POI', %s)""",
                    (utilizador_id, poi_id),
                )

    def remover_favorito_poi(self, utilizador_id: int, poi_id: str) -> bool:
        with self._connection.transaction(), self._connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM favorito_poi WHERE utilizador_id = %s AND poi_id = %s",
                (utilizador_id, poi_id),
            )
            return cursor.rowcount > 0

    def registar_review(self, utilizador_id: int, alvo_tipo: str, alvo_id: str) -> None:
        try:
            with self._connection.transaction(), self._connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO historico_atividade (utilizador_id, tipo, alvo_tipo, alvo_id)
                       VALUES (%s, 'REVIEW', %s, %s)""",
                    (utilizador_id, alvo_tipo, alvo_id),
                )
        except Error as error:
            raise HistoricoError from error

    def registar_pesquisa(self, utilizador_id: int, termo: str) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO historico_atividade (utilizador_id, tipo, termo_pesquisa) VALUES (%s, 'PESQUISA', %s)",
                (utilizador_id, termo),
            )

    def historico_recente(self, utilizador_id: int, limite: int) -> list[dict[str, Any]]:
        with self._connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT atividade_id, tipo, alvo_tipo, alvo_id, termo_pesquisa, criado_em
                   FROM historico_atividade WHERE utilizador_id = %s
                   ORDER BY criado_em DESC, atividade_id DESC LIMIT %s""",
                (utilizador_id, limite),
            )
            return cursor.fetchall()
