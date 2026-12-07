import hashlib
from typing import Any

MODELO = "paraphrase-multilingual-MiniLM-L12-v2"
VERSAO_EMBEDDING = 1


def montar_texto_poi(poi: dict[str, Any]) -> str:
    categorias = " ".join(poi.get("categorias", []))
    return f'{poi["nome"]}. {poi["tipo"]}. {poi.get("destino_nome", "")}. {categorias}. {poi.get("descricao", "")}'


def hash_texto(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


class Embedder:
    def __init__(self) -> None:
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(MODELO)

    def codificar(self, textos: list[str]) -> list[list[float]]:
        return self._model.encode(textos, normalize_embeddings=True).tolist()

    def codificar_um(self, texto: str) -> list[float]:
        return self.codificar([texto])[0]
