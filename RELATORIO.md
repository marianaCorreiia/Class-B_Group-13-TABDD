# Smart Tourism — relatório do projeto

- **Unidade curricular:** Advanced Topics in Databases
- **Turma e grupo:** Class B, grupo 13 — confirmar designação para a entrega
- **Especialização:** [a preencher]
- **Elementos:** Gabriela Ribeiro (1260527), André Gonçalves (1230794) e Mariana Correia (1211883)
- **Data:** dezembro de 2026

> **Informação ainda necessária para a entrega:** especialização e feedback efetivamente recebido na semana 9. As revisões técnicas conhecidas são descritas abaixo, mas não se atribuem ao feedback sem confirmação.

## Resumo

O projeto Rota é uma prova de conceito de uma plataforma turística baseada em persistência poliglota. Um backend Python integra PostgreSQL, MongoDB e Qdrant: o primeiro guarda dados relacionais de utilizadores, o segundo conteúdo turístico e reviews, e o terceiro embeddings de pontos de interesse para pesquisa semântica e recomendações. A interface permite explorar destinos, consultar locais por proximidade e interagir com a conta.

Foram avaliados três cenários de indexação relacionados com a aplicação. Em dados sintéticos e bases isoladas, os índices reduziram a mediana observada na consulta do histórico e na consulta de reviews; no cenário vetorial ensaiado, o HNSW manteve recall@10 de 1,00 mas não reduziu a mediana. Estes resultados dependem do conjunto de dados e do ambiente de teste e não constituem garantias gerais de desempenho.

## 1. Objetivo e tecnologias

A aplicação Rota permite explorar destinos e pontos de interesse (POIs), pesquisar por linguagem natural, obter recomendações e guardar atividade. Usa Python/FastAPI, uma interface web, PostgreSQL, MongoDB e Qdrant. A distribuição das responsabilidades segue as características das operações, em vez de guardar todos os dados no mesmo sistema.

## 2. Modelação e arquitetura

O frontend chama a API FastAPI. Os routers e serviços chamam mediadores específicos, que encapsulam o acesso a cada base. A comunicação entre bases é orquestrada pela aplicação, sem uma transação distribuída.

```text
Interface web → API FastAPI → serviços → mediador PostgreSQL → PostgreSQL
                                    ├→ mediador MongoDB    → MongoDB
                                    └→ mediador Qdrant     → Qdrant
```

Cada mediador encapsula as operações de uma base; os serviços coordenam os acessos entre elas. Esta organização evita que o frontend conheça os detalhes dos sistemas de persistência e permite testar os componentes separadamente. A API e os mediadores executam-se na mesma aplicação, não como microserviços independentes.

| Sistema | Informação | Organização e justificação |
|---|---|---|
| PostgreSQL | Utilizadores, tipos, preferências e pesos, favoritos e histórico | Tabelas relacionadas, chaves primárias/estrangeiras, restrições e transações. As relações e a unicidade do e-mail são apropriadas para dados de conta. Os IDs de destinos e POIs são referências lógicas para o MongoDB. |
| MongoDB | Destinos, POIs, coordenadas, imagens de capa e reviews | Documentos flexíveis para conteúdo turístico. Destinos e POIs têm IDs estáveis; as reviews ficam numa coleção separada. Agregados como média, número de reviews e reviews recentes são mantidos no alvo. Índices geoespaciais permitem pesquisas por proximidade. |
| Qdrant | Vetores dos POIs e payload com IDs e filtros | Os embeddings persistidos são pesquisados por similaridade cosseno. O payload relaciona cada vetor com o POI MongoDB e permite filtrar por destino e tipo. O ID do ponto é um UUID5 determinístico do ID do POI. |

### 2.1 Modelo relacional: PostgreSQL

As tabelas `tipo_utilizador`, `utilizador` e `preferencia` definem contas, perfis e o catálogo de interesses. `utilizador_preferencia` associa utilizadores a preferências com peso entre 1 e 5. As tabelas `favorito` e `favorito_poi` guardam, respetivamente, destinos e locais favoritos; `historico_atividade` regista vistas, pesquisas, favoritos e reviews.

As chaves primárias impedem duplicação das associações, a chave única do e-mail evita contas com o mesmo endereço e as chaves estrangeiras garantem a integridade entre tabelas PostgreSQL. Os IDs de destinos e POIs são referências **lógicas** para MongoDB: não existe uma chave estrangeira entre as duas bases. Os serviços verificam os alvos antes de determinadas escritas. O esquema e os índices estão em [postgresql/create_tables.sql](postgresql/create_tables.sql), [postgresql/create_favorito_poi.sql](postgresql/create_favorito_poi.sql) e [postgresql/create_indexes.sql](postgresql/create_indexes.sql).

### 2.2 Modelo documental e geográfico: MongoDB

As coleções principais são `destinos`, `pois`, `reviews` e `poi_capas`. Um destino tem identificação, nome, país e um centro geográfico; um POI referencia logicamente o destino e contém nome, tipo, descrição e localização. Os pontos geográficos usam GeoJSON com coordenadas pela ordem **longitude, latitude**, permitindo pesquisas por proximidade com índices `2dsphere`. Os validadores e índices encontram-se em [mongo/schema.js](mongo/schema.js).

As reviews de destinos e POIs usam a mesma coleção, distinguindo o alvo por `alvo_tipo` e `alvo_id` — uma forma de modelação polimórfica. São documentos separados, evitando que todas as reviews cresçam dentro do documento do alvo. O destino ou POI guarda a média, o número e um subconjunto de reviews recentes: os padrões *computed* e *subset* reduzem trabalho em leituras de detalhe, mas exigem manutenção em cada alteração. O nome do autor é uma cópia local (*extended reference*): facilita a leitura sem consulta ao PostgreSQL, mas pode ficar diferente do nome atual do perfil.

As capas são documentos binários separados, associados pelo ID do POI, para não transferir imagens juntamente com as listagens. Os índices compostos apoiam, entre outros acessos, a listagem de reviews por alvo e data. Índices aceleram determinadas leituras, mas ocupam espaço e acrescentam trabalho às escritas.

### 2.3 Modelo vetorial: Qdrant

A coleção `pois` guarda um vetor de 384 dimensões por POI e um payload com `poi_id`, `destino_id`, `tipo`, categorias, localização e metadados da geração. O ID do ponto é derivado deterministicamente do ID MongoDB com UUID5. O Qdrant calcula a similaridade e devolve IDs e scores; a API obtém depois os dados atuais dos locais no MongoDB. O payload permite restringir a consulta por destino e tipo, embora não substitua o documento turístico principal.

O modelo `paraphrase-multilingual-MiniLM-L12-v2` produz vetores normalizados de 384 dimensões. Foi escolhido para pesquisar texto em português sem treinar um modelo de raiz. O texto de cada POI inclui nome, tipo, destino, categorias e descrição. Após alterações diretas ao MongoDB é necessária a sincronização: `iniciar.sh` compara o hash do texto e a identificação do modelo com o Qdrant e recalcula apenas os embeddings novos ou alterados. Alterações apenas ao payload são atualizadas sem recalcular o vetor. É possível forçar uma reconstrução completa com `--reindexar`; a sincronização não é automática durante escritas diretas e não deve correr em simultâneo com alterações de POIs.

### 2.4 Consistência e evolução da proposta

As reviews separadas evitam um array de crescimento ilimitado; os agregados facilitam a leitura do detalhe, mas têm custo de manutenção. A review e o agregado são atualizados numa transação MongoDB, pelo que é necessária uma implantação que suporte transações. O histórico é registado depois no PostgreSQL: se esta operação falhar, a API indica que a review pode já ter sido guardada. A sincronização com o Qdrant também não é uma transação distribuída e uma falha pode exigir uma nova indexação.

O MongoDB suporta dados geográficos GeoJSON; os POIs são pesquisados por coordenadas e raio. O histórico relacional permite filtrar e ordenar atividade por utilizador. Os índices usados nestes acessos têm custo em espaço e em manutenção durante escritas.

Durante o desenvolvimento, a proposta inicial foi revista: o Qdrant passou a indexar apenas POIs, em vez de também indexar destinos, e a aplicação passou a permitir várias reviews de um utilizador ao mesmo alvo. O nome na review mantém-se como uma cópia no momento da publicação. Estas são decisões de desenvolvimento; a sua relação com o feedback da semana 9 deve ser confirmada pelo grupo.

Redis foi considerado como hipótese de cache, mas não está implementado. A sua utilização não é necessária para cumprir a escolha dos três paradigmas adotados; seria uma evolução a avaliar perante medições que justifiquem o custo adicional de infraestrutura e de invalidação.

## 3. Funcionalidades e integrações

- **Informação e geografia:** listagem de destinos e POIs, detalhe, filtro e pesquisa por proximidade.
- **Perfil:** registo, sessão, edição dos dados, preferências e pesos, favoritos e histórico. A interface também permite guardar e remover destinos favoritos.
- **Reviews:** criar, consultar e eliminar as próprias reviews de destinos e POIs. O nome guardado numa review é uma cópia no momento da publicação; editar o perfil não altera essa cópia.
- **Pesquisa semântica:** a barra com texto gera um embedding, consulta o Qdrant e completa os resultados com os documentos atuais do MongoDB. O PostgreSQL regista a pesquisa quando há sessão. Selecionar um destino ou tipo aplica o respetivo filtro exato; mencionar uma cidade ou categoria no texto não garante esse filtro. A ordenação por similaridade pode incluir locais de outros tipos.
- **Recomendações:** para um utilizador autenticado, usam-se POIs com avaliações 4 ou 5 e o Qdrant para encontrar semelhantes, excluindo os já avaliados. Sem reviews positivas, usam-se até três preferências de maior peso. Sem essas entradas, a lista pode ficar vazia.

Exemplos distintos de integração: favoritos (validação do alvo no MongoDB e persistência no PostgreSQL), reviews (conta e histórico PostgreSQL e conteúdo MongoDB), pesquisa (Qdrant e MongoDB, com histórico opcional no PostgreSQL) e recomendações (as três bases). As operações e os endpoints estão descritos no [README](README.md).

| Funcionalidade | Fluxo entre sistemas | Resultado |
|---|---|---|
| Favorito | MongoDB valida o destino ou POI; PostgreSQL guarda a associação ao utilizador | A conta mantém os locais guardados sem duplicar todo o conteúdo turístico. |
| Review | PostgreSQL identifica o utilizador; MongoDB guarda a review e atualiza o agregado; PostgreSQL regista a atividade | O detalhe apresenta avaliações e o perfil apresenta histórico; uma falha entre bases é comunicada. |
| Pesquisa | Qdrant pesquisa o vetor e devolve IDs; MongoDB fornece os documentos; PostgreSQL regista a pesquisa quando existe sessão | Pesquisa em linguagem natural com resultados apresentados pela aplicação. |
| Recomendação | MongoDB identifica locais avaliados; PostgreSQL fornece preferências quando necessário; Qdrant devolve semelhantes; MongoDB completa os dados | Lista personalizada que exclui POIs já avaliados. |

O frontend é uma prova de conceito funcional, não o objeto principal da avaliação. A seleção de um resultado destaca-o e apresenta os seus detalhes e mapa; a cor de seleção não representa o score de similaridade. Os principais endpoints são `GET /api/destinations`, `GET /api/pois`, `GET /api/pois/near`, `GET /api/search` e `GET /api/me/recommendations`, além das rotas de conta, favoritos e reviews.

O seed do modo local inclui 17 locais reais do Porto com coordenadas e descrições para demonstração; nomes e coordenadas dos 13 locais acrescentados foram verificados em Wikidata. Os dados sintéticos dos benchmarks são separados e não são apresentados como locais ou interações reais.

## 4. Avaliação experimental dos índices

Medições de 7 de dezembro de 2026 em containers locais **dedicados**, sem alterar as bases da aplicação. Os dados são sintéticos. Em cada série foram feitas 20 medições após uma consulta de aquecimento; indicam-se medianas observadas pelo cliente, incluindo comunicação com o container. A cache não foi controlada. Os planos e todas as latências encontram-se em [resultados_indices.json](resultados_indices.json); o código de geração e execução está em [experiencias_indices.py](experiencias_indices.py).

### 4.1 PostgreSQL — histórico recente

Com PostgreSQL 16.16, foram geradas 200 000 atividades, distribuídas uniformemente por 1 000 utilizadores. A query da aplicação seleciona as 50 atividades mais recentes de um utilizador, ordenadas por data e ID. Antes da experiência não existia o índice secundário `(utilizador_id, criado_em DESC)`; a chave primária continuou existente. Após a primeira série foi criado esse índice e executado `ANALYZE`. A equivalência dos resultados antes/depois foi verificada.

Consulta e índice ensaiados:

```sql
SELECT atividade_id, tipo, alvo_tipo, alvo_id, termo_pesquisa, criado_em
FROM historico_atividade
WHERE utilizador_id = 501
ORDER BY criado_em DESC, atividade_id DESC
LIMIT 50;

CREATE INDEX idx_hist_user_data
ON historico_atividade (utilizador_id, criado_em DESC);
```

| Condição | Plano observado | Mediana cliente |
|---|---|---:|
| Sem índice secundário | `Seq Scan`, ordenação e `Gather Merge` | 5,199 ms |
| Com índice | `Index Scan` e `Incremental Sort` | 0,326 ms |

O índice permite localizar as linhas do utilizador pela primeira coluna e ler por data. Continua a existir uma ordenação incremental para a ordenação adicional por ID. O benefício depende do volume, da seletividade, das estatísticas e do custo das escritas.

### 4.2 MongoDB — reviews por POI

Com MongoDB 7.0.48 foram geradas 150 000 reviews, 150 por alvo. A query procura o tipo e o ID do POI, ordena por data descendente e limita a 20 resultados. A primeira série foi executada sem o índice secundário; depois foi criado `{alvo_tipo: 1, alvo_id: 1, criado_em: -1}`. O índice `_id` manteve-se. A equivalência dos documentos devolvidos antes/depois foi verificada.

Consulta e índice ensaiados:

```javascript
db.reviews.find({ alvo_tipo: "POI", alvo_id: "poi_501" })
  .sort({ criado_em: -1 }).limit(20);
db.reviews.createIndex({ alvo_tipo: 1, alvo_id: 1, criado_em: -1 });
```

| Condição | Plano | Documentos / chaves examinados | Mediana cliente |
|---|---|---:|---:|
| Sem índice secundário | `COLLSCAN` + `SORT` | 150 000 / 0 | 30,978 ms |
| Com índice composto | `IXSCAN` + `FETCH` | 20 / 20 | 0,424 ms |

As duas igualdades estão no início do índice e a data permite ler pela ordem necessária. Neste conjunto seletivo evitou-se percorrer a coleção inteira. Não se pode extrapolar esta melhoria para coleções pequenas ou filtros pouco seletivos.

### 4.3 Qdrant — pesquisa vetorial

Com Qdrant 1.14.1 foram criados 25 000 vetores de 384 dimensões em coleção dedicada. Foram gerados embeddings de 60 textos turísticos e aplicadas perturbações sintéticas com seed 42. São dados de ensaio, **não embeddings de 25 000 POIs reais**. Foram usadas 20 perguntas também codificadas pelo modelo da aplicação.

Inicialmente, `m=0` e `indexing_threshold=0` desativaram HNSW e a indexação, e foi executada pesquisa exata. Em seguida foi configurado HNSW com `m=16`, `ef_construct=100`, `hnsw_ef=64`, limiar de indexação e limiar de pesquisa completa de 1 000 KB. A contagem de vetores indexados passou de zero para 25 000 antes da segunda série, que usou pesquisa aproximada.

A operação medida foi `query_points` para os 10 vetores mais próximos de cada pergunta. O recall@10 compara os IDs devolvidos pela pesquisa aproximada com os 10 resultados da pesquisa exata para a mesma pergunta. O procedimento e os parâmetros são reproduzíveis no script referido acima.

| Condição | Mediana cliente | Recall@10 face à pesquisa exata |
|---|---:|---:|
| Sem HNSW, pesquisa exata | 3,088 ms | Referência |
| HNSW, pesquisa aproximada | 4,392 ms | 1,00 |

Neste ensaio, o índice **não foi mais rápido**; o volume, a segmentação, os parâmetros e o overhead da consulta podem limitar o benefício. O recall foi 1,00 nas 20 perguntas, não uma garantia geral. O conjunto sintético e os resultados não substituem uma avaliação com embeddings e consultas reais. Após adicionar 13 locais reais do Porto, a coleção da aplicação tinha 17 pontos; inicialmente o Qdrant indicava zero vetores indexados nessa coleção pequena, embora a pesquisa funcionasse. Continua a ser necessário preparar mais dados apropriados para demonstrar a aplicação em volume.

#### Ensaio complementar com os 17 POIs reais

Os 17 POIs foram lidos da API e os seus embeddings calculados pelo modelo da aplicação numa coleção local **separada**. Foram feitas 10 perguntas, três medições por pergunta, com uma consulta de aquecimento antes de cada série. As medianas observadas pelo cliente foram **2,494 ms** para pesquisa exata sem HNSW e **3,772 ms** após indexação; o recall@10 foi **1,00**. Os 17 vetores foram efetivamente indexados na coleção de teste.

Para permitir a construção de HNSW num conjunto tão pequeno, o limiar de indexação e o limiar de pesquisa completa foram reduzidos para 10 KB nessa coleção. A experiência não alterou a coleção da aplicação. Os resultados estão em [qdrant/resultados_pois_reais.json](qdrant/resultados_pois_reais.json) e o procedimento em [qdrant/experiencia_pois_reais.py](qdrant/experiencia_pois_reais.py). O índice não ajudou neste ensaio, mas a comparação direta com os 25 000 vetores anteriores não isola apenas o volume: os dados, consultas e parâmetros também diferem.

Posteriormente, em 7 de dezembro, a coleção da aplicação foi reconfigurada para `m=16`, `ef_construct=100`, limiares de indexação e pesquisa completa de 10 KB e um segmento alvo. O Qdrant passou a indicar **17 pontos e 17 vetores indexados**, sem alteração dos IDs. A pesquisa «jardim botânico no Porto», filtrada para o Porto, devolveu os mesmos três primeiros locais antes e depois. A indexação ocorre em segundo plano; com outros dados ou segmentação, os pontos podem não ficar todos indexados imediatamente. A escolha de limiares baixos serve para demonstrar o índice com poucos dados e não garante melhor desempenho; o Qdrant pode escolher uma pesquisa completa conforme a consulta e os dados.

### 4.4 Reprodução e limitações

Usar apenas bases descartáveis: o script cria schemas, bases e coleções de teste e não os remove. Fornecer explicitamente URLs de PostgreSQL, MongoDB e Qdrant **dedicados**, e um ficheiro de saída:

```bash
.venv/bin/python experiencias_indices.py \
  --postgres 'postgresql://UTILIZADOR:PASSWORD@127.0.0.1:PORTA/BASE_TESTE' \
  --mongo 'mongodb://127.0.0.1:PORTA' \
  --qdrant 'http://127.0.0.1:PORTA' \
  --output resultados_indices.json
```

As URLs de teste utilizadas para esta medição não são configurações para a base real. O modelo tem de estar disponível localmente ou ser descarregado na primeira utilização. As comparações usam dados, consultas e parâmetros iguais em cada par; os tempos dependem do hardware, da cache, do Docker e da concorrência. Para melhorar a representatividade, repetir com dados de demonstração adequados e medir várias distribuições e volumes.

Para reprodução da aplicação por outros elementos, o modo local descrito no [README](README.md) prepara containers separados e um seed com 17 POIs reais do Porto. As credenciais são geradas localmente e os volumes são persistentes; o seed não repõe locais apagados após a primeira inicialização. Esse conjunto de demonstração não substitui os dados sintéticos de maior volume usados nas experiências acima.

## 5. Validação

Foram executados 55 testes backend numa cópia isolada, incluindo testes de integração com PostgreSQL, MongoDB e Qdrant de teste. Foram verificadas a criação e reutilização de credenciais sintéticas, a preservação de alterações ao seed, a autenticação às bases e uma transação MongoDB. O lançador foi exercitado com um caminho alternativo para credenciais de teste; um segundo arranque preservou os dados e não recalculou embeddings. O comando normal deve ainda ser confirmado por outro elemento do grupo, como indicado no [README](README.md).

A interface do perfil foi exercitada num navegador com API simulada: edição de dados, preferências, favoritos e reviews de destinos. Foi também testada uma pesquisa com o modelo real e dois POIs sintéticos: “Museus para visitar no Porto” ordenou o exemplo do Porto à frente do de Braga; o filtro de Porto devolveu apenas o primeiro. Num ambiente isolado com os 17 POIs, “jardim botânico no Porto” devolveu o Jardim Botânico do Porto em primeiro lugar. Estes exemplos não provam a qualidade para todas as pesquisas.

Na validação da carga incremental, com MongoDB e Qdrant de teste e um gerador de vetores simulado, a primeira carga gerou dois vetores e a segunda não gerou nenhum. Após acrescentar um POI, alterar o texto de outro e mudar apenas a localização de um terceiro, foram gerados dois vetores e atualizado um payload. Foram também testadas alterações ao identificador do modelo e a reconstrução forçada. Isto comprova as operações evitadas nesse teste, não uma redução de tempo medida em produção.

É necessário validar ainda a demonstração completa no ambiente final, incluindo configuração, dados reais, imagens e disponibilidade das bases. Não se assume que as bases da equipa já tenham sido carregadas com o volume sintético do benchmark.

## 6. Limitações e trabalho futuro

- Os 17 POIs do seed são suficientes para demonstrar funcionalidades, mas não representam por si só uma carga de produção. As experiências de volume usam dados sintéticos, cujas distribuições devem ser revistas perante dados reais.
- O HNSW foi mais lento nos ensaios apresentados; alterar limiares, volume ou hardware pode produzir outro resultado. Mais testes devem considerar distribuições, concorrência, custos de escrita e métricas de qualidade.
- A similaridade não interpreta automaticamente uma categoria ou cidade como filtro obrigatório. É necessário selecioná-las nos filtros quando se pretende uma restrição exata.
- As bases não partilham uma transação distribuída. Operações interrompidas podem exigir repetição ou reconciliação; a sincronização incremental não elimina pontos obsoletos sem uma operação explícita.
- O modo local destina-se a desenvolvimento no próprio computador. A gestão de segredos, autenticação do Qdrant, backups, rede e monitorização exigiriam outra configuração num ambiente de produção.

## 7. Conclusão

A solução demonstra a integração de modelos relacional, documental/geográfico e vetorial numa aplicação turística. As experiências mostram que a utilidade de um índice depende da consulta, dos dados e das condições de execução: os índices relacionais e documentais melhoraram as medições apresentadas, enquanto o HNSW não trouxe ganho temporal nos dois ensaios vetoriais descritos. A principal evolução necessária é validar a demonstração com o grupo e avaliar volumes e cargas mais representativos.

## 8. Referências

- [Documentação de índices PostgreSQL 16](https://www.postgresql.org/docs/16/indexes.html).
- [Índices geoespaciais 2dsphere — MongoDB](https://www.mongodb.com/docs/manual/core/indexes/index-types/geospatial/2dsphere/).
- [Indexação — Qdrant](https://qdrant.tech/documentation/concepts/indexing/).
- [Modelo paraphrase-multilingual-MiniLM-L12-v2](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2).
- [Wikidata](https://www.wikidata.org/) — consulta de nomes e coordenadas dos locais acrescentados.
- Código, esquema, procedimentos e resultados disponíveis no [README](README.md), [experiencias_indices.py](experiencias_indices.py), [resultados_indices.json](resultados_indices.json) e [resultados dos POIs](qdrant/resultados_pois_reais.json).

## 9. Feedback, IA e entrega

- **Feedback da semana 9:** [a preencher pela equipa com o feedback efetivamente recebido]. As alterações conhecidas à proposta são descritas na secção 2.4; a equipa deve indicar quais responderam ao feedback e justificar essa relação.
- **Utilização de IA:** foi utilizado um assistente Copilot para apoiar a implementação, os testes, a análise de resultados e a redação deste relatório. A equipa deve rever o conteúdo e declarar quaisquer outras ferramentas de IA que tenha utilizado.
- **Entrega:** confirmar os dados dos alunos e criar o ZIP com o nome `ClassQ_Branch_xxxxxxx_yyyyyyy_zzzzzzz.ZIP`, adaptado à turma, especialização e números dos elementos, até 8 de dezembro de 2026 às 23h59. Preparar a apresentação e a justificação das escolhas e resultados.
