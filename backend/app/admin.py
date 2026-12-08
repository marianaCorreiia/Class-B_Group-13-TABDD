from io import BytesIO
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from PIL import Image, ImageOps, UnidentifiedImageError
from psycopg import Error as PostgresError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo.errors import DuplicateKeyError, PyMongoError
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from starlette.concurrency import run_in_threadpool

from app.dependencies import administrador_atual, get_mongo_mediator, get_postgres_mediator
from app.mediators.mongo_mediator import MongoMediator
from app.mediators.postgres_mediator import PostgresMediator
from app.semantic import get_embedder

router = APIRouter(prefix="/api/admin", dependencies=[Depends(administrador_atual)])
logger = logging.getLogger(__name__)
MAX_CAPA_BYTES = 2 * 1024 * 1024


def guardar_capa(mongo: MongoMediator, poi_id: str, dados: bytes) -> dict:
    try:
        with Image.open(BytesIO(dados)) as imagem:
            if imagem.format not in ("JPEG", "PNG", "WEBP"):
                raise HTTPException(status_code=415, detail="Usa uma imagem JPG, PNG ou WebP.")
            if imagem.width * imagem.height > 16_000_000:
                raise HTTPException(status_code=413, detail="A imagem não pode ultrapassar 16 megapíxeis.")
            imagem.load()
            capa = ImageOps.exif_transpose(imagem).convert("RGB")
            capa.thumbnail((1600, 1600))
            ficheiro = BytesIO()
            capa.save(ficheiro, format="JPEG", quality=85)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise HTTPException(status_code=400, detail="O ficheiro não é uma imagem válida.") from error
    conteudo = ficheiro.getvalue()
    if len(conteudo) > MAX_CAPA_BYTES:
        raise HTTPException(status_code=413, detail="A capa processada ultrapassa 2 MB. Escolhe uma imagem menor.")
    resultado = mongo.guardar_capa_poi(poi_id, conteudo, "image/jpeg")
    if resultado is None:
        raise HTTPException(status_code=404, detail="Lugar não encontrado.")
    return resultado


class Destino(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)

    nome: str = Field(min_length=1, max_length=100)
    pais: str = Field(min_length=1, max_length=100)
    regiao: str = Field(default="", max_length=100)
    descricao: str = Field(default="", max_length=2000)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class PontoInteresse(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)

    destino_id: str = Field(min_length=1, max_length=64)
    nome: str = Field(min_length=1, max_length=100)
    tipo: str = Field(min_length=1, max_length=50)
    descricao: str = Field(default="", max_length=2000)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class TipoPontoInteresse(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(min_length=1, max_length=50)

    @field_validator("nome")
    @classmethod
    def normalizar_nome(cls, nome: str) -> str:
        nome = nome.casefold()
        if len(nome) > 50:
            raise ValueError("O tipo não pode ultrapassar 50 caracteres.")
        return nome


@router.post("/poi-types", status_code=201)
def criar_tipo_poi(dados: TipoPontoInteresse, mongo: MongoMediator = Depends(get_mongo_mediator)) -> dict[str, str]:
    if any(tipo.casefold() == dados.nome.casefold() for tipo in mongo.listar_tipos_poi()):
        raise HTTPException(status_code=409, detail="Já existe um tipo com esse nome.")
    try:
        mongo.criar_tipo_poi(dados.nome)
    except DuplicateKeyError as error:
        raise HTTPException(status_code=409, detail="Já existe um tipo com esse nome.") from error
    return {"nome": dados.nome}


@router.get("/destinations")
def destinos(mongo: MongoMediator = Depends(get_mongo_mediator)) -> list[dict]:
    return mongo.listar_destinos_admin()


@router.post("/destinations", status_code=201)
def criar_destino(dados: Destino, mongo: MongoMediator = Depends(get_mongo_mediator)) -> dict:
    try:
        return mongo.criar_destino(
            dados.nome, dados.pais, dados.regiao, dados.descricao, dados.latitude, dados.longitude,
        )
    except DuplicateKeyError as error:
        raise HTTPException(status_code=409, detail="Já existe um destino com esse nome.") from error


@router.delete("/destinations/{destino_id}")
def eliminar_destino(
    destino_id: str,
    postgres: PostgresMediator = Depends(get_postgres_mediator),
    mongo: MongoMediator = Depends(get_mongo_mediator),
) -> dict:
    with postgres.bloquear_destino(destino_id):
        if postgres.destino_tem_favoritos(destino_id):
            raise HTTPException(status_code=409, detail="O destino tem favoritos associados e não pode ser eliminado.")
        resultado = mongo.eliminar_destino(destino_id)
    if resultado == "ausente":
        raise HTTPException(status_code=404, detail="Destino não encontrado.")
    if resultado == "dependencias":
        raise HTTPException(status_code=409, detail="O destino tem lugares ou reviews associados e não pode ser eliminado.")
    return {"detail": "Destino eliminado."}


@router.get("/pois")
def pontos_interesse(mongo: MongoMediator = Depends(get_mongo_mediator)) -> list[dict]:
    return mongo.listar_pois_admin()


@router.post("/pois", status_code=201)
def criar_ponto_interesse(
    dados: PontoInteresse, request: Request,
    mongo: MongoMediator = Depends(get_mongo_mediator),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
) -> dict:
    resultado = mongo.criar_poi(
        dados.destino_id, dados.nome, dados.tipo, dados.descricao, dados.latitude, dados.longitude,
    )
    if resultado is None:
        raise HTTPException(status_code=404, detail="Destino não encontrado.")
    qdrant = getattr(request.app.state, "qdrant", None)
    if qdrant is not None:
        from app.embeddings import hash_texto, montar_texto_poi
        try:
            with postgres.bloquear_poi(resultado["id"]):
                poi = mongo.obter_poi(resultado["id"])
                if poi is None:
                    return {**resultado, "aviso": "O lugar foi eliminado antes de ser indexado."}
                texto = montar_texto_poi(poi)
                qdrant.indexar_pois([{"poi": poi, "vetor": get_embedder().codificar_um(texto), "texto_hash": hash_texto(texto)}])
        except (PostgresError, PyMongoError, ResponseHandlingException, UnexpectedResponse, HTTPException, OSError, RuntimeError):
            logger.exception("Lugar criado, mas a indexação no Qdrant falhou.")
            return {**resultado, "aviso": "Lugar criado, mas não indexado no Qdrant. Executa a sincronização."}
    return resultado


@router.delete("/pois/{poi_id}")
def eliminar_ponto_interesse(
    poi_id: str, request: Request,
    postgres: PostgresMediator = Depends(get_postgres_mediator),
    mongo: MongoMediator = Depends(get_mongo_mediator),
) -> dict:
    try:
        with postgres.bloquear_poi(poi_id):
            postgres.remover_dados_poi(poi_id)
            resultado = mongo.eliminar_poi(poi_id)
            qdrant = getattr(request.app.state, "qdrant", None)
            if qdrant is not None:
                qdrant.remover_poi(poi_id)
    except (PostgresError, PyMongoError, ResponseHandlingException, UnexpectedResponse) as error:
        logger.exception("Falha ao eliminar o lugar %s e os seus dados associados.", poi_id)
        raise HTTPException(
            status_code=503,
            detail="A eliminação pode ter ficado incompleta. Tenta novamente para concluir a limpeza.",
        ) from error
    if resultado == "ausente":
        raise HTTPException(status_code=404, detail="Lugar não encontrado; os dados associados foram removidos.")
    return {"detail": "Lugar eliminado."}


@router.put("/pois/{poi_id}/cover")
async def carregar_capa(
    poi_id: str, request: Request, mongo: MongoMediator = Depends(get_mongo_mediator),
) -> dict:
    dados = bytearray()
    async for parte in request.stream():
        if len(dados) + len(parte) > MAX_CAPA_BYTES:
            raise HTTPException(status_code=413, detail="A imagem não pode ultrapassar 2 MB.")
        dados.extend(parte)
    return await run_in_threadpool(guardar_capa, mongo, poi_id, bytes(dados))
