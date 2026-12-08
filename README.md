# Smart Tourism Platform – Esquemas e mapeamento entre bases de dados

Propostas de modelação para a Parte I do projeto (PostgreSQL, MongoDB, Qdrant). Assume-se Qdrant como base vetorial e `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensões) para os embeddings. Tudo deve ser alinhado entre os três membros do grupo.

**Estado:** a arquitetura e os fluxos seguintes são propostas, salvo indicação em contrário. Os scripts PostgreSQL da branch `analysis/mariana` foram copiados para esta branch, sem fazer merge:

| Branch | Conteúdo |
|---|---|
| `tabdd/gabriela` | PoC de leitura com MongoDB: schema e índices, seed, `MongoMediator`, API FastAPI e interface web (secção 9) |
| `analysis/mariana` | PostgreSQL em `postgresql/`: tabelas, dados iniciais, dados e testes de integridade, índices e queries (secção 2) |

O backend integra PostgreSQL, MongoDB e Qdrant para favoritos, reviews, pesquisa semântica e recomendações. Uma primeira avaliação experimental com dados sintéticos e bases isoladas está no [relatório](RELATORIO.md).

Para uma explicação técnica do arranque, das pastas e do percurso do código, consultar o [guia técnico](GUIA_TECNICO.md).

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
| Qdrant | Vetores dos POIs | Pesquisa por similaridade persistida; HNSW é construído quando as condições de indexação são atingidas |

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

O script [mongo/schema.js](mongo/schema.js) cria as coleções `destinos`, `pois`, `poi_capas` e `reviews`, aplica validação JSON Schema e cria os índices desta secção. Executar com `mongosh < mongo/schema.js`. Em coleções existentes, atualiza os validadores sem apagar documentos; o índice único de `destinos.nome` exige que os nomes atuais não tenham duplicados.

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
- `utilizador_id` é um ID lógico para o PostgreSQL, e `utilizador_nome` é uma cópia (extended reference). Na listagem de reviews, a API consulta os nomes atuais no PostgreSQL numa única operação; a cópia guardada não é alterada ao editar o perfil.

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
    M[(MongoDB<br/>pois)] --> T["Montar texto<br/>nome + tipo + destino + categorias + descrição"]
    T --> H{"Ponto, texto ou modelo alterado?"}
    H -- sim --> E["Embedding<br/>MiniLM multilingue, 384 dim, normalizado"]
    H -- não --> P["Atualizar payload se necessário"]
    E --> U["Upsert no Qdrant<br/>id = uuid5(poi_id)"]
    U --> Q[(Qdrant<br/>coleção pois)]
    P --> Q
```

O script compara o hash do texto, o modelo e a versão do processo de embedding com o payload no Qdrant. Recalcula o vetor quando falta ou quando estes dados mudam; se apenas os dados de filtragem mudarem, atualiza o payload sem recalcular. Pontos antigos sem metadados são recalculados na primeira sincronização.

### 4.2 Estrutura da coleção

```mermaid
classDiagram
    class pois {
        id : UUID "uuid5(NAMESPACE, poi_id)"
        vector : float[384] "Cosine, HNSW"
        poi_id : string "keyword, liga ao MongoDB"
        destino_id : string "keyword index"
        tipo : string "keyword index"
        categorias : string[]
        localizacao : geo "lat, lon"
        texto_hash : string
        modelo_embedding : string
        versao_embedding : int
    }
```

### 4.3 Criação da coleção

```python
from qdrant_client import QdrantClient, models

client = QdrantClient(url="http://localhost:6333")

client.create_collection(
    collection_name="pois",
    vectors_config=models.VectorParams(size=384, distance=models.Distance.COSINE),
    hnsw_config=models.HnswConfigDiff(m=16, ef_construct=100, full_scan_threshold=10),
    optimizers_config=models.OptimizersConfigDiff(indexing_threshold=10, default_segment_number=1),
)

for campo, tipo in [
    ("destino_id", models.PayloadSchemaType.KEYWORD),
    ("tipo", models.PayloadSchemaType.KEYWORD),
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
    texto = f'{poi["nome"]}. {poi["tipo"]}. {poi.get("destino_nome", "")}. {" ".join(poi["categorias"])}. {poi["descricao"]}'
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
        },
    )
```

### 4.5 Pesquisa semântica com filtros

Exemplo de consulta direta ao Qdrant; a API atual disponibiliza filtros por destino e tipo, não por raio semântico.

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

Exemplo de consulta direta; a API atual usa avaliações positivas e exclui todos os POIs avaliados, sem usar vetores negativos.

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
| Review e rating | não existe | `reviews` (fonte de verdade), `rating_medio` e `n_reviews` (cópia calculada) | não duplicados |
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
3. O `rating_medio` permanece no MongoDB e não é duplicado no payload Qdrant.
4. Onde fica o histórico de atividade: PostgreSQL ou MongoDB.
5. Embeddings só de POIs, ou também de destinos.
6. Mediadores: confirmar a variante embebida no backend (proposta) ou serviços independentes, e a estrutura de pacotes (`routers/`, `services/`, `mediators/`).
7. Reviews no MongoDB: confirmar a mudança face à versão anterior (o PostgreSQL deixou de ter a tabela `review` e a vista materializada de rating) e a ordem das escritas entre bases.

## 9. PoC PostgreSQL e MongoDB: backend e frontend

### Arranque local para os colegas

Este modo cria bases **locais e separadas** das bases já configuradas, sem alterar o ficheiro `.env` existente. Requer Docker Desktop iniciado, Docker Compose e Python 3.10 ou superior. Foi preparado para macOS/Linux; no Windows, usar um ambiente Linux/WSL com Docker configurado.

Na raiz do projeto:

```sh
bash iniciar-local.sh
```

O comando cria `.venv` e instala dependências se necessário; inicia PostgreSQL, MongoDB e Qdrant em containers com portas dinâmicas acessíveis apenas em `127.0.0.1`; configura o replica set e o esquema; insere o Porto e 17 POIs reais na primeira execução; e inicia o backend em `http://127.0.0.1:8000`. Antes de aceitar pedidos, o backend sincroniza o Qdrant. A primeira execução precisa de Internet para as imagens, dependências e o modelo de embeddings, e pode demorar. Se a porta 8000 estiver ocupada, executar, por exemplo, `SMART_TOURISM_HTTP_PORT=8001 bash iniciar-local.sh`.

As credenciais das bases e a chave de sessão são geradas localmente, guardadas em `.smart-tourism-local.env` com permissões privadas e reutilizadas nos arranques seguintes. Não partilhar nem fazer commit desse ficheiro. Estas credenciais não são a conta da aplicação: cada utilizador deve criar a sua conta na interface. O Qdrant não tem autenticação neste modo e está limitado ao próprio computador; esta configuração não é para produção ou exposição à rede.

Os volumes preservam os dados. O seed só é concluído uma vez: arrancar novamente não substitui edições nem repõe POIs apagados. A sincronização de vetores é incremental e não elimina pontos obsoletos automaticamente. Não executar duas sincronizações em simultâneo nem alterar POIs durante a carga.

`Ctrl+C` termina o backend, mas deixa as bases a funcionar. Para parar os containers sem apagar os dados, na raiz do projeto:

```sh
docker compose --project-name smart-tourism-local --project-directory . --env-file .smart-tourism-local.env -f local/compose.yml stop
```

Conservar o ficheiro de credenciais juntamente com os volumes: se se perder, credenciais recém-geradas **não** permitem automaticamente aceder às bases existentes. Restaurar o ficheiro original ou recuperar as credenciais das bases antes de voltar a arrancar; não apagar volumes para resolver o problema se os dados forem necessários.

**Validação:** o lançador foi testado numa cópia isolada, com um caminho alternativo para credenciais temporárias: iniciou as bases e o backend, e um segundo arranque preservou os dados e não recalculou os vetores. Também foram testados autenticação, transações e pesquisa. O comando normal ainda deve ser confirmado num computador de um colega: nesta sessão não foi possível voltar a aceder ao ficheiro de credenciais gerado devido à política de exclusão.

### Ligação manual ou a bases existentes

A PoC usa FastAPI, PyMongo e HTML/CSS/JavaScript. O backend lê `MONGODB_URI` de `mongo/atlas-credentials.env` (ficheiro local ignorado pelo Git) e usa `smart_tourism` por omissão. Não colocar credenciais no código nem no README.

Para preparar o ambiente em macOS, apenas na primeira vez:

```sh
cd tabdd/Class-B_Group-13-TABDD
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
```

Depois, com o Docker Desktop iniciado, executar `bash iniciar.sh` na raiz do projeto. O comando inicia ou reutiliza o container local `smart-tourism-qdrant`, aguarda a disponibilidade e inicia o backend. Com `MONGODB_URI` e `QDRANT_URL` configurados, o backend sincroniza os vetores antes de aceitar pedidos, mesmo quando iniciado diretamente com Uvicorn. A sincronização é incremental, pode demorar e não elimina pontos obsoletos. Se falhar, o backend não termina o arranque; a causa é apresentada no terminal. Usar `Ctrl+C` para parar o backend; o Qdrant mantém-se disponível para o próximo arranque.

Abrir `http://127.0.0.1:8000`. A documentação interativa da API fica em `http://127.0.0.1:8000/docs`. A interface permite filtrar POIs, pesquisar por proximidade e consultar reviews.

Para utilizar conta, preferências, favoritos, histórico e escrita de reviews, criar um ficheiro local `.env` na raiz do projeto (ignorado pelo Git). Não partilhar nem fazer commit deste ficheiro:

```dotenv
DATABASE_URL="host=SERVIDOR port=PORTA dbname=smart_tourism user=UTILIZADOR password=PALAVRA_PASSE"
SESSION_SECRET="SUBSTITUIR_POR_UMA_CHAVE_ALEATORIA_COM_PELO_MENOS_32_CARACTERES"
SESSION_HTTPS_ONLY=false
```

Uma chave aleatória pode ser gerada com `python -c "import secrets; print(secrets.token_urlsafe(32))"` e copiada para `SESSION_SECRET`. Reiniciar o backend após alterar o ficheiro. `SESSION_HTTPS_ONLY=false` é apenas para desenvolvimento local em HTTP; em HTTPS usar `true`. A conta da aplicação é separada da conta de acesso à base de dados.

O PostgreSQL deve conter o esquema e os dados iniciais de `postgresql/create_tables.sql` e `postgresql/insert_initial_data.sql` (incluindo o tipo `Turista`). Para guardar lugares favoritos, executar também `postgresql/create_favorito_poi.sql`: cria uma tabela separada e preserva os destinos favoritos já guardados, que não podem ser convertidos automaticamente em lugares. Os scripts de esquema e dados iniciais não são migrações idempotentes: verificar primeiro o estado da base partilhada e coordenar com a equipa antes de os executar. Não carregar `insert_test_data.sql` numa base partilhada sem acordo; inclui passwords de teste que não permitem login. No modo manual, estes scripts não são executados automaticamente; no modo local acima são executados apenas ao criar um volume PostgreSQL novo.

Os testes podem ser executados com `python -m unittest discover -s backend/tests -v`. Para executar também os testes de integração, configurar `TEST_DATABASE_URL` para uma base PostgreSQL **isolada de teste**. Para testar igualmente as duas bases, definir `TEST_MONGODB_URI`; os testes criam e removem apenas um schema PostgreSQL e uma base MongoDB temporários de nome aleatório. Não apontar estas variáveis para dados partilhados.

Para permitir várias reviews por utilizador num MongoDB existente, executar primeiro `mongo/migrate_reviews_multiple.js` como MongoDB Playground na ligação correta. O script substitui o índice único, sem apagar reviews. Não executar enquanto coexistirem versões antigas do backend que gravem reviews. O `mongo/schema.js` atualizado destina-se a bases novas ou já migradas.

No modo manual, para carregar os dados de demonstração anteriores, abrir `mongo/seed.mongodb.js` como MongoDB Playground, selecionar a connection usada para criar o schema e executar. Esse seed antigo não contém os 17 POIs do Porto: estes são preparados por `local/seed_porto.py` no modo local. O seed antigo usa `updateOne` com `upsert` e apenas insere se não existir uma review correspondente.

O seed não recalcula `rating_medio`, `n_reviews` ou `reviews_recentes` nos destinos e POIs. Esses campos são atualizados quando uma review é guardada pelo mediador ou quando se chama `recalcular_rating` para o alvo.

A interface permite iniciar sessão em `/login.html` e criar conta em `/register.html`, acessíveis através de «Entrar / Registar». A página `/profile.html` mostra os dados da conta, favoritos, reviews próprias e atividade recente. Depois de entrar, é possível guardar favoritos e criar reviews de POIs. A API também suporta reviews de destinos. O MongoDB tem de suportar transações; se o registo no histórico falhar depois de a review ser guardada, a API devolve `503` a indicar explicitamente que a review foi guardada. Não existe ainda reconciliação automática entre as bases.

Administradores podem aceder a `/admin.html` e criar ou eliminar destinos e pontos de interesse através de `/api/admin/destinations` e `/api/admin/pois`. As rotas verificam o tipo de utilizador no PostgreSQL em cada pedido; o registo normal cria apenas turistas. Um destino com POIs, reviews ou favoritos de destino não pode ser eliminado. Ao eliminar um POI, apagam-se definitivamente as suas reviews, capa, favoritos de todos os utilizadores e entradas de histórico associadas; a interface pede confirmação. Os dados de outros lugares e destinos são preservados. A criação e eliminação de POIs atualiza o número de lugares do destino numa transação MongoDB. A eliminação coordena favoritos e reviews deste backend com um bloqueio PostgreSQL, mas as bases não partilham uma transação: se houver falha é possível uma eliminação parcial. Nesse caso, repetir a eliminação do mesmo ID para concluir a limpeza; mesmo um POI já ausente tem os dados associados removidos, embora a API devolva `404`. Alterações diretas às bases não são coordenadas. É necessário MongoDB com suporte a transações. A atribuição do tipo Administrador a uma conta é uma operação separada, a coordenar com a equipa responsável pela base.

Na mesma página, o administrador pode adicionar um tipo de ponto de interesse, por exemplo «estádio», e usá-lo imediatamente ao criar um lugar. Os tipos novos ficam na coleção MongoDB `tipos_poi`, mesmo que ainda não tenham lugares; a conta da aplicação precisa de permissão de escrita e de criação da coleção. `POST /api/admin/poi-types` exige administrador e rejeita nomes vazios ou duplicados. `GET /api/poi-types` lista os tipos iniciais, os adicionados e os já usados em POIs existentes, para os formulários e filtros. Para ver novos tipos noutra página já aberta, atualizá-la.

Na administração, é possível escolher uma capa ao criar um POI ou guardar/substituir a capa de um lugar existente. O upload `PUT /api/admin/pois/{id}/cover` recebe os bytes do ficheiro no corpo (não JSON nem multipart); só administradores podem escrever. Aceita JPG, PNG e WebP até 2 MiB e 16 megapíxeis, valida o conteúdo e converte a primeira imagem para JPEG com dimensão máxima de 1600 × 1600, sem metadados. A coleção MongoDB `poi_capas` guarda uma capa binária por POI (`_id` igual ao ID do lugar); o documento em `pois` guarda `capa_url`. `GET /api/pois/{id}/cover` serve a imagem para a lista e o detalhe, sem incluir os bytes nas pesquisas. A substituição e a eliminação são transacionais. Se a capa falhar ao criar um lugar, a interface informa que o lugar já existe e permite repetir apenas o upload. URLs externas existentes continuam visíveis até serem substituídas; não é necessário migrar os POIs existentes.

### Pesquisa semântica e Qdrant

O comando `bash iniciar.sh` acima automatiza os passos abaixo para o Qdrant local, usando `127.0.0.1:6333` e sem chave API. Requer Docker Desktop e uma ligação MongoDB configurada. Não executar duas sincronizações em simultâneo nem alterar POIs durante a carga. Para uma configuração diferente, os passos manuais são:

Para desenvolvimento local, iniciar um Qdrant com armazenamento persistente (a porta não deve estar a ser usada):

```sh
docker run -d --name smart-tourism-qdrant -p 127.0.0.1:6333:6333 -v smart-tourism-qdrant:/qdrant/storage qdrant/qdrant:v1.14.1
```

Adicionar `QDRANT_URL=http://127.0.0.1:6333` ao ficheiro local de configuração descrito acima e reiniciar o backend. A instalação de `backend/requirements.txt` inclui o cliente e o modelo; na primeira utilização o modelo `paraphrase-multilingual-MiniLM-L12-v2` é descarregado, podendo demorar e necessitar de acesso à Internet. Os textos são codificados localmente. Para outro servidor, configurar também `QDRANT_API_KEY` se necessário; usar HTTPS para ligações remotas e não partilhar a chave.

Depois, com o ambiente virtual ativo e as ligações MongoDB e Qdrant configuradas, carregar os lugares:

```sh
python qdrant/carregar_pois.py
```

O script cria a coleção `pois` se necessário e sincroniza os lugares sem apagar pontos. Recalcula apenas os embeddings novos ou desatualizados e atualiza separadamente os payloads alterados. Pontos criados antes da carga incremental, sem identificação do modelo e versão, são recalculados uma vez. Para forçar uma reconstrução de todos os embeddings, usar `python qdrant/carregar_pois.py --reindexar`; fazê-lo quando o modelo for atualizado mantendo o mesmo nome ou houver uma alteração ao processo de embedding não refletida na versão. Alterar o modelo para outra dimensão também exige uma coleção compatível.

Para reconciliar pontos de lugares removidos **apenas numa coleção dedicada a este projeto**, usar `python qdrant/carregar_pois.py --prune`. Este comando elimina do Qdrant os pontos com `poi_id` que já não existem no MongoDB; não deve correr em simultâneo com alterações de POIs e recusa a remoção se a coleção MongoDB estiver vazia. Confirma primeiro as ligações e coordena com a equipa antes de operar sobre bases partilhadas.

Para demonstrar HNSW com o conjunto pequeno de POIs, o script configura a coleção `pois`, nova ou existente, com `m=16`, limiares `indexing_threshold` e `full_scan_threshold` de 10 KB e um segmento alvo. A indexação é assíncrona e depende do tamanho e da segmentação; o número de pontos não garante que todos estejam imediatamente indexados. Esta configuração é específica da demonstração e pode não ser a mais eficiente para outros volumes. Verificar o estado e `indexed_vectors_count` em `http://127.0.0.1:6333/collections/pois` quando se usa o Qdrant local.

Em «Por destino», escrever uma frase na barra de pesquisa para usar `GET /api/search?q=...`; os filtros de destino e tipo continuam disponíveis. O nome do destino também faz parte do texto usado para gerar o embedding do POI. A semelhança não garante que todos os resultados pertençam à cidade mencionada: selecionar o destino no filtro quando se pretende uma restrição exata. Com a barra vazia, os filtros listam lugares através do MongoDB. O resultado semântico inclui o score e os dados atuais do MongoDB; pontos órfãos são ignorados. Com sessão iniciada, a pesquisa é registada no histórico. A API `GET /api/me/recommendations`, sem ecrã dedicado na interface, exige sessão, usa reviews com nota 4 ou 5 e exclui todos os lugares já avaliados; sem reviews positivas, usa até três preferências de maior peso, se existirem. Após atualizar o texto dos embeddings, reiniciar o backend para sincronizar ou executar novamente o script de indexação.

No perfil é possível editar nome, e-mail e país de origem, consultar lugares favoritos e eliminar as próprias reviews. A gestão de favoritos e reviews de destinos continua disponível pela API; os dados guardados não são apagados ao remover a secção do perfil. As preferências anteriormente guardadas permanecem na base e podem ser utilizadas nas recomendações; a sua gestão continua disponível pela API, mas não no perfil. Na listagem de reviews é apresentado o nome atual da conta, incluindo em reviews antigas. O MongoDB e o subconjunto `reviews_recentes` continuam a guardar a cópia do nome à data da publicação; se o autor já não existir no PostgreSQL, a listagem usa essa cópia. Sem PostgreSQL configurado, a API usa as cópias e regista um aviso; se estiver configurado mas indisponível, devolve `503`.

Em 7 de dezembro de 2026 foram adicionados à base atual 13 locais reais do Porto, com nomes e coordenadas verificados no [Wikidata](https://www.wikidata.org/) e descrições próprias. Estes locais não fazem parte do seed original e a sua presença depende da base utilizada. Ao serem criados pela administração, os vetores correspondentes também foram guardados no Qdrant.

Com `QDRANT_URL` configurada, criar um lugar tenta indexá-lo e a resposta avisa se a indexação falhar; eliminar um lugar também remove o vetor. Uma falha ao eliminar pode deixar as bases parcialmente atualizadas: repetir a eliminação do mesmo ID. Alterações diretas ao MongoDB enquanto o backend está em execução exigem reiniciar o backend ou executar o script de sincronização; não são detetadas em tempo real. Não há transação distribuída. Sem Qdrant configurado, a listagem por filtros e a pesquisa geográfica continuam a funcionar, enquanto a pesquisa na barra e as recomendações devolvem `503`. Se MongoDB e Qdrant estiverem configurados mas a sincronização inicial falhar, o backend não fica disponível até a falha ser resolvida.

## 10. Ações do cliente e requisitos do backend

Esta secção parte do que o utilizador faz na interface e deduz o que o backend tem de expor. O objetivo é a versão mais simples que cumpre o enunciado: as funcionalidades pedidas, três ou mais integrações entre bases (uma com o Qdrant) e nada além disso. Os endpoints são propostas a validar pela equipa. O estado reflete o código atual: `backend/app/main.py`, `mongo_mediator.py` e `frontend/app.js`.

### 10.1 Simplificações assumidas

| Tema | Decisão simples | Fica de fora |
|---|---|---|
| Utilizadores | Registo e login com e-mail e palavra-passe. A palavra-passe é guardada com hash (`bcrypt` ou `argon2`) em `password_hash`. A sessão é um cookie assinado (`SessionMiddleware` do Starlette) com o `utilizador_id`, sem tabela de sessões. A gestão de destinos exige o tipo Administrador verificado no backend | Tokens JWT, refresh tokens, recuperação de palavra-passe, confirmação de e-mail, funcionalidades de Gestor de conteúdos, limite de tentativas |
| Favoritos | A interface guarda POIs e destinos, em tabelas e APIs separadas | Conversão automática de destinos em POIs |
| Embeddings | Só dos POIs (ponto 5 da secção 8). Coleção `pois` apenas | Coleção `destinos` no Qdrant |
| Histórico | Regista pesquisas, favoritos e reviews | Registo de vistas (gera muito volume) |
| Reviews | Criar várias reviews por utilizador e alvo e eliminar as próprias; `PUT` anterior atualiza a mais recente | Apagar contas |
| Listas | Parâmetro `limite` | Paginação por cursor |
| Consistência | Review e agregado na mesma transação MongoDB; histórico PostgreSQL numa operação posterior. Se o histórico falhar, o erro é registado e a API indica que a review já foi guardada | Reintentos entre bases, chaves de idempotência, rotina de reconciliação |
| Marca de favorito na exploração | O frontend pede os favoritos do utilizador uma vez e marca os destinos | Cruzamento no backend |
| Cache | Sem Redis (está só como opcional no diagrama) | Cache |

Quem não tem sessão pode usar A1 a A4, A11, registo e login. As rotas de perfil e preferências exigem sessão e devolvem `401` sem ela, quando a sessão está configurada. O `password_hash` do DDL (secção 2.2) mantém-se como está.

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
| A7 | Perfil | Ver e editar o perfil, escolher preferências e pesos | `GET` e `PUT /api/me`, `GET /api/preferences`, `GET` e `PUT /api/me/preferences` | Postgres L/E (as preferências numa transação) | Feito |
| A8 | Perfil | Guardar, listar e remover lugares favoritos; manter a API de destinos | `GET /api/me/favorite-pois`, `PUT` e `DELETE /api/me/favorite-pois/{poi_id}`; destinos em `/api/me/favorites` | Mongo L (valida o alvo), Postgres L/E (favorito e histórico) | Feito; POIs requerem `create_favorito_poi.sql` |
| A9 | Perfil | Ver o histórico de atividade | `GET /api/me/activity` | Postgres L | Feito |
| A10 | Reviews | Criar reviews de um destino ou POI e listar e eliminar as próprias | `GET /api/me/reviews`, `POST /api/me/reviews/{alvo_tipo}/{alvo_id}`, `DELETE /api/me/reviews/{review_id}`; `PUT` atualiza a mais recente ou cria se não existir | Postgres L (utilizador), Mongo L/E (review e agregados), Postgres E (histórico ao criar) | Requer migração do índice existente |
| A11 | Pesquisa em linguagem natural | Pesquisar por frase | `GET /api/search?q=...` | Qdrant L, Mongo L, Postgres E (histórico, só com sessão) | Feito; requer índice Qdrant |
| A12 | Recomendações | Obter recomendações personalizadas | `GET /api/me/recommendations` | Postgres L, Mongo L, Qdrant L, Mongo L (POIs) | Feito; requer índice Qdrant |

Integrações entre bases (requisito do enunciado): A8 (MongoDB e PostgreSQL), A10 (PostgreSQL e MongoDB), A11 (Qdrant, MongoDB e PostgreSQL) e A12 (as três). A11 e A12 cobrem a exigência de usar o Qdrant.

A3 devolve os campos de agregado quando estão presentes no POI. O frontend atual obtém também as reviews completas num pedido separado.

**Regras mínimas das ações mais complexas**

- **A5 (registo):** o e-mail é único (`409` se já existe). Grava o hash da palavra-passe, nunca o texto, e atribui o tipo `Turista` (`tipo_utilizador_id` é obrigatório).
- **A6 (login):** compara a palavra-passe com o hash e, se coincidir, guarda o `utilizador_id` na sessão. Erro com a mesma resposta (`401`) para e-mail desconhecido ou palavra-passe errada.
- **A8 (favorito):** confirma no MongoDB que o lugar ou destino existe (`404` se não), grava o favorito no PostgreSQL e regista a atividade `FAVORITO` apenas quando é novo. Um lugar removido do MongoDB continua removível dos favoritos.
- **A10 (review):** confirma o utilizador no PostgreSQL; o mediador MongoDB confirma o alvo e insere a review e recalcula o agregado na mesma transação (secção 3). Depois, regista a atividade `REVIEW` no PostgreSQL. A eliminação verifica o autor e recalcula os agregados na mesma transação; o histórico anterior mantém-se.
- **A11 (pesquisa):** gera o embedding da frase, pede os POIs mais próximos ao Qdrant, completa-os com o MongoDB mantendo a ordem do score e regista a atividade `PESQUISA`. Sem sessão, não regista.
- **A12 (recomendação):**
  1. Obtém do MongoDB os POIs que o utilizador avaliou com nota 4 ou mais.
  2. Se existirem, pede ao Qdrant os POIs semelhantes a esses.
  3. Se não existirem, faz uma pesquisa semântica com o texto das preferências de maior peso (do PostgreSQL), como em A11, mas sem registar atividade.
  4. Exclui os POIs que o utilizador já avaliou e devolve os documentos completos do MongoDB.

### 10.3 Ecrãs

| Ecrã | Ações | O que o backend tem de fornecer |
|---|---|---|
| Entrar e registar | A5, A6 | Registo e sessão; o frontend mostra os ecrãs seguintes conforme exista sessão |
| Explorar | A1, A2, A4, A11, A8 (marcar favorito) | Listagens filtradas, POIs por localização, pesquisa semântica e, com sessão, favoritos do utilizador |
| Detalhe do POI | A3, A10 | POI com reviews e, com sessão, formulário de review |
| Perfil | A7 a A9 | Perfil, preferências, favoritos e histórico |

### 10.4 O que o backend precisa

**Mediadores**

- `PostgresMediator`: `criar_utilizador`, `obter_utilizador_por_email`, `obter_utilizador`, `listar_preferencias`, `guardar_preferencias`, `adicionar_favorito`, `remover_favorito`, `listar_favoritos`, `registar_atividade`, `historico_recente`.
- `QdrantMediator`: `indexar_poi`, `pesquisar`, `recomendar`.
- `MongoMediator`: leituras, `criar_review`, `guardar_review`, `recalcular_rating` e `reviews_do_utilizador(utilizador_id, rating_min)` implementados. A10 utiliza `criar_review`.

**Serviços (só onde se cruzam bases)**

- Quatro serviços: favoritos (A8), reviews (A10), pesquisa (A11) e recomendações (A12).
- As restantes rotas chamam diretamente o mediador respetivo, sem serviço.
- O modelo de embeddings é carregado quando for necessário e reutilizado no processo.

**Autenticação**

- `SessionMiddleware` com chave secreta em `SESSION_SECRET` (ficheiro local ignorado pelo Git, como `MONGODB_URI`), cookie `HttpOnly` e `SameSite=Lax`.
- Uma dependência FastAPI (`utilizador_atual`) devolve o `utilizador_id` da sessão ou `401`. É usada em todas as rotas `/api/me`, e de forma opcional em A11.
- Biblioteca de hash de palavras-passe em `backend/requirements.txt`.

**Validação e erros**

- Modelos Pydantic: e-mail válido, palavra-passe com tamanho mínimo, `rating` de 1 a 5, comentário com tamanho máximo, `peso` de 1 a 5 e `q` com tamanho mínimo e máximo.
- Um `alvo_id` ou `destino_id` que não existe no MongoDB devolve `404`.
- Erros previstos: `401`, `404`, `409`, `422` e `503` para indisponibilidade das bases.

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
4. Ingestão para o Qdrant e `QdrantMediator`, e a pesquisa semântica (A11) — implementados.
5. Recomendações (A12) — implementadas.
6. Carga de dados em volume e experiências da Parte II-B.

Com esta ordem, as integrações de PostgreSQL com MongoDB (A8 e A10) ficam completas no passo 3, e as que usam o Qdrant (A11 e A12) nos passos 4 e 5.

## 11. Aplicação dos conteúdos das aulas e avaliação pendente

| Conteúdo | Aplicação ao projeto |
|---|---|
| [T05: NoSQL e agregados](https://moodle.isep.ipp.pt/mod/resource/view.php?id=85128) | Modelar em conjunto os dados acedidos na página de detalhe; manter as reviews completas separadas e apenas um subconjunto limitado no POI ou destino, evitando arrays de crescimento ilimitado. As cópias e os valores calculados exigem atualização e reconciliação. |
| [T02/T03: otimização de queries](https://moodle.isep.ipp.pt/mod/resource/view.php?id=82184) | Filtrar por utilizador, destino ou alvo e devolver apenas os campos necessários antes de cruzar resultados. Comparar estimativas e planos com a execução real; a seletividade e a distribuição dos dados influenciam o plano escolhido. |
| [T04: índices](https://moodle.isep.ipp.pt/mod/resource/view.php?id=83532) | Escolher índices para consultas reais: por exemplo, `(utilizador_id, criado_em DESC)` para histórico recente e `(alvo_tipo, alvo_id, criado_em)` para reviews por alvo. A melhoria de leitura tem custos de espaço e de manutenção nas escritas. |
| [TP02: vistas materializadas](https://moodle.isep.ipp.pt/mod/resource/view.php?id=80468) | Resultados pré-calculados poupam leituras e agregações, mas exigem espaço e uma política de atualização. O rating no MongoDB é um valor calculado, não uma vista materializada PostgreSQL; qualquer vista relacional seria uma alternativa a avaliar, não uma funcionalidade existente. |

Para a Parte II-B do [enunciado](https://moodle.isep.ipp.pt/mod/resource/view.php?id=84518), foram executadas experiências isoladas nas três bases. Os resultados, métodos e limitações estão no [relatório](RELATORIO.md), com os planos e tempos em [resultados_indices.json](resultados_indices.json) e o código de reprodução em [experiencias_indices.py](experiencias_indices.py). O conjunto de vetores é sintético e a aplicação de demonstração ainda precisa de dados adequados em maior volume. Para aprofundar a avaliação:

Foi também feita uma comparação com os 17 POIs reais da aplicação, numa coleção Qdrant local dedicada e com limiares reduzidos para que HNSW fosse construído: ver [resultados](qdrant/resultados_pois_reais.json) e [script](qdrant/experiencia_pois_reais.py). A experiência não altera a coleção da aplicação; requer que a API esteja ligada e que se indique um Qdrant de teste local.

1. Preparar dados representativos, registar volumes, distribuição, versões e índices existentes; usar a mesma query, parâmetros e dados nas comparações.
2. No PostgreSQL e no MongoDB, comparar os planos e métricas antes e depois dos índices escolhidos; incluir também um caso de baixa seletividade ou coleção pequena. Não remover índices necessários à PoC em produção.
3. No Qdrant, comparar pesquisa exata e pesquisa aproximada com HNSW, registando configuração, latências e `recall@10`; a pesquisa exata é uma referência sem uso de HNSW na consulta, não prova de remoção física do índice. Para filtros de payload, comparar também com e sem o índice correspondente.
4. Repetir medições, indicar condições de cache e reportar resultados observados, incluindo casos em que o índice não ajuda. A secção 3 regista uma medição preliminar com uma coleção muito pequena.

O enunciado também exige declarar a utilização de ferramentas de IA no relatório final. As referências acima requerem acesso ao Moodle da disciplina.
