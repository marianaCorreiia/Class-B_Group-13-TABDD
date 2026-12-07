import os
import re
import secrets
import stat
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import urlopen

import psycopg
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure

from seed_porto import preparar_porto

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".smart-tourism-local.env"
KEYS = ("POSTGRES_PASSWORD", "MONGO_PASSWORD", "MONGO_REPLICA_KEY", "SESSION_SECRET")


def credenciais() -> dict[str, str]:
    if not CONFIG.exists():
        valores = {
            "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
            "MONGO_PASSWORD": secrets.token_urlsafe(32),
            "MONGO_REPLICA_KEY": secrets.token_hex(48),
            "SESSION_SECRET": secrets.token_urlsafe(48),
        }
        try:
            fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as error:
            raise RuntimeError("As credenciais locais foram criadas em simultâneo; tenta novamente.") from error
        with os.fdopen(fd, "w", encoding="utf-8") as ficheiro:
            for chave in KEYS:
                ficheiro.write(f"{chave}={valores[chave]}\n")
    if CONFIG.is_symlink() or not CONFIG.is_file() or stat.S_IMODE(CONFIG.stat().st_mode) & 0o077:
        raise RuntimeError("O ficheiro de credenciais locais deve ser privado (permissões 600) e não pode ser uma ligação simbólica.")
    valores = {}
    for linha in CONFIG.read_text(encoding="utf-8").splitlines():
        chave, separador, valor = linha.partition("=")
        if not separador or chave not in KEYS or chave in valores or not re.fullmatch(r"[A-Za-z0-9_-]{32,}", valor):
            raise RuntimeError("O ficheiro de credenciais locais é inválido; não foi alterado.")
        valores[chave] = valor
    if set(valores) != set(KEYS):
        raise RuntimeError("O ficheiro de credenciais locais está incompleto; não foi alterado.")
    return valores


def main() -> None:
    os.chdir(ROOT)
    projeto = os.getenv("SMART_TOURISM_PROJECT_NAME", "smart-tourism-local")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", projeto):
        raise RuntimeError("SMART_TOURISM_PROJECT_NAME deve conter apenas letras minúsculas, números, hífens ou underscores.")
    porta_http = os.getenv("SMART_TOURISM_HTTP_PORT", "8000")
    if not porta_http.isdigit() or not 1 <= int(porta_http) <= 65535:
        raise RuntimeError("SMART_TOURISM_HTTP_PORT deve ser uma porta entre 1 e 65535.")

    valores = credenciais()
    ambiente = {**os.environ, **valores}
    compose = [
        "docker", "compose", "--project-name", projeto, "--project-directory", str(ROOT),
        "--env-file", str(CONFIG), "-f", str(ROOT / "local/compose.yml"),
    ]

    def executar(*args: str, capture: bool = False) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*compose, *args], env=ambiente, check=True, text=True,
            capture_output=capture,
        )

    def porta(servico: str, interna: int) -> int:
        resultado = executar("port", servico, str(interna), capture=True).stdout.strip()
        match = re.fullmatch(r"127\.0\.0\.1:(\d+)", resultado)
        if not match:
            raise RuntimeError(f"A porta de {servico} não está ligada apenas ao localhost: {resultado}")
        return int(match.group(1))

    print("A iniciar as bases locais isoladas...", flush=True)
    executar("up", "-d", "--wait", "--wait-timeout", "180")
    mongo_port, postgres_port, qdrant_port = porta("mongo", 27017), porta("postgres", 5432), porta("qdrant", 6333)
    mongo_uri = (
        f"mongodb://tourism:{quote(valores['MONGO_PASSWORD'], safe='')}@127.0.0.1:{mongo_port}/"
        "?authSource=admin&directConnection=true"
    )
    postgres_uri = f"postgresql://tourism:{quote(valores['POSTGRES_PASSWORD'], safe='')}@127.0.0.1:{postgres_port}/smart_tourism"
    qdrant_url = f"http://127.0.0.1:{qdrant_port}"

    script = (
        'try { rs.status(); } catch (e) { if (e.code !== 94) throw e; '
        'rs.initiate({_id:"rs0",members:[{_id:0,host:"127.0.0.1:27017"}]}); } void 0;'
    )
    mongo_shell = (
        'exec mongosh --quiet --host 127.0.0.1 --username tourism '
        '--password "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin'
    )
    executar("exec", "-T", "mongo", "sh", "-c", f'{mongo_shell} --eval "$1"', "sh", script)

    # A ligação direta é necessária porque o endereço do replica set é interno ao container.
    # O prazo curto permite repetir a seleção enquanto o nó local termina a eleição.
    with MongoClient(mongo_uri, serverSelectionTimeoutMS=2000) as mongo:
        prazo = time.monotonic() + 90
        while True:
            try:
                if mongo.admin.command("hello").get("isWritablePrimary"):
                    break
            except ConnectionFailure:
                pass
            if time.monotonic() >= prazo:
                raise TimeoutError("O MongoDB local não ficou pronto como primário.")
            time.sleep(1)
        executar("exec", "-T", "mongo", "sh", "-c", f"{mongo_shell} /opt/tourism/schema.js")
        if preparar_porto(mongo.smart_tourism):
            print("Dados de demonstração do Porto criados.", flush=True)
        else:
            print("Dados existentes preservados.", flush=True)

    with psycopg.connect(postgres_uri) as postgres:
        if not postgres.execute("SELECT to_regclass('public.favorito_poi')").fetchone()[0]:
            raise RuntimeError("O esquema PostgreSQL local não foi inicializado.")

    prazo = time.monotonic() + 90
    while True:
        try:
            with urlopen(f"{qdrant_url}/readyz", timeout=2) as resposta:
                if resposta.status == 200:
                    break
        except URLError:
            pass
        if time.monotonic() >= prazo:
            raise TimeoutError("O Qdrant local não ficou disponível.")
        time.sleep(1)

    ambiente.update({
        "MONGODB_URI": mongo_uri, "MONGODB_DATABASE": "smart_tourism",
        "DATABASE_URL": postgres_uri, "QDRANT_URL": qdrant_url, "QDRANT_API_KEY": "",
        "SESSION_SECRET": valores["SESSION_SECRET"], "SESSION_HTTPS_ONLY": "false",
    })
    print("A sincronizar os POIs com o Qdrant...", flush=True)
    subprocess.run([sys.executable, "qdrant/carregar_pois.py"], env=ambiente, check=True)
    print(f"Aplicação disponível em http://127.0.0.1:{porta_http}", flush=True)
    os.execvpe(sys.executable, [
        sys.executable, "-m", "uvicorn", "app.main:app", "--app-dir", "backend",
        "--host", "127.0.0.1", "--port", porta_http,
    ], ambiente)


if __name__ == "__main__":
    main()
