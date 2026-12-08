import asyncio
import os
import logging
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg import Error as PostgresError
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from starlette.middleware.sessions import SessionMiddleware

from app.dependencies import get_mongo_mediator, get_postgres_for_reviews
from app.mediators import MongoMediator
from app.mediators.postgres_mediator import PostgresMediator
from app.users import router as users_router
from app.admin import router as admin_router
from app.semantic import router as semantic_router
from app.mediators.qdrant_mediator import QdrantMediator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = PROJECT_ROOT / "frontend"
load_dotenv(PROJECT_ROOT / "mongo" / "atlas-credentials.env")
load_dotenv(PROJECT_ROOT / ".env")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI):
    uri = os.getenv("MONGODB_URI")
    application.state.mongo_client = MongoClient(uri) if uri else None
    qdrant_url = os.getenv("QDRANT_URL")
    qdrant_client = QdrantClient(
        url=qdrant_url, api_key=os.getenv("QDRANT_API_KEY") or None, timeout=10, check_compatibility=False,
    ) if qdrant_url else None
    application.state.qdrant = QdrantMediator(qdrant_client) if qdrant_client else None
    try:
        if application.state.mongo_client is not None and qdrant_client is not None:
            logger.info("A sincronizar os POIs com o Qdrant antes do arranque.")
            await asyncio.to_thread(
                subprocess.run,
                [sys.executable, str(PROJECT_ROOT / "qdrant" / "carregar_pois.py")],
                cwd=PROJECT_ROOT,
                check=True,
            )
        yield
    finally:
        client = application.state.mongo_client
        if client is not None:
            client.close()
        if qdrant_client is not None:
            qdrant_client.close()


app = FastAPI(title="Smart Tourism", lifespan=lifespan)
secret = os.getenv("SESSION_SECRET")
if secret:
    if len(secret) < 32:
        raise RuntimeError("SESSION_SECRET deve ter pelo menos 32 caracteres.")
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret,
        same_site="lax",
        https_only=os.getenv("SESSION_HTTPS_ONLY", "false").lower() == "true",
    )
app.include_router(users_router)
app.include_router(admin_router)
app.include_router(semantic_router)


@app.exception_handler(ResponseHandlingException)
@app.exception_handler(UnexpectedResponse)
async def handle_qdrant_error(request: Request, error: Exception) -> JSONResponse:
    logger.error("Erro de comunicação com o Qdrant: %s", type(error).__name__)
    return JSONResponse(status_code=503, content={"detail": "Qdrant indisponível ou coleção não criada."})


@app.exception_handler(PyMongoError)
async def handle_mongo_error(request: Request, error: PyMongoError) -> JSONResponse:
    logger.error("Erro de comunicação com o MongoDB: %s", type(error).__name__)
    return JSONResponse(
        status_code=503,
        content={"detail": "Não foi possível comunicar com o MongoDB."},
    )


@app.exception_handler(PostgresError)
async def handle_postgres_error(request: Request, error: PostgresError) -> JSONResponse:
    logger.error("Erro de comunicação com o PostgreSQL: %s", type(error).__name__)
    return JSONResponse(
        status_code=503,
        content={"detail": "Não foi possível comunicar com o PostgreSQL."},
    )


@app.get("/api/health")
def health(request: Request) -> dict[str, str]:
    client = request.app.state.mongo_client
    if client is None:
        raise HTTPException(status_code=503, detail="MONGODB_URI não está configurada.")
    client.admin.command("ping")
    return {"status": "ok"}


@app.get("/api/poi-types")
def tipos_poi(mediator: MongoMediator = Depends(get_mongo_mediator)) -> list[str]:
    return mediator.listar_tipos_poi()


@app.get("/api/destinations")
def destinations(
    mediator: MongoMediator = Depends(get_mongo_mediator),
) -> list[dict]:
    return mediator.obter_destinos()


@app.get("/api/pois/near")
def nearby_pois(
    latitude: float = Query(ge=-90, le=90),
    longitude: float = Query(ge=-180, le=180),
    raio_m: int = Query(default=2000, gt=0, le=50000),
    tipo: str | None = Query(default=None, max_length=50),
    limite: int = Query(default=50, ge=1, le=100),
    mediator: MongoMediator = Depends(get_mongo_mediator),
) -> list[dict]:
    return mediator.pois_perto(latitude, longitude, raio_m, tipo, limite)


@app.get("/api/pois")
def pois(
    destino_id: str | None = Query(default=None, max_length=64),
    tipo: str | None = Query(default=None, max_length=50),
    termo: str | None = Query(default=None, min_length=2, max_length=100),
    limite: int = Query(default=50, ge=1, le=100),
    mediator: MongoMediator = Depends(get_mongo_mediator),
) -> list[dict]:
    return mediator.obter_pois(
        destino_id=destino_id,
        tipo=tipo,
        termo=termo,
        limite=limite,
    )


@app.get("/api/pois/{poi_id}")
def poi(
    poi_id: str,
    mediator: MongoMediator = Depends(get_mongo_mediator),
) -> dict:
    resultado = mediator.obter_poi(poi_id)
    if resultado is None:
        raise HTTPException(status_code=404, detail="POI não encontrado.")
    return resultado


@app.get("/api/pois/{poi_id}/cover")
def capa_poi(poi_id: str, mediator: MongoMediator = Depends(get_mongo_mediator)) -> Response:
    capa = mediator.obter_capa_poi(poi_id)
    if capa is None:
        raise HTTPException(status_code=404, detail="Capa não encontrada.")
    return Response(
        content=bytes(capa["dados"]), media_type=capa["content_type"],
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@app.get("/api/reviews")
def reviews(
    alvo_tipo: Literal["POI", "DESTINO"],
    alvo_id: str = Query(min_length=1, max_length=64),
    limite: int = Query(default=20, ge=1, le=50),
    mediator: MongoMediator = Depends(get_mongo_mediator),
    postgres: PostgresMediator | None = Depends(get_postgres_for_reviews),
) -> list[dict]:
    resultados = mediator.reviews_do_alvo(alvo_tipo, alvo_id, limite)
    if not resultados:
        return resultados
    if postgres is None:
        logger.warning("PostgreSQL não configurado; as reviews mostram o nome guardado no MongoDB.")
        return resultados
    nomes = postgres.obter_nomes_utilizadores(list({review["utilizador_id"] for review in resultados}))
    return [
        {**review, "utilizador_nome": nomes.get(review["utilizador_id"], review.get("utilizador_nome"))}
        for review in resultados
    ]


app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
