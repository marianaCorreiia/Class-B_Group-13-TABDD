from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.dependencies import get_mongo_mediator, get_optional_postgres, get_postgres_mediator, get_qdrant, utilizador_atual
from app.mediators.mongo_mediator import MongoMediator
from app.mediators.postgres_mediator import PostgresMediator
from app.mediators.qdrant_mediator import QdrantMediator

router = APIRouter(prefix="/api")


@lru_cache(maxsize=1)
def get_embedder():
    from app.embeddings import Embedder
    try:
        return Embedder()
    except (OSError, RuntimeError) as error:
        raise HTTPException(status_code=503, detail="Não foi possível carregar o modelo de pesquisa semântica.") from error


def completar(resultados: list[dict], mongo: MongoMediator) -> list[dict]:
    if not resultados:
        return []
    documentos = mongo.obter_pois(ids=[r["poi_id"] for r in resultados], limite=len(resultados))
    por_id = {poi["id"]: poi for poi in documentos}
    return [{**por_id[r["poi_id"]], "score": r["score"]} for r in resultados if r["poi_id"] in por_id]


@router.get("/search")
def pesquisa(
    request: Request,
    q: str = Query(min_length=2, max_length=200),
    destino_id: str | None = Query(default=None, max_length=64),
    tipo: str | None = Query(default=None, max_length=50),
    limite: int = Query(default=20, ge=1, le=100),
    mongo: MongoMediator = Depends(get_mongo_mediator),
    qdrant: QdrantMediator = Depends(get_qdrant),
    postgres: PostgresMediator | None = Depends(get_optional_postgres),
) -> list[dict]:
    q = q.strip()
    if len(q) < 2:
        raise HTTPException(status_code=422, detail="A pesquisa deve ter pelo menos dois caracteres.")
    resultados = qdrant.pesquisar(get_embedder().codificar_um(q), destino_id, tipo, limite)
    documentos = completar(resultados, mongo)
    if postgres is not None:
        session = request.scope["session"]
        utilizador_id = session["utilizador_id"]
        if postgres.obter_utilizador(utilizador_id) is None:
            session.clear()
            raise HTTPException(status_code=401, detail="Sessão inválida.")
        postgres.registar_pesquisa(utilizador_id, q)
    return documentos


@router.get("/me/recommendations")
def recomendacoes(
    limite: int = Query(default=20, ge=1, le=100),
    utilizador: dict = Depends(utilizador_atual),
    postgres: PostgresMediator = Depends(get_postgres_mediator),
    mongo: MongoMediator = Depends(get_mongo_mediator),
    qdrant: QdrantMediator = Depends(get_qdrant),
) -> list[dict]:
    reviews = mongo.reviews_do_utilizador(utilizador["utilizador_id"], rating_min=1)
    avaliados = list({r["alvo_id"] for r in reviews})
    positivos = list({r["alvo_id"] for r in reviews if r["rating"] >= 4})
    if positivos:
        existentes = qdrant.ids_existentes(positivos)
        if set(existentes) != set(positivos):
            raise HTTPException(status_code=503, detail="Alguns lugares avaliados ainda não estão indexados no Qdrant.")
        resultados = qdrant.recomendar(existentes, limite, avaliados)
    else:
        preferencias = postgres.preferencias_do_utilizador(utilizador["utilizador_id"])
        if not preferencias:
            return []
        preferencias = sorted(preferencias, key=lambda p: p["peso"], reverse=True)[:3]
        texto = " ".join(p["nome"] for p in preferencias)
        resultados = qdrant.pesquisar(get_embedder().codificar_um(texto), limite=limite, excluir=avaliados)
    return completar(resultados, mongo)
