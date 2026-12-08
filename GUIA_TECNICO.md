# Guia técnico — Smart Tourism

Este guia explica como executar a aplicação e onde encontrar os seus componentes. Para as decisões de modelação e os resultados das experiências, consultar o [relatório](RELATORIO.md) e o [README](README.md).

## 1. Executar no computador

### Requisitos

- Python 3.10 ou superior, com suporte para ambientes virtuais.
- Docker Desktop iniciado e Docker Compose.
- Acesso à Internet na primeira execução, para obter as imagens, dependências e o modelo de embeddings.
- macOS ou Linux; no Windows, usar um ambiente Linux/WSL com Docker configurado.

Na raiz do projeto:

```sh
bash iniciar-local.sh
```

O primeiro arranque pode demorar. Quando terminar, abrir:

- Aplicação: <http://127.0.0.1:8000>
- Documentação interativa da API: <http://127.0.0.1:8000/docs>
- Verificação do MongoDB: <http://127.0.0.1:8000/api/health>

O endpoint de saúde verifica o MongoDB; não garante, por si só, a disponibilidade do PostgreSQL ou do Qdrant. Criar uma conta na interface para utilizar favoritos e reviews, ou a API de recomendações. A conta da aplicação é diferente das credenciais das bases.

Se a porta 8000 estiver ocupada:

```sh
SMART_TOURISM_HTTP_PORT=8001 bash iniciar-local.sh
```

Nesse caso, usar `http://127.0.0.1:8001`. A porta HTTP é fixa durante a execução, mas as portas das três bases são atribuídas pelo Docker e descobertas automaticamente.

### O que acontece no arranque

1. `iniciar-local.sh` cria `.venv` se não existir, verifica as dependências e executa `local/iniciar.py`.
2. O lançador gera credenciais locais na primeira execução e reutiliza-as nos arranques seguintes. Não partilhar nem adicionar o ficheiro gerado ao Git.
3. O Docker Compose inicia PostgreSQL 16, MongoDB 7 e Qdrant 1.14.1 em containers separados, com volumes persistentes e portas ligadas a `127.0.0.1`.
4. Num volume PostgreSQL novo, a imagem executa os scripts SQL montados. O MongoDB é preparado como replica set de um nó, necessário para as transações; o cliente usa uma ligação direta à porta publicada.
5. O esquema MongoDB é aplicado e `local/seed_porto.py` prepara o destino Porto e 17 POIs na primeira inicialização. O marcador de conclusão evita repor locais apagados ou substituir edições em arranques posteriores.
6. O lançador inicia o backend com Uvicorn. Antes de aceitar pedidos, o backend executa `qdrant/carregar_pois.py` para sincronizar os POIs. Se a sincronização falhar, o arranque é interrompido e o erro aparece no terminal.

O modo local cria as suas próprias bases: **não copia automaticamente os dados já existentes noutra instalação**. O Qdrant local não tem autenticação e está limitado ao próprio computador; não usar esta configuração como instalação de produção.

### Parar e retomar

`Ctrl+C` termina o backend, mas os containers continuam ligados. Para os parar sem apagar os dados, consultar o comando de paragem na [secção de arranque local do README](README.md#arranque-local-para-os-colegas). Repetir `bash iniciar-local.sh` para retomar.

Não apagar os volumes nem o ficheiro de credenciais se os dados forem necessários. A perda das credenciais impede a ligação automática aos volumes existentes: restaurar o ficheiro original ou recuperar as credenciais das bases antes de voltar a arrancar.

O arranque completo foi exercitado com credenciais temporárias e um caminho alternativo numa cópia isolada. A execução normal deve ainda ser confirmada no computador de outro elemento do grupo.

### Bases já existentes

`bash iniciar.sh` é o modo anterior: requer `.venv`, MongoDB e PostgreSQL já configurados; cria ou reutiliza o container Qdrant na porta 6333 e inicia o backend. A sincronização ocorre durante o arranque do backend, mesmo quando este é iniciado diretamente com Uvicorn. É um modo diferente do arranque local isolado. Consultar a [configuração manual](README.md#ligação-manual-ou-a-bases-existentes) antes de o usar.

## 2. Organização do projeto

| Pasta ou ficheiro | Responsabilidade |
|---|---|
| `backend/app/` | API FastAPI, regras de utilização e integração das bases. |
| `backend/app/mediators/` | Mediadores que encapsulam operações de PostgreSQL, MongoDB e Qdrant. |
| `backend/tests/` | Testes unitários e de integração do backend e dos scripts de arranque. |
| `frontend/` | HTML, CSS e JavaScript da interface, sem compilação separada. |
| `local/` | Docker Compose, preparação do MongoDB, seed e lançador do ambiente local. |
| `mongo/` | Validadores, índices, seed antigo, migração de reviews e experiências MongoDB. |
| `postgresql/` | Esquemas, índices, dados iniciais, queries e testes SQL. |
| `qdrant/` | Sincronização dos vetores e experiência com os POIs reais. |
| `experiencias_indices.py` | Benchmark com dados sintéticos e bases dedicadas. |
| `resultados_indices.json` | Resultados e planos das experiências de índices. |
| `RELATORIO.md` | Modelação, justificação técnica, resultados e limitações do projeto. |

### Backend

- `main.py` cria a aplicação FastAPI, regista rotas e serve os ficheiros do frontend. O cliente MongoDB e o cliente Qdrant são criados durante o ciclo de vida da aplicação; quando ambos estão configurados, a sincronização incremental corre antes de aceitar pedidos.
- `dependencies.py` disponibiliza mediadores, sessão e validações de utilizador/administrador. A ligação PostgreSQL é criada para a dependência que dela precisa.
- `users.py` contém autenticação, perfil, preferências, favoritos, histórico e reviews.
- `admin.py` contém as operações de administração de destinos, tipos de POI, POIs e capas; requer uma conta com tipo Administrador. Os tipos novos ficam em `tipos_poi` e a listagem pública também inclui os tipos iniciais e os usados pelos POIs existentes.
- `semantic.py` implementa pesquisa semântica e recomendações; `embeddings.py` constrói o texto e gera vetores normalizados.
- `services.py` coordena operações que usam mais de uma base, incluindo favoritos e reviews. Não existe uma transação distribuída entre bases.
- `mediators/postgres_mediator.py`, `mongo_mediator.py` e `qdrant_mediator.py` concentram os acessos específicos a cada sistema.

### Frontend

`index.html` e `app.js` apresentam a exploração dos POIs, mapa, pesquisa e reviews. `profile.html`/`profile.js` tratam do perfil, favoritos, reviews e atividade; `admin.html`/`admin.js` suportam a administração. `login.html` e `register.html` têm os respetivos scripts; `api.js` reúne chamadas HTTP e `styles.css` define a apresentação.

### Bases e scripts

- `postgresql/create_tables.sql` define as tabelas principais; `create_favorito_poi.sql` acrescenta favoritos de POIs e `create_indexes.sql` cria índices adicionais. Os restantes scripts incluem dados iniciais, dados de teste e verificações. Não carregar dados de teste numa base partilhada sem acordo.
- `mongo/schema.js` cria validadores e índices; `seed.mongodb.js` é o seed manual antigo, diferente do seed local de 17 POIs. `migrate_reviews_multiple.js` é uma migração para uma base existente; consultar o README antes de a executar.
- `local/compose.yml` define os containers e volumes; `mongo-entrypoint.sh` prepara a autenticação do replica set; `seed_porto.py` prepara os dados de demonstração.
- `qdrant/carregar_pois.py` cria ou configura a coleção `pois` e sincroniza vetores. Compara o hash do texto, o modelo e a versão; um payload alterado pode ser atualizado sem recalcular o embedding. A remoção de pontos obsoletos é opcional e deve ser usada apenas na coleção correta.
- `qdrant/experiencia_pois_reais.py` e `experiencias_indices.py` criam recursos de teste. Usar apenas as bases dedicadas indicadas nas instruções do [relatório](RELATORIO.md#44-reprodução-e-limitações), nunca bases partilhadas.

## 3. Percurso de uma pesquisa

1. Em `frontend/app.js`, uma pesquisa com texto chama `GET /api/search`; os filtros escolhidos de destino e tipo seguem como parâmetros.
2. `semantic.py` usa `embeddings.py` para converter a frase num vetor e pede ao mediador Qdrant os pontos mais semelhantes.
3. O mediador aplica os filtros selecionados e devolve IDs e scores. O MongoDB fornece os documentos atuais correspondentes; se houver sessão, o PostgreSQL regista a pesquisa.
4. A interface apresenta os locais. O fundo verde identifica o local selecionado, não a relevância. Uma palavra como «monumentos» na frase não aplica automaticamente o filtro de tipo.

Com a barra vazia, a interface usa `GET /api/pois` para listar e filtrar documentos MongoDB, sem pesquisa vetorial. As recomendações usam reviews positivas e o Qdrant; na ausência de reviews positivas, usam até três preferências de maior peso.

## 4. Testes e resolução de problemas

Com as dependências instaladas:

```sh
.venv/bin/python -m unittest discover -s backend/tests -v
```

Os testes que necessitam de bases são ignorados se as respetivas variáveis `TEST_DATABASE_URL`, `TEST_MONGODB_URI` ou `TEST_QDRANT_URL` não estiverem configuradas. Para os executar, usar **apenas bases isoladas de teste**: alguns testes criam e removem recursos temporários. O relatório descreve os testes e as limitações da validação efetuada.

- **Docker indisponível:** confirmar que o Docker Desktop está iniciado e que o comando `docker compose version` funciona.
- **Porta HTTP ocupada:** usar `SMART_TOURISM_HTTP_PORT` como indicado acima.
- **Pesquisa semântica indisponível:** verificar a mensagem do lançador e o estado do Qdrant; após alterações diretas ao MongoDB, reiniciar o modo local para sincronizar os vetores.
- **Primeiro arranque lento:** a instalação de dependências e a obtenção do modelo podem demorar; uma falha de ligação à Internet deve ser resolvida antes de repetir.
- **Credenciais locais perdidas:** não criar novas credenciais na expectativa de que desbloqueiem os volumes antigos. Restaurar o ficheiro original ou recuperar o acesso às bases.
