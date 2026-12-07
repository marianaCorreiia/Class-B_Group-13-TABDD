#!/bin/sh
set -eu

cd "$(dirname "$0")"

python=".venv/bin/python"
if [ ! -x "$python" ]; then
    echo "Ambiente virtual não encontrado. Cria .venv e instala as dependências indicadas no README." >&2
    exit 1
fi

if ! command -v docker >/dev/null 2>&1 || ! command -v curl >/dev/null 2>&1; then
    echo "São necessários Docker e curl para iniciar o Qdrant." >&2
    exit 1
fi
if ! docker info >/dev/null; then
    echo "Não foi possível contactar o Docker. Inicia o Docker Desktop e tenta novamente." >&2
    exit 1
fi

nome="smart-tourism-qdrant"
imagem="qdrant/qdrant:v1.14.1"
existente=$(docker ps -a --filter "name=^/$nome$" --format '{{.Names}}')
if [ "$existente" = "$nome" ]; then
    imagem_atual=$(docker inspect --format '{{.Config.Image}}' "$nome")
    if [ "$imagem_atual" != "$imagem" ]; then
        echo "O container $nome usa outra imagem; verifica-o antes de continuar." >&2
        exit 1
    fi
    estado=$(docker inspect --format '{{.State.Status}}' "$nome")
    case "$estado" in
        running) ;;
        created|exited) docker start "$nome" >/dev/null ;;
        *) echo "O container $nome está no estado $estado. Verifica-o antes de continuar." >&2; exit 1 ;;
    esac
else
    docker run -d --name "$nome" -p 127.0.0.1:6333:6333 \
        -v smart-tourism-qdrant:/qdrant/storage "$imagem" >/dev/null
fi

porta=$(docker port "$nome" 6333/tcp)
if [ "$porta" != "127.0.0.1:6333" ]; then
    echo "O container $nome não está ligado a 127.0.0.1:6333. Verifica a configuração." >&2
    exit 1
fi

export QDRANT_URL="http://127.0.0.1:6333"
export QDRANT_API_KEY=""
tentativas=0
until curl --fail --silent --max-time 2 "$QDRANT_URL/readyz" >/dev/null; do
    tentativas=$((tentativas + 1))
    if [ "$tentativas" -ge 30 ]; then
        echo "O Qdrant não ficou disponível em $QDRANT_URL." >&2
        exit 1
    fi
    sleep 1
done

echo "A sincronizar os lugares com o Qdrant..."
"$python" qdrant/carregar_pois.py
echo "A iniciar a aplicação em http://127.0.0.1:8000"
exec "$python" -m uvicorn app.main:app --app-dir backend --reload
