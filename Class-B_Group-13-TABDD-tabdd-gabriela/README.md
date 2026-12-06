# Smart Tourism Platform – Esquemas e mapeamento entre bases de dados

Propostas de modelação para a Parte I do projeto (PostgreSQL, MongoDB, Qdrant). Assume-se Qdrant como base vetorial e `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensões) para os embeddings. Tudo deve ser alinhado entre os três membros do grupo.

**Estado:** a arquitetura e os fluxos seguintes são propostas, salvo indicação em contrário. Os scripts PostgreSQL da branch `analysis/mariana` foram copiados para esta branch, sem fazer merge:

| Branch | Conteúdo |
|---|---|
| `tabdd/gabriela` | PoC de leitura com MongoDB: schema e índices, seed, `MongoMediator`, API FastAPI e interface web (secção 9) |
| `analysis/mariana` | PostgreSQL em `postgresql/`: tabelas, dados iniciais, dados e testes de integridade, índices e queries (secção 2) |

O backend implementa as integrações PostgreSQL–MongoDB para favoritos e reviews, e a pesquisa textual por correspondência literal, por ordem de nome, localização e tipo. O Qdrant mantém os vetores e índices de payload para pesquisa vetorial e recomendações; as recomendações e a avaliação experimental com dados representativos continuam por fazer.

## 1. Visão geral e fronteiras

```mermaid
flowchart TB
    UI[Frontend PoC] --> API["Backend Python (FastAPI)<br/>routers por funcionalidade"]
    API --> SV["Serviços de aplicação<br/>orquestram as bases"]
    SV -. opcional .-> RD[(Redis<br/>cache)]

    subgraph MED["Camada de mediadores (persistence service-oriented)"]
        ME1[PostgresMediator]
        ME2[MongoMediator]
        ME3[QdrantMediator]
    end

    SV --> ME1
    SV --> ME2
    SV --> ME3

    ME1 --> PG[(PostgreSQL<br/>utilizadores, preferências,<br/>favoritos, histórico)]
    ME2 --> MG[(MongoDB<br/>destinos, POIs, geo, reviews)]
    ME3 --> QD[(Qdrant<br/>embeddings dos POIs)]

    PG -- "utilizador_id, destino_id, alvo_id<br/>(IDs lógicos)" --- MG
    QD -- "payload.poi_id" --> MG
    MG -- "texto para embeddings<br/>(carga inicial)" --> QD
```

| Base | Guarda | Porquê |
|---|---|---|
| PostgreSQL | Perfil, preferências, favoritos e histórico de atividade (dados relacionais e transacionais) | Integridade referencial, unicidade, transações ACID sobre os dados do utilizador |
| MongoDB | Conteúdo turístico semi-estruturado e geográfico, e as reviews | Esquema flexível por tipo de POI, índice `2dsphere`, reviews lidas por alvo sem JOINs, leitura de um agregado numa só query |
| Qdrant | Vetores dos POIs e destinos | Pesquisa por similaridade com índice HNSW persistido |

Um **POI** (*Point of Interest*) é um local concreto que um turista pode visitar (museu, praia, restaurante, miradouro). Um **destino** é uma zona geral (Porto, Algarve) que contém vários POIs.

### 1.1 Camada de mediadores (persistence service-oriented)

A aplicação não acede diretamente às bases. Segue o padrão *Persistence Service-oriented* dos slides (Lajam & Mohammed, 2022): o acesso à base fica desacoplado dos módulos da aplicação através de um **mediador**, um módulo com uma API própria que é o único com acesso e controlo sobre a respetiva base.

Escolheu-se a variante em que os mediadores são módulos da própria aplicação e expõem a API por chamadas a funções públicas (diagrama inferior do slide), e não microserviços independentes ligados por rede (diagrama superior). Numa PoC com um só backend evita latência de rede e mais serviços para gerir. Mantém a evolução em aberto: como os serviços só conhecem a interface do mediador, cada um pode passar a serviço independente sem alterar a lógica de negócio.

| Mediador | Base | Responsabilidades | Métodos de exemplo |
|---|---|---|---|
| `PostgresMediator` | PostgreSQL | SQL, transações, validação de utilizadores | `criar_utilizador`, `guardar_preferencias`, `adicionar_favorito`, `listar_favoritos`, `registar_atividade`, `historico_recente` |
| `MongoMediator` | MongoDB | Consultas e agregações, pesquisa geográfica, reviews e recálculo do rating | `obter_destino`, `obter_pois(ids)`, `pois_perto(lat, lon, raio_m, tipo)`, `guardar_review`, `reviews_do_alvo`, `reviews_do_utilizador(rating_min)`, `recalcular_rating(alvo)` |
| `QdrantMediator` | Qdrant | Coleção, filtros de payload, mapeamento `poi_id` para `uuid5` | `indexar_poi`, `pesquisar(vetor, filtros, limite)`, `recomendar(positivos, negativos, limite)` |

Regras:

- Routers e serviços não importam os drivers (`psycopg`, `pymongo`, `qdrant_client`). Só chamam métodos dos mediadores.
- Os mediadores escondem a linguagem de cada base (SQL, MQL, filtros do Qdrant) e os detalhes dos identificadores, como o `uuid5(poi_id)`.
- A lógica que cruza bases (pesquisa semântica, recomendações, escrever reviews, guardar favoritos) fica nos serviços. Cada mediador conhece uma única base.
- As referências lógicas entre bases (sem FK) são validadas pelos serviços, através dos mediadores, antes de escrever.
- O modelo de embeddings é um componente à parte, usado pelos serviços de pesquisa e pela carga. O `QdrantMediator` recebe vetores já calculados.

---

## 2. PostgreSQL (relacional)

### 2.1 Modelo ER com tipos e restrições

```mermaid
erDiagram
    TIPO_UTILIZADOR ||--o{ UTILIZADOR : classifica
    UTILIZADOR ||--o{ FAVORITO : guarda
    UTILIZADOR ||--o{ HISTORICO_ATIVIDADE : gera
    UTILIZADOR ||--o{ UTILIZADOR_PREFERENCIA : define
    PREFERENCIA ||--o{ UTILIZADOR_PREFERENCIA : "escolhida em"

    TIPO_UTILIZADOR {
        smallint tipo_utilizador_id PK "IDENTITY"
        varchar nome UK "Turista, Administrador, Gestor de conteúdos"
        text descricao
    }
    UTILIZADOR {
        int utilizador_id PK "IDENTITY"
        smallint tipo_utilizador_id FK "NOT NULL"
        varchar nome "NOT NULL"
        varchar email UK "NOT NULL"
        varchar password_hash "NOT NULL"
        char pais_origem "ISO 2 letras maiúsculas"
        timestamptz criado_em "DEFAULT now()"
    }
    PREFERENCIA {
        smallint preferencia_id PK
        varchar nome UK "NOT NULL"
    }
    UTILIZADOR_PREFERENCIA {
        int utilizador_id PK, FK "ON DELETE CASCADE"
        smallint preferencia_id PK, FK
        smallint peso "CHECK 1 a 5"
    }
    FAVORITO {
        int utilizador_id PK, FK "ON DELETE CASCADE"
        varchar destino_id PK "ID lógico no MongoDB"
        timestamptz criado_em
    }
    HISTORICO_ATIVIDADE {
        bigint atividade_id PK "IDENTITY"
        int utilizador_id FK "ON DELETE CASCADE"
        varchar tipo "CHECK VISTA, PESQUISA, FAVORITO, REVIEW"
        varchar alvo_tipo
        varchar alvo_id
        text termo_pesquisa
        timestamptz criado_em
    }
```

As reviews não estão no PostgreSQL: vivem no MongoDB (secção 3), que guarda `utilizador_id` como ID lógico. O PostgreSQL fica com os dados em que a integridade entre tabelas importa (perfil, preferências, favoritos e histórico).

### 2.2 DDL

Alinhado com `postgresql/create_tables.sql` da branch `analysis/mariana` (aqui abreviado).

```sql
CREATE TABLE tipo_utilizador (
    tipo_utilizador_id SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome               VARCHAR(50) NOT NULL UNIQUE,
    descricao          TEXT
);

CREATE TABLE utilizador (
    utilizador_id      INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo_utilizador_id SMALLINT NOT NULL REFERENCES tipo_utilizador,
    nome               VARCHAR(100) NOT NULL,
    email              VARCHAR(255) NOT NULL UNIQUE,
    password_hash      VARCHAR(255) NOT NULL,
    pais_origem        CHAR(2) CHECK (pais_origem IS NULL OR pais_origem ~ '^[A-Z]{2}$'),
    criado_em          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE preferencia (
    preferencia_id SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome           VARCHAR(50) NOT NULL UNIQUE
);

CREATE TABLE utilizador_preferencia (
    utilizador_id  INT NOT NULL REFERENCES utilizador ON DELETE CASCADE,
    preferencia_id SMALLINT NOT NULL REFERENCES preferencia,
    peso           SMALLINT NOT NULL DEFAULT 3 CHECK (peso BETWEEN 1 AND 5),
    PRIMARY KEY (utilizador_id, preferencia_id)
);

CREATE TABLE favorito (
    utilizador_id INT NOT NULL REFERENCES utilizador ON DELETE CASCADE,
    destino_id    VARCHAR(64) NOT NULL,
    criado_em     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (utilizador_id, destino_id)
);

CREATE TABLE historico_atividade (
    atividade_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    utilizador_id   INT NOT NULL REFERENCES utilizador ON DELETE CASCADE,
    tipo            VARCHAR(10) NOT NULL
                    CHECK (tipo IN ('VISTA','PESQUISA','FAVORITO','REVIEW')),
    alvo_tipo       VARCHAR(10) CHECK (alvo_tipo IN ('DESTINO','POI')),
    alvo_id         VARCHAR(64),
    termo_pesquisa  TEXT,
    criado_em       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (
        (tipo = 'PESQUISA' AND termo_pesquisa IS NOT NULL
            AND alvo_tipo IS NULL AND alvo_id IS NULL)
        OR (tipo <> 'PESQUISA' AND termo_pesquisa IS NULL
            AND alvo_tipo IS NOT NULL AND alvo_id IS NOT NULL)
    )
);
```

Os dados iniciais da branch criam os três tipos de utilizador e dez preferências (História e Património, Museus e Arte, Natureza, Gastronomia, Arquitetura, Praias e Lazer, Cultura e Entretenimento, Desporto e Atividades, Religião, Miradouros e Paisagens).

### 2.3 Decisões de modelação

- **Normalização (3NF):** `utilizador_preferencia` resolve a relação N:M entre utilizadores e preferências. Não há dependências transitivas.
- **Reviews fora do PostgreSQL:** são texto livre, lidas sempre por alvo e crescem com o uso, por isso ficam no MongoDB, junto aos destinos e POIs que descrevem (secção 3). O custo é não haver FK para `utilizador`: o serviço valida o utilizador através do `PostgresMediator` antes de escrever a review.
- **Referências lógicas** (`favorito.destino_id`, `historico_atividade.alvo_id`): não há FK real para o MongoDB. Propõe-se que o serviço valide o ID com o `MongoMediator` antes do INSERT; esta validação não impede que o destino seja removido entretanto, pelo que são necessárias regras de remoção e reconciliação.
- **Transações ACID:** valem dentro do PostgreSQL, por exemplo criar o utilizador e as suas preferências iniciais na mesma transação. Escrever uma review e registá-la no histórico envolve duas bases e deixa de ser atómico. Propõe-se guardar primeiro a review e depois o histórico, registando e repetindo falhas deste último passo. A repetição requer uma chave de idempotência para não duplicar eventos; o mecanismo ainda não está implementado.
- **Histórico:** é a tabela que mais cresce. Se for muito volumosa, avaliar particionar por data ou movê-la para o MongoDB com o *bucket pattern*.

### 2.4 Índices

```sql
-- histórico recente de um utilizador
CREATE INDEX idx_hist_user_data ON historico_atividade (utilizador_id, criado_em DESC);
-- favoritos já têm índice pela PK (utilizador_id, destino_id)
-- preferências já têm índice pela PK (utilizador_id, preferencia_id)
```

A branch `analysis/mariana` cria ainda `idx_up_preferencia` (`utilizador_preferencia(preferencia_id)`) e `idx_favorito_destino` (`favorito(destino_id)`). Nenhuma das ações da secção 10 filtra por preferência ou por destino sem o utilizador, por isso estes dois índices só compensam se existir uma query que os use (por exemplo, utilizadores com uma preferência, como em `queries.sql`). Cada índice custa espaço e abrandamento nas escritas.

### 2.5 Queries representativas

```sql
-- atividade recente
SELECT tipo, alvo_tipo, alvo_id, termo_pesquisa, criado_em
FROM historico_atividade
WHERE utilizador_id = 42
ORDER BY criado_em DESC LIMIT 50;

-- destinos favoritos (marca nos resultados de exploração)
SELECT destino_id FROM favorito WHERE utilizador_id = 42;

-- preferências do utilizador, da mais forte para a mais fraca (entrada da recomendação)
SELECT p.nome, up.peso
FROM utilizador_preferencia up JOIN preferencia p USING (preferencia_id)
WHERE up.utilizador_id = 42
ORDER BY up.peso DESC;
```

### 2.6 Cenário de índice (Parte II-B)

| Caso | Query | Esperado |
|---|---|---|
| Índice ajuda | `WHERE utilizador_id = 42 ORDER BY criado_em DESC LIMIT 50` em `historico_atividade`, antes e depois de `idx_hist_user_data` | O índice pode permitir um `Index Scan` sem ordenação adicional |
| Índice ajuda pouco | `WHERE tipo = 'VISTA'` com um índice só sobre `tipo` (criado só para a experiência), quando a maioria das linhas é `VISTA` | Baixa seletividade; o planner pode preferir `Seq Scan` |

Medir com `EXPLAIN (ANALYZE, BUFFERS)` e comparar tempo, tipo de scan e *buffers*. São hipóteses: o plano depende dos dados, das estatísticas e do custo estimado.

---

## 3. MongoDB (NoSQL)

O script [mongo/schema.js](mongo/schema.js) cria as coleções `destinos`, `pois` e `reviews`, aplica validação JSON Schema e cria os índices desta secção. Executar com `mongosh < mongo/schema.js`. Em coleções existentes, atualiza os validadores sem apagar documentos; o índice único de `destinos.nome` exige que os nomes atuais não tenham duplicados.

```mermaid
classDiagram
    class destinos {
        _id : string "dest_porto"
        nome : string
        pais : string
        regiao : string
        descricao : string
        centro : GeoJSON Point
        area : GeoJSON Polygon "opcional"
        tags : string[]
        clima : object "temp_media, chuva"
        melhor_epoca : string[]
        n_pois : int
        rating_medio : double "computed"
        n_reviews : int "computed"
        reviews_recentes : array "subset pattern: últimas 3"
        atualizado_em : date
    }
    class pois {
        _id : string "poi_node_123456"
        destino_id : string "referência"
        destino_nome : string "extended reference"
        nome : string
        tipo : string "museu, praia, restaurante"
        categorias : string[]
        localizacao : GeoJSON Point
        morada : object "rua, cp, cidade"
        descricao : string
        horario : object
        preco_nivel : int "0 a 4"
        atributos : array "attribute pattern: k, v"
        imagens : string[]
        fonte : object "nome, id_externo, licenca"
        rating_medio : double "computed"
        n_reviews : int "computed"
        reviews_recentes : array "subset pattern: últimas 3"
        atualizado_em : date
    }
    class reviews {
        _id : ObjectId
        utilizador_id : int "ID lógico no PostgreSQL"
        utilizador_nome : string "extended reference"
        alvo_tipo : string "DESTINO ou POI"
        alvo_id : string "dest_... ou poi_..."
        rating : int "1 a 5"
        comentario : string
        criado_em : date
        atualizado_em : date
    }
    destinos "1" --> "0..*" pois : destino_id
    destinos "1" --> "0..*" reviews : alvo_id se DESTINO
    pois "1" --> "0..*" reviews : alvo_id se POI
```

Exemplo de `atributos` (attribute pattern), que permite indexar um único campo para atributos variáveis:

```json
"atributos": [
  { "k": "cozinha", "v": "portuguesa" },
  { "k": "reservas", "v": true },
  { "k": "bilhete_eur", "v": 12 }
]
```

### Reviews

Uma única coleção `reviews` (polymorphic pattern) guarda as reviews de destinos e de POIs. Ficam no MongoDB, e não no PostgreSQL, porque:

- o comentário é texto livre e pode ganhar campos (idioma, fotos, data da visita) sem migrações;
- lê-se sempre por alvo (as reviews de um POI, da mais recente para a mais antiga), o que é uma query com índice e sem JOINs;
- o agregado (`rating_medio`, `n_reviews`) e as últimas reviews ficam dentro do próprio destino ou POI, para a página de detalhe precisar de uma só leitura;
- `utilizador_id` é um ID lógico para o PostgreSQL, e `utilizador_nome` é copiado (extended reference) para listar reviews sem consultar outra base. Se o utilizador mudar de nome, atualiza-se em lote, o que é raro.

Um utilizador pode criar várias reviews para o mesmo alvo. O exemplo seguinte ilustra as operações individuais; não deve ser usado para escritas concorrentes fora de uma transação.

```js
// criar uma review de um utilizador a um POI
db.reviews.insertOne({
  utilizador_id: 42, alvo_tipo: "POI", alvo_id: "poi_node_123456",
  rating: 5, comentario: "Vale a visita.", utilizador_nome: "Ana",
  criado_em: new Date(), atualizado_em: new Date()
})

// computed pattern + subset pattern: refaz o agregado do alvo a partir de reviews
const stats = db.reviews.aggregate([
  { $match: { alvo_tipo: "POI", alvo_id: "poi_node_123456" } },
  { $group: { _id: null, rating_medio: { $avg: "$rating" }, n_reviews: { $sum: 1 } } },
  { $set: { rating_medio: { $round: ["$rating_medio", 2] } } }
]).toArray()[0] ?? { rating_medio: null, n_reviews: 0 }

const recentes = db.reviews
  .find({ alvo_tipo: "POI", alvo_id: "poi_node_123456" },
        { utilizador_nome: 1, rating: 1, comentario: 1, criado_em: 1 })
  .sort({ criado_em: -1 }).limit(3).toArray()

db.pois.updateOne({ _id: "poi_node_123456" },
  { $set: { rating_medio: stats.rating_medio, n_reviews: stats.n_reviews, reviews_recentes: recentes } })
```

O `MongoMediator.criar_review` valida o alvo, insere uma review e atualiza o agregado na mesma transação MongoDB, com leitura `snapshot` e escrita `majority`. O `recalcular_rating` também usa uma transação; transações concorrentes que alterem o mesmo alvo podem ser repetidas pelo PyMongo. É necessário um replica set ou cluster com suporte a transações. Escritas diretas, incluindo o seed, não passam pelo mediador e podem deixar o agregado desatualizado; o seed deve ser usado apenas para demonstração, sem escritas concorrentes. A consistência com o PostgreSQL continua separada desta transação.

Índices:

```js
db.pois.createIndex({ localizacao: "2dsphere" })
db.pois.createIndex({ destino_id: 1, tipo: 1 })
db.pois.createIndex({ "atributos.k": 1, "atributos.v": 1 })
db.pois.createIndex({ rating_medio: -1 })
db.destinos.createIndex({ centro: "2dsphere" })
db.destinos.createIndex({ nome: 1 }, { unique: true })
// índice não único para reviews de um utilizador e alvo
db.reviews.createIndex({ utilizador_id: 1, alvo_tipo: 1, alvo_id: 1, criado_em: -1 })
// reviews de um alvo, da mais recente para a mais antiga
db.reviews.createIndex({ alvo_tipo: 1, alvo_id: 1, criado_em: -1 })
```

Queries de leitura das reviews:

```js
// reviews de um POI, mais recentes primeiro
db.reviews.find({ alvo_tipo: "POI", alvo_id: "poi_node_123456" }).sort({ criado_em: -1 }).limit(20)

// POIs que o utilizador avaliou com nota alta (entrada da recomendação)
db.reviews.find({ utilizador_id: 42, alvo_tipo: "POI", rating: { $gte: 4 } }, { alvo_id: 1 })
```

Padrões usados: polymorphic (vários tipos de POI na mesma coleção, e reviews de destinos e POIs na mesma coleção), attribute, extended reference (`destino_nome`, `utilizador_nome`), computed (`rating_medio`, `n_reviews`) e subset (`reviews_recentes`).

Cenário de índice (Parte II-B):

| Caso | Query | Esperado |
|---|---|---|
| Índice ajuda (reviews) | `find({alvo_tipo: "POI", alvo_id: "..."}).sort({criado_em: -1})` em `reviews`, antes e depois do índice composto | O índice pode reduzir documentos examinados e evitar um `SORT` em memória |
| Índice ajuda pouco | `{tipo: "restaurante"}` quando representa a maioria dos documentos, ou coleção pequena | Baixa seletividade. O planner pode preferir o scan |

Medir com `explain("executionStats")`; confirmar os planos e o número de documentos e chaves examinados. A pesquisa geográfica `$near` da PoC exige um índice geoespacial, pelo que não serve para comparar a mesma query com e sem `2dsphere`.

Para repetir a comparação sem alterar índices nem dados, com o ambiente virtual e as credenciais da secção 9:

```sh
python mongo/experiencias.py --alvo-id poi_clerigos --repeticoes 5
```

O script força um scan natural e depois o índice `idx_reviews_alvo_data` sobre a mesma query, indica os planos, documentos e chaves examinados e latências observadas pelo cliente. Faz uma leitura de aquecimento antes de cada série, mas não controla a cache; as latências incluem rede. Os hints comparam planos forçados, não a remoção física de um índice nem necessariamente a escolha do planner.

Medição de 2 de dezembro de 2026: MongoDB 8.0.39, duas reviews no total e uma para o alvo. O scan examinou dois documentos e teve `COLLSCAN` + `SORT`; o índice examinou um documento e uma chave, com `IXSCAN` e sem `SORT`. Com apenas duas reviews não é possível tirar conclusões representativas sobre desempenho; falta repetir com dados em volume e distribuição documentada.

---

## 4. Qdrant (vetorial)

### 4.1 Pipeline de ingestão

```mermaid
flowchart LR
    M[(MongoDB<br/>pois)] --> T["Montar texto<br/>nome + tipo + categorias + descrição"]
    T --> H{"texto_hash<br/>mudou?"}
    H -- sim --> E["Embedding<br/>MiniLM multilingue, 384 dim, normalizado"]
    H -- não --> S[Ignorar]
    E --> U["Upsert no Qdrant<br/>id = uuid5(poi_id)"]
    U --> Q[(Qdrant<br/>coleção pois)]
```

Propõe-se guardar `texto_hash` no payload para evitar recalcular o embedding quando o texto de entrada não mudou. O exemplo de geração abaixo é ilustrativo e ainda não implementa essa verificação nem a atualização dos restantes campos do payload.

### 4.2 Estrutura da coleção

```mermaid
classDiagram
    class pois {
        id : UUID "uuid5(NAMESPACE, poi_id)"
        vector : float[384] "Cosine, HNSW"
        poi_id : string "keyword, liga ao MongoDB"
        destino_id : string "keyword index"
        tipo : string "keyword index"
        categorias : string[] "keyword index"
        localizacao : geo "lat, lon, geo index"
        rating_medio : float "float index"
        idioma : string
        texto_hash : string "para reindexação incremental"
    }
    class destinos {
        id : UUID "uuid5(NAMESPACE, destino_id)"
        vector : float[384] "Cosine, HNSW"
        destino_id : string
        tags : string[]
    }
```

### 4.3 Criação da coleção

```python
from qdrant_client import QdrantClient, models

client = QdrantClient(url="http://localhost:6333")

client.create_collection(
    collection_name="pois",
    vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE),
    hnsw_config=models.HnswConfigDiff(m=16, ef_construct=100),
)

for campo, tipo in [
    ("destino_id", models.PayloadSchemaType.KEYWORD),
    ("tipo", models.PayloadSchemaType.KEYWORD),
    ("categorias", models.PayloadSchemaType.KEYWORD),
    ("rating_medio", models.PayloadSchemaType.FLOAT),
    ("localizacao", models.PayloadSchemaType.GEO),
]:
    client.create_payload_index("pois", field_name=campo, field_schema=tipo)
```

### 4.4 Geração e carga

```python
import uuid
from sentence_transformers import SentenceTransformer

NS = uuid.UUID("12345678-1234-5678-1234-567812345678")  # fixo no projeto
model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")

def ponto(poi):
    texto = f'{poi["nome"]}. {poi["tipo"]}. {" ".join(poi["categorias"])}. {poi["descricao"]}'
    return models.PointStruct(
        id=str(uuid.uuid5(NS, poi["_id"])),
        vector=model.encode(texto, normalize_embeddings=True).tolist(),
        payload={
            "poi_id": poi["_id"],
            "destino_id": poi["destino_id"],
            "tipo": poi["tipo"],
            "categorias": poi["categorias"],
            "localizacao": {"lat": poi["localizacao"]["coordinates"][1],
                            "lon": poi["localizacao"]["coordinates"][0]},
            "rating_medio": poi.get("rating_medio"),
        },
    )
```

### 4.5 Pesquisa semântica com filtros

```python
vetor = model.encode("praias calmas para famílias", normalize_embeddings=True).tolist()

res = client.query_points(
    collection_name="pois",
    query=vetor,
    query_filter=models.Filter(must=[
        models.FieldCondition(key="tipo", match=models.MatchValue(value="praia")),
        models.FieldCondition(
            key="localizacao",
            geo_radius=models.GeoRadius(
                center=models.GeoPoint(lat=41.15, lon=-8.61), radius=30_000)),
    ]),
    search_params=models.SearchParams(hnsw_ef=128),
    limit=20,
)
poi_ids = [p.payload["poi_id"] for p in res.points]   # depois: Mongo find $in
```

### 4.6 Recomendação

```python
res = client.query_points(
    collection_name="pois",
    query=models.RecommendQuery(recommend=models.RecommendInput(
        positive=[str(uuid.uuid5(NS, pid)) for pid in pois_gostados],
        negative=[str(uuid.uuid5(NS, pid)) for pid in pois_mal_avaliados],
    )),
    limit=20,
)
```

Confirmar a assinatura de `RecommendQuery` na versão do `qdrant-client` instalada, porque a API mudou entre versões.

### 4.7 Decisões de modelação

- **Cosine e vetores normalizados:** mede a similaridade semântica de texto.
- **Payload mínimo:** só o necessário para filtrar. O conteúdo completo vem do MongoDB, para não duplicar dados.
- **Índices de payload:** sem eles os filtros por `tipo`, `destino_id` ou geo obrigam a verificar muitos pontos.
- **O vetorial é derivado:** pode ser reconstruído a partir do MongoDB, por isso a perda de dados no Qdrant é recuperável.
- **IDs:** o Qdrant só aceita inteiros ou UUID, por isso o ponto usa `uuid5(poi_id)` e o `poi_id` original vai no payload.

### 4.8 Cenário de índice (Parte II-B)

| Caso | Experiência | Esperado |
|---|---|---|
| Índice ajuda | Pesquisa com HNSW vs pesquisa exata (`SearchParams(exact=True)`) numa coleção grande | HNSW muito mais rápido, com `recall@k` ligeiramente abaixo de 1 |
| Índice de payload ajuda | Pesquisa filtrada por `destino_id` com e sem `create_payload_index` | Com índice o filtro é eficiente. Sem ele a pesquisa filtrada degrada |
| Índice ajuda pouco | Coleção pequena, ou filtro que deixa passar quase todos os pontos | O Qdrant só constrói HNSW acima de um limiar de tamanho (`indexing_threshold`). Abaixo faz *brute force* |

Métricas: latência média e p95 em N pedidos, e `recall@10` (fração dos 10 resultados exatos que o HNSW também devolve). Variar `hnsw_ef` (por exemplo 16, 64, 128) para mostrar o compromisso velocidade versus qualidade.

---

## 5. Mapeamento entre as bases

| Conceito | PostgreSQL | MongoDB | Qdrant |
|---|---|---|---|
| Destino | `favorito.destino_id`, `historico.alvo_id` (se `DESTINO`) | `destinos._id`, `reviews.alvo_id` (se `DESTINO`) | `payload.destino_id` |
| POI | `historico.alvo_id` (se `POI`) | `pois._id`, `reviews.alvo_id` (se `POI`) | `payload.poi_id` (ponto = `uuid5(poi_id)`) |
| Utilizador | `utilizador.utilizador_id` | `reviews.utilizador_id` (ID lógico), `reviews.utilizador_nome` (cópia) | não existe (perfil calculado em runtime) |
| Review e rating | não existe | `reviews` (fonte de verdade), `rating_medio` e `n_reviews` (cópia calculada) | `payload.rating_medio` (opcional, para filtrar) |
| Localização | não existe | `localizacao` / `centro` (fonte de verdade) | `payload.localizacao` (cópia, para filtro geo) |
| Texto descritivo | não existe | `descricao` (fonte de verdade) | só o vetor derivado |
| Preferências | `utilizador_preferencia` | não existe | não existe |

Regra geral: o MongoDB é a fonte de verdade do conteúdo turístico e das reviews, o PostgreSQL do perfil e da atividade do utilizador, e o Qdrant guarda só derivados que se podem reconstruir. Em todos os casos, o acesso passa pelo mediador da respetiva base (secção 1.1).

---

## 6. Fluxos de integração

Em todos os fluxos o serviço fala com as bases através dos mediadores (secção 1.1).

**Pesquisa em linguagem natural** (Qdrant, MongoDB e PostgreSQL):

```mermaid
sequenceDiagram
    participant U as Utilizador
    participant A as Serviço de pesquisa
    participant Q as QdrantMediator<br/>(Qdrant)
    participant M as MongoMediator<br/>(MongoDB)
    participant P as PostgresMediator<br/>(PostgreSQL)
    U->>A: "praias calmas para famílias"
    A->>A: gerar embedding da query
    A->>Q: pesquisar(vetor, limite 20, filtro tipo=praia)
    Q-->>A: poi_ids + scores
    A->>M: obter_pois(poi_ids)
    M-->>A: documentos completos
    A->>P: registar_atividade (PESQUISA)
    A-->>U: resultados ordenados por score
```

**Explorar perto de mim** (só MongoDB; a marca de favorito dos destinos é feita no frontend com a lista de A8, secção 10):

```mermaid
sequenceDiagram
    participant U as Utilizador
    participant A as Router de exploração
    participant M as MongoMediator<br/>(MongoDB)
    U->>A: POIs a 2 km, tipo museu
    A->>M: pois_perto(lat, lon, 2000, museu)
    M-->>A: POIs
    A-->>U: POIs
```

**Recomendação** (as três bases):

```mermaid
sequenceDiagram
    participant A as Serviço de recomendação
    participant P as PostgresMediator<br/>(PostgreSQL)
    participant M as MongoMediator<br/>(MongoDB)
    participant Q as QdrantMediator<br/>(Qdrant)
    A->>P: preferências e favoritos do utilizador
    P-->>A: preferências, destino_ids favoritos
    A->>M: reviews_do_utilizador (nota 4 ou mais)
    M-->>A: poi_ids de interesse
    A->>Q: recomendar(positivos=poi_ids)
    Q-->>A: poi_ids semelhantes
    A->>M: obter_pois (excluir já vistos)
    M-->>A: documentos
```

A estratégia de recomendação é *content-based*: o perfil do utilizador é definido pelos POIs de que gostou (reviews com nota alta, lidas do MongoDB), e o Qdrant devolve os mais semelhantes.

**Escrever uma review** (PostgreSQL e MongoDB):

```mermaid
sequenceDiagram
    participant U as Utilizador
    participant A as Serviço de reviews
    participant P as PostgresMediator<br/>(PostgreSQL)
    participant M as MongoMediator<br/>(MongoDB)
    U->>A: nota 5 e comentário sobre poi_node_123456
    A->>P: obter utilizador (id e nome)
    P-->>A: utilizador_id, nome
    A->>M: criar_review (valida alvo, insere e recalcula em transação)
    A->>P: registar_atividade (REVIEW)
    A-->>U: review guardada
```

A ordem das escritas importa: propõe-se guardar primeiro a review (fonte de verdade) e depois o histórico. A recuperação de falhas e a repetição idempotente do registo de histórico ainda têm de ser definidas.

---

## 7. Funcionalidades por base

| Funcionalidade | PostgreSQL | MongoDB | Qdrant |
|---|---|---|---|
| Tourist Information | | X | |
| Geographic Exploration | | X | |
| User Profile | X | | |
| Reviews | histórico (registo) | X | |
| Natural Language Search | histórico | X | X |
| Recommendations | X | X (reviews e POIs) | X |

As funcionalidades com mais de uma base (requisito de integração) são: pesquisa em linguagem natural, recomendações, escrever reviews (PostgreSQL para o utilizador e o histórico, MongoDB para a review e o rating) e guardar favoritos (MongoDB valida o destino, PostgreSQL guarda o favorito).

---

## 8. Pontos a fechar com a equipa

1. Formato dos IDs: string com prefixo (`poi_...`, `dest_...`) em todas as bases.
2. O `NAMESPACE` do `uuid5` é o mesmo para toda a equipa.
3. Quem propaga o `rating_medio` para o payload do Qdrant (sugestão: job periódico no backend). No MongoDB o recálculo faz-se na própria escrita da review, pelo `MongoMediator`.
4. Onde fica o histórico de atividade: PostgreSQL ou MongoDB.
5. Embeddings só de POIs, ou também de destinos.
6. Mediadores: confirmar a variante embebida no backend (proposta) ou serviços independentes, e a estrutura de pacotes (`routers/`, `services/`, `mediators/`).
7. Reviews no MongoDB: confirmar a mudança face à versão anterior (o PostgreSQL deixou de ter a tabela `review` e a vista materializada de rating) e a ordem das escritas entre bases.

## 9. PoC PostgreSQL e MongoDB: backend e frontend

A PoC usa FastAPI, PyMongo e HTML/CSS/JavaScript. O backend lê `MONGODB_URI` de `mongo/atlas-credentials.env` (ficheiro local ignorado pelo Git) e usa `smart_tourism` por omissão. Não colocar credenciais no código nem no README.

Para iniciar em macOS:

```sh
cd tabdd/Class-B_Group-13-TABDD
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --reload
```

Abrir `http://127.0.0.1:8000`. A documentação interativa da API fica em `http://127.0.0.1:8000/docs`. A interface permite filtrar POIs, pesquisar por proximidade e consultar reviews.

Para pesquisar semanticamente por nome parcial ou categoria, o Qdrant deve estar ativo em `QDRANT_URL` (por omissão, `http://localhost:6333`) e ter a coleção indexada. Criar a coleção com `python qdrant/createCollection.py` e carregar os POIs com `python qdrant/carregar_pois.py`.

Para utilizar conta, preferências, favoritos, histórico e escrita de reviews, criar um ficheiro local `.env` na raiz do projeto (ignorado pelo Git). Não partilhar nem fazer commit deste ficheiro:

```dotenv
DATABASE_URL="host=SERVIDOR port=PORTA dbname=smart_tourism user=UTILIZADOR password=PALAVRA_PASSE"
SESSION_SECRET="SUBSTITUIR_POR_UMA_CHAVE_ALEATORIA_COM_PELO_MENOS_32_CARACTERES"
SESSION_HTTPS_ONLY=false
```

Uma chave aleatória pode ser gerada com `python -c "import secrets; print(secrets.token_urlsafe(32))"` e copiada para `SESSION_SECRET`. Reiniciar o backend após alterar o ficheiro. `SESSION_HTTPS_ONLY=false` é apenas para desenvolvimento local em HTTP; em HTTPS usar `true`. A conta da aplicação é separada da conta de acesso à base de dados.

O PostgreSQL deve conter o esquema e os dados iniciais de `postgresql/create_tables.sql` e `postgresql/insert_initial_data.sql` (incluindo o tipo `Turista`). Para guardar lugares favoritos, executar também `postgresql/create_favorito_poi.sql`: cria uma tabela separada e preserva os destinos favoritos já guardados, que não podem ser convertidos automaticamente em lugares. Os scripts de esquema e dados iniciais não são migrações idempotentes: verificar primeiro o estado da base partilhada e coordenar com a equipa antes de os executar. Não carregar `insert_test_data.sql` numa base partilhada sem acordo; inclui passwords de teste que não permitem login. O código não executa estes scripts automaticamente.

Os testes podem ser executados com `python -m unittest discover -s backend/tests -v`. Para executar também os testes de integração, configurar `TEST_DATABASE_URL` para uma base PostgreSQL **isolada de teste**. Para testar igualmente as duas bases, definir `TEST_MONGODB_URI`; os testes criam e removem apenas um schema PostgreSQL e uma base MongoDB temporários de nome aleatório. Não apontar estas variáveis para dados partilhados.

Para permitir várias reviews por utilizador num MongoDB existente, executar primeiro `mongo/migrate_reviews_multiple.js` como MongoDB Playground na ligação correta. O script substitui o índice único, sem apagar reviews. Não executar enquanto coexistirem versões antigas do backend que gravem reviews. O `mongo/schema.js` atualizado destina-se a bases novas ou já migradas.

Para carregar dados de demonstração, abrir `mongo/seed.mongodb.js` como MongoDB Playground, selecionar a connection usada para criar o schema e executar. O seed usa `updateOne` com `upsert` e apenas insere se não existir uma review correspondente.

O seed não recalcula `rating_medio`, `n_reviews` ou `reviews_recentes` nos destinos e POIs. Esses campos são atualizados quando uma review é guardada pelo mediador ou quando se chama `recalcular_rating` para o alvo.

A interface permite iniciar sessão em `/login.html` e criar conta em `/register.html`, acessíveis através de «Entrar / Registar». Depois de entrar, o perfil na página de exploração permite editar preferências, guardar favoritos, consultar atividade e criar reviews de POIs. A API também suporta reviews de destinos. O MongoDB tem de suportar transações; se o registo no histórico falhar depois de a review ser guardada, a API devolve `503` a indicar explicitamente que a review foi guardada. Não existe ainda reconciliação automática entre as bases.

## 10. Ações do cliente e requisitos do backend

Esta secção parte do que o utilizador faz na interface e deduz o que o backend tem de expor. O objetivo é a versão mais simples que cumpre o enunciado: as funcionalidades pedidas, três ou mais integrações entre bases (uma com o Qdrant) e nada além disso. Os endpoints são propostas a validar pela equipa. O estado reflete o código atual: `backend/app/main.py`, `mongo_mediator.py` e `frontend/app.js`.

### 10.1 Simplificações assumidas

| Tema | Decisão simples | Fica de fora |
|---|---|---|
| Utilizadores | Registo e login com e-mail e palavra-passe. A palavra-passe é guardada com hash (`bcrypt` ou `argon2`) em `password_hash`. A sessão é um cookie assinado (`SessionMiddleware` do Starlette) com o `utilizador_id`, sem tabela de sessões. As rotas do utilizador são `/api/me/...` e o backend lê o `utilizador_id` da sessão, nunca do pedido | Tokens JWT, refresh tokens, recuperação de palavra-passe, confirmação de e-mail, funcionalidades próprias de Administrador e Gestor de conteúdos (os tipos existem na tabela `tipo_utilizador`, mas o enunciado não os exige), limite de tentativas |
| Favoritos | A interface guarda POIs; os destinos existentes permanecem na tabela original e na API | Conversão automática de destinos em POIs |
| Embeddings | Só dos POIs (ponto 5 da secção 8). Coleção `pois` apenas | Coleção `destinos` no Qdrant |
| Histórico | Regista pesquisas, favoritos e reviews | Registo de vistas (gera muito volume) |
| Reviews | Criar várias reviews por utilizador e alvo; `PUT` anterior atualiza a mais recente | Apagar reviews e contas |
| Listas | Parâmetro `limite` | Paginação por cursor |
| Consistência | Review e agregado na mesma transação MongoDB; histórico PostgreSQL numa operação posterior. Se o histórico falhar, o erro é registado e a API indica que a review já foi guardada | Reintentos entre bases, chaves de idempotência, rotina de reconciliação |
| Marca de favorito na exploração | O frontend pede os favoritos do utilizador uma vez e marca os destinos | Cruzamento no backend |
| Cache | Sem Redis (está só como opcional no diagrama) | Cache |

Quem não tem sessão pode usar A1 a A4, A11, registo e login; o registo do histórico de pesquisas ainda não está implementado. As rotas de perfil e preferências exigem sessão e devolvem `401` sem ela, quando a sessão está configurada. O `password_hash` do DDL (secção 2.2) mantém-se como está.

### 10.2 Ações, endpoints e bases envolvidas

Legenda: **L** = leitura, **E** = escrita. Estado: Feito, Por fazer.

| # | Funcionalidade | Ação do cliente | Endpoint proposto | Bases (mediadores) | Estado |
|---|---|---|---|---|---|
| A1 | Informação turística | Listar destinos | `GET /api/destinations` | Mongo L | Feito |
| A2 | Informação turística | Listar e filtrar POIs (destino, tipo, texto) | `GET /api/pois` | Mongo L | Feito (o texto é uma pesquisa `$regex`, não semântica) |
| A3 | Informação turística | Ver o detalhe de um POI e as suas reviews | `GET /api/pois/{id}`, `GET /api/reviews` | Mongo L | Feito |
| A4 | Exploração geográfica | POIs perto de um ponto, com raio e tipo | `GET /api/pois/near` | Mongo L | Feito |
| A5 | Perfil | Registar conta (nome, e-mail, palavra-passe, país) | `POST /api/auth/register` | Postgres E | Feito |
| A6 | Perfil | Iniciar e terminar sessão | `POST /api/auth/login`, `POST /api/auth/logout` | Postgres L | Feito |
| A7 | Perfil | Ver o perfil, escolher preferências e pesos | `GET /api/me`, `GET /api/preferences`, `GET` e `PUT /api/me/preferences` | Postgres L/E (as preferências numa transação) | Feito |
| A8 | Perfil | Guardar, listar e remover lugares favoritos; manter a API de destinos | `GET /api/me/favorite-pois`, `PUT` e `DELETE /api/me/favorite-pois/{poi_id}`; destinos em `/api/me/favorites` | Mongo L (valida o alvo), Postgres L/E (favorito e histórico) | Feito; POIs requerem `create_favorito_poi.sql` |
| A9 | Perfil | Ver o histórico de atividade | `GET /api/me/activity` | Postgres L | Feito |
| A10 | Reviews | Criar reviews de um destino ou POI | `POST /api/me/reviews/{alvo_tipo}/{alvo_id}`; `PUT` atualiza a mais recente ou cria se não existir | Postgres L (utilizador), Mongo E (review e agregados), Postgres E (histórico) | Requer migração do índice existente |
| A11 | Pesquisa | Pesquisar por correspondência literal parcial (não semântica), por ordem de nome, localização e tipo | `GET /api/search?q=...` | Mongo L | Pesquisa implementada; histórico pendente |
| A12 | Recomendações | Obter recomendações personalizadas | `GET /api/me/recommendations` | Postgres L, Mongo L, Qdrant L, Mongo L (POIs) | Por fazer |

Integrações entre bases (requisito do enunciado): A8 (MongoDB e PostgreSQL) e A10 (PostgreSQL e MongoDB). A pesquisa A11 usa correspondências textuais literais nos nomes, destinos/cidades e tipos dos POIs; o Qdrant continua com vetores e índices de payload para consultas vetoriais e recomendações.

A3 devolve os campos de agregado quando estão presentes no POI. O frontend atual obtém também as reviews completas num pedido separado.

**Regras mínimas das ações mais complexas**

- **A5 (registo):** o e-mail é único (`409` se já existe). Grava o hash da palavra-passe, nunca o texto, e atribui o tipo `Turista` (`tipo_utilizador_id` é obrigatório).
- **A6 (login):** compara a palavra-passe com o hash e, se coincidir, guarda o `utilizador_id` na sessão. Erro com a mesma resposta (`401`) para e-mail desconhecido ou palavra-passe errada.
- **A8 (favorito):** confirma no MongoDB que o lugar ou destino existe (`404` se não), grava o favorito no PostgreSQL e regista a atividade `FAVORITO` apenas quando é novo. Um lugar removido do MongoDB continua removível dos favoritos.
- **A10 (review):** confirma o utilizador no PostgreSQL; o mediador MongoDB confirma o alvo e insere a review e recalcula o agregado na mesma transação (secção 3). Depois, regista a atividade `REVIEW` no PostgreSQL.
- **A11 (pesquisa):** procura correspondências literais no MongoDB por esta ordem: nome, destino/cidade e tipo. Só passa à categoria seguinte se a anterior não devolver resultados; não usa embeddings nem devolve resultados apenas semanticamente semelhantes.
- **A12 (recomendação):**
  1. Obtém do MongoDB os POIs que o utilizador avaliou com nota 4 ou mais.
  2. Se existirem, pede ao Qdrant os POIs semelhantes a esses.
  3. Se não existirem, faz uma pesquisa semântica no Qdrant com o texto das preferências de maior peso (do PostgreSQL), sem registar atividade.
  4. Exclui os POIs que o utilizador já avaliou e devolve os documentos completos do MongoDB.

### 10.3 Ecrãs

| Ecrã | Ações | O que o backend tem de fornecer |
|---|---|---|
| Entrar e registar | A5, A6 | Registo e sessão; o frontend mostra os ecrãs seguintes conforme exista sessão |
| Explorar | A1, A2, A4, A11, A8 (marcar favorito) | Listagens filtradas, POIs por localização, pesquisa textual por prioridade e, com sessão, favoritos do utilizador |
| Detalhe do POI | A3, A10 | POI com reviews e, com sessão, formulário de review |
| Perfil | A7 a A9 | Perfil, preferências, favoritos e histórico |
| Para mim | A12 | Lista de POIs recomendados |

### 10.4 O que o backend precisa

**Mediadores**

- `PostgresMediator`: `criar_utilizador`, `obter_utilizador_por_email`, `obter_utilizador`, `listar_preferencias`, `guardar_preferencias`, `adicionar_favorito`, `remover_favorito`, `listar_favoritos`, `registar_atividade`, `historico_recente`.
- `QdrantMediator`: `indexar_poi`, `pesquisar`, `recomendar`.
- `MongoMediator`: leituras, `criar_review`, `guardar_review`, `recalcular_rating` e `reviews_do_utilizador(utilizador_id, rating_min)` implementados. A10 utiliza `criar_review`.

**Serviços (só onde se cruzam bases)**

- Quatro serviços: favoritos (A8), reviews (A10), pesquisa (A11) e recomendações (A12).
- As restantes rotas chamam diretamente o mediador respetivo, sem serviço.
- O modelo de embeddings é carregado uma vez no arranque.

**Autenticação**

- `SessionMiddleware` com chave secreta em `SESSION_SECRET` (ficheiro local ignorado pelo Git, como `MONGODB_URI`), cookie `HttpOnly` e `SameSite=Lax`.
- Uma dependência FastAPI (`utilizador_atual`) devolve o `utilizador_id` da sessão ou `401`. É usada em todas as rotas `/api/me`, e de forma opcional em A11.
- Biblioteca de hash de palavras-passe em `backend/requirements.txt`.

**Validação e erros**

- Modelos Pydantic: e-mail válido, palavra-passe com tamanho mínimo, `rating` de 1 a 5, comentário com tamanho máximo, `peso` de 1 a 5 e `q` com tamanho mínimo e máximo.
- Um `alvo_id` ou `destino_id` que não existe no MongoDB devolve `404`.
- Erros previstos: `401`, `404`, `409`, `422` e `503` (hoje só se trata `PyMongoError`; o PostgreSQL e o Qdrant também têm de ser tratados).

**Dados e carga**

- Os scripts `postgresql/` foram copiados da branch `analysis/mariana`; falta confirmar o esquema existente na base partilhada antes de os executar ou alterar.
- Os dados de teste da branch não servem para a demonstração: os `password_hash` são texto de teste (`HASH_DE_TESTE_...`), por isso o login falharia, e os favoritos e o histórico usam `DESTINO_TESTE_001`, que não existe no MongoDB. A carga de demonstração tem de usar hashes reais e `destino_id` e `poi_id` do seed do MongoDB.
- Os dados de teste são poucos (três utilizadores e um utilizador com atividade); a Parte II-B precisa de histórico em volume.
- Script de carga do PostgreSQL: preferências e utilizadores de demonstração (com palavra-passe de demonstração guardada com hash), mais histórico em volume para a Parte II-B.
- Script de ingestão MongoDB para Qdrant, executado uma vez (e de novo quando os POIs mudam), com `uuid5(poi_id)` e `texto_hash` (secção 4).

**Testes**

- Serviços de reviews e de recomendação com mediadores simulados: ordem das escritas, caso sem reviews e comportamento quando o histórico falha.
- Um teste de API por ação da tabela 10.2, incluindo os erros esperados.
- Autenticação: login com palavra-passe errada, rota `/api/me` sem sessão e um utilizador sem acesso aos dados de outro.

### 10.5 Pontos a confirmar

1. Cookie de sessão assinado (proposta) ou token. O cookie é mais simples com o frontend servido pelo mesmo backend.
2. Quantas preferências entram no texto da recomendação sem reviews (proposta: as três de maior peso).

### 10.6 Ordem de implementação sugerida

1. `PostgresMediator`, registo, login e sessão (A5, A6), e perfil e preferências (A7).
2. Favoritos e histórico (A8, A9).
3. Reviews (A10).
4. Ingestão para o Qdrant e `QdrantMediator`, e pesquisa vetorial para recomendações (A12).
5. Recomendações (A12).
6. Carga de dados em volume e experiências da Parte II-B.

Com esta ordem, as integrações de PostgreSQL com MongoDB (A8 e A10) ficam completas no passo 3, e as que usam o Qdrant (A11 e A12) nos passos 4 e 5.

## 11. Aplicação dos conteúdos das aulas e avaliação pendente

| Conteúdo | Aplicação ao projeto |
|---|---|
| [T05: NoSQL e agregados](https://moodle.isep.ipp.pt/mod/resource/view.php?id=85128) | Modelar em conjunto os dados acedidos na página de detalhe; manter as reviews completas separadas e apenas um subconjunto limitado no POI ou destino, evitando arrays de crescimento ilimitado. As cópias e os valores calculados exigem atualização e reconciliação. |
| [T02/T03: otimização de queries](https://moodle.isep.ipp.pt/mod/resource/view.php?id=82184) | Filtrar por utilizador, destino ou alvo e devolver apenas os campos necessários antes de cruzar resultados. Comparar estimativas e planos com a execução real; a seletividade e a distribuição dos dados influenciam o plano escolhido. |
| [T04: índices](https://moodle.isep.ipp.pt/mod/resource/view.php?id=83532) | Escolher índices para consultas reais: por exemplo, `(utilizador_id, criado_em DESC)` para histórico recente e `(alvo_tipo, alvo_id, criado_em)` para reviews por alvo. A melhoria de leitura tem custos de espaço e de manutenção nas escritas. |
| [TP02: vistas materializadas](https://moodle.isep.ipp.pt/mod/resource/view.php?id=80468) | Resultados pré-calculados poupam leituras e agregações, mas exigem espaço e uma política de atualização. O rating no MongoDB é um valor calculado, não uma vista materializada PostgreSQL; qualquer vista relacional seria uma alternativa a avaliar, não uma funcionalidade existente. |

Para a Parte II-B do [enunciado](https://moodle.isep.ipp.pt/mod/resource/view.php?id=84518), falta executar experiências nas três bases, com queries ligadas às funcionalidades implementadas:

1. Preparar dados representativos, registar volumes, distribuição, versões e índices existentes; usar a mesma query, parâmetros e dados nas comparações.
2. No PostgreSQL e no MongoDB, comparar os planos e métricas antes e depois dos índices escolhidos; incluir também um caso de baixa seletividade ou coleção pequena. Não remover índices necessários à PoC em produção.
3. No Qdrant, comparar pesquisa exata e pesquisa aproximada com HNSW, registando configuração, latências e `recall@10`; a pesquisa exata é uma referência sem uso de HNSW na consulta, não prova de remoção física do índice. Para filtros de payload, comparar também com e sem o índice correspondente.
4. Repetir medições, indicar condições de cache e reportar resultados observados, incluindo casos em que o índice não ajuda. A secção 3 regista uma medição preliminar com uma coleção muito pequena.

O enunciado também exige declarar a utilização de ferramentas de IA no relatório final. As referências acima requerem acesso ao Moodle da disciplina.
