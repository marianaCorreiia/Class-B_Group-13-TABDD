# Smart Tourism — relatório do projeto

- **Unidade curricular:** Advanced Topics in Databases
- **Turma e grupo:** Class B, grupo 13 — confirmar designação para a entrega
- **Elementos:** Gabriela Ribeiro (1260527), André Gonçalves (1230794) e Mariana Correia (1211883)
- **Data:** dezembro de 2026


## Resumo

O projeto Rota é uma prova de conceito de uma plataforma turística baseada em persistência poliglota. Um backend Python integra PostgreSQL, MongoDB e Qdrant: o primeiro guarda dados relacionais de utilizadores, o segundo conteúdo turístico e reviews, e o terceiro embeddings de pontos de interesse para pesquisa semântica e recomendações. A interface permite explorar destinos, consultar locais por proximidade e interagir com a conta.

Em 8 de dezembro de 2026, a aplicação disponibilizava 19 locais e 44 reviews de locais. Foram medidas leituras da API e comparados índices PostgreSQL e MongoDB em cópias isoladas de dados existentes. No ensaio vetorial com os locais da aplicação, a pesquisa aproximada obteve recall@10 de 1,00, mas uma mediana superior à da pesquisa exata. Estes resultados descrevem apenas as condições observadas e não demonstram o desempenho sob carga de produção.

## 1. Objetivo e tecnologias

A aplicação Rota permite explorar destinos e pontos de interesse (POIs), pesquisar por linguagem natural e guardar atividade; a API também permite obter recomendações. Usa Python/FastAPI, uma interface web, PostgreSQL, MongoDB e Qdrant. A distribuição das responsabilidades segue as características das operações, em vez de guardar todos os dados no mesmo sistema.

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

As coleções principais são `destinos`, `pois`, `reviews`, `poi_capas` e `tipos_poi`. Esta última guarda os tipos criados pelos administradores, independentemente de já existirem lugares desse tipo. Um destino tem identificação, nome, país e um centro geográfico; um POI referencia logicamente o destino e contém nome, tipo, descrição e localização. Os pontos geográficos usam GeoJSON com coordenadas pela ordem **longitude, latitude**, permitindo pesquisas por proximidade com índices `2dsphere`. Os validadores e índices encontram-se em [mongo/schema.js](mongo/schema.js).

As reviews de destinos e POIs usam a mesma coleção, distinguindo o alvo por `alvo_tipo` e `alvo_id` — uma forma de modelação polimórfica. São documentos separados, evitando que todas as reviews cresçam dentro do documento do alvo. O destino ou POI guarda a média, o número e um subconjunto de reviews recentes: os padrões *computed* e *subset* reduzem trabalho em leituras de detalhe, mas exigem manutenção em cada alteração. O nome do autor é uma cópia local (*extended reference*). A listagem de reviews consulta os nomes atuais no PostgreSQL numa única operação; o MongoDB e o subconjunto `reviews_recentes` conservam a cópia original.

As capas são documentos binários separados, associados pelo ID do POI, para não transferir imagens juntamente com as listagens. Os índices compostos apoiam, entre outros acessos, a listagem de reviews por alvo e data. Índices aceleram determinadas leituras, mas ocupam espaço e acrescentam trabalho às escritas.

### 2.3 Modelo vetorial: Qdrant

A coleção `pois` guarda um vetor de 384 dimensões por POI e um payload com `poi_id`, `destino_id`, `tipo`, categorias, localização e metadados da geração. O ID do ponto é derivado deterministicamente do ID MongoDB com UUID5. O Qdrant calcula a similaridade e devolve IDs e scores; a API obtém depois os dados atuais dos locais no MongoDB. O payload permite restringir a consulta por destino e tipo, embora não substitua o documento turístico principal.

O modelo `paraphrase-multilingual-MiniLM-L12-v2` produz vetores normalizados de 384 dimensões. Foi escolhido para pesquisar texto em português sem treinar um modelo de raiz. O texto de cada POI inclui nome, tipo, destino, categorias e descrição. No arranque do backend, com MongoDB e Qdrant configurados, o script de sincronização compara o hash do texto e a identificação do modelo com o Qdrant e recalcula apenas os embeddings novos ou alterados. Alterações apenas ao payload são atualizadas sem recalcular o vetor. É possível forçar uma reconstrução completa com `--reindexar`; alterações diretas ao MongoDB enquanto a aplicação está ligada não são sincronizadas em tempo real. A carga não deve correr em simultâneo com alterações de POIs.

### 2.4 Consistência e evolução da proposta

As reviews separadas evitam um array de crescimento ilimitado; os agregados facilitam a leitura do detalhe, mas têm custo de manutenção. A review e o agregado são atualizados numa transação MongoDB, pelo que é necessária uma implantação que suporte transações. O histórico é registado depois no PostgreSQL: se esta operação falhar, a API indica que a review pode já ter sido guardada. A sincronização com o Qdrant também não é uma transação distribuída e uma falha pode exigir uma nova indexação.

O MongoDB suporta dados geográficos GeoJSON; os POIs são pesquisados por coordenadas e raio. O histórico relacional permite filtrar e ordenar atividade por utilizador. Os índices usados nestes acessos têm custo em espaço e em manutenção durante escritas.

Durante o desenvolvimento, a proposta inicial foi revista: o Qdrant passou a indexar apenas POIs, em vez de também indexar destinos, e a aplicação passou a permitir várias reviews de um utilizador ao mesmo alvo. A listagem usa o nome atual do PostgreSQL, mantendo a cópia original no MongoDB. Estas são decisões de desenvolvimento; a sua relação com o feedback da semana 9 deve ser confirmada pelo grupo.

Redis foi considerado como hipótese de cache, mas não está implementado. A sua utilização não é necessária para cumprir a escolha dos três paradigmas adotados; seria uma evolução a avaliar perante medições que justifiquem o custo adicional de infraestrutura e de invalidação.

## 3. Funcionalidades e integrações

- **Informação e geografia:** listagem de destinos e POIs, detalhe, filtro e pesquisa por proximidade.
- **Perfil:** registo, sessão, edição dos dados, lugares favoritos, reviews e histórico. As preferências, os pesos e a gestão de favoritos e reviews de destinos continuam disponíveis através da API.
- **Reviews:** criar, consultar e eliminar as próprias reviews de destinos e POIs. A listagem mostra o nome atual do autor; a cópia guardada no MongoDB não é alterada ao editar o perfil.
- **Pesquisa semântica:** a barra com texto gera um embedding, consulta o Qdrant e completa os resultados com os documentos atuais do MongoDB. O PostgreSQL regista a pesquisa quando há sessão. Selecionar um destino ou tipo aplica o respetivo filtro exato; mencionar uma cidade ou categoria no texto não garante esse filtro. A ordenação por similaridade pode incluir locais de outros tipos.
- **Recomendações pela API:** para um utilizador autenticado, usam-se POIs com avaliações 4 ou 5 e o Qdrant para encontrar semelhantes, excluindo os já avaliados. Sem reviews positivas, usam-se até três preferências de maior peso. Sem essas entradas, a lista pode ficar vazia.

Exemplos distintos de integração: favoritos (validação do alvo no MongoDB e persistência no PostgreSQL), reviews (conta e histórico PostgreSQL e conteúdo MongoDB), pesquisa (Qdrant e MongoDB, com histórico opcional no PostgreSQL) e recomendações (as três bases). As operações e os endpoints estão descritos no [README](README.md).

| Funcionalidade | Fluxo entre sistemas | Resultado |
|---|---|---|
| Favorito | MongoDB valida o destino ou POI; PostgreSQL guarda a associação ao utilizador | A conta mantém os locais guardados sem duplicar todo o conteúdo turístico. |
| Review | PostgreSQL identifica o utilizador; MongoDB guarda a review e atualiza o agregado; PostgreSQL regista a atividade | O detalhe apresenta avaliações e o perfil apresenta histórico; uma falha entre bases é comunicada. |
| Pesquisa | Qdrant pesquisa o vetor e devolve IDs; MongoDB fornece os documentos; PostgreSQL regista a pesquisa quando existe sessão | Pesquisa em linguagem natural com resultados apresentados pela aplicação. |
| Recomendação | MongoDB identifica locais avaliados; PostgreSQL fornece preferências quando necessário; Qdrant devolve semelhantes; MongoDB completa os dados | Lista personalizada que exclui POIs já avaliados. |

O frontend é uma prova de conceito funcional, não o objeto principal da avaliação. A seleção de um resultado destaca-o e apresenta os seus detalhes e mapa; a cor de seleção não representa o score de similaridade. Os principais endpoints são `GET /api/destinations`, `GET /api/pois`, `GET /api/pois/near`, `GET /api/search` e `GET /api/me/recommendations`, além das rotas de conta, favoritos e reviews.

O seed do modo local inclui 17 locais do Porto com coordenadas e descrições para demonstração; nomes e coordenadas dos 13 locais acrescentados foram verificados em Wikidata. Os dados existentes na aplicação podem ser diferentes dos do seed, pois os locais podem ser adicionados, alterados ou removidos.

Em 8 de dezembro de 2026 foram adicionadas à base da aplicação duas reviews fictícias identificadas como «DEMONSTRAÇÃO» em cada um dos 18 POIs então disponíveis, com notas 4 e 5, usando a conta autenticada. Essas 36 reviews não representam visitas nem opiniões reais; afetam as médias e, para essa conta, a exclusão de locais já avaliados nas recomendações.

## 4. Avaliação com os dados existentes na aplicação

As contagens e medições seguintes foram obtidas em 8 de dezembro de 2026 a partir da aplicação em execução. São uma fotografia do conjunto existente nesse momento, não estimativas de utilização futura. As leituras públicas da API foram anónimas; a leitura do histórico exigiu uma sessão autenticada. Nenhuma destas consultas registou pesquisas no histórico.

### 4.1 Dados disponíveis

- A API devolveu **2 destinos** e **19 POIs**.
- As listagens de reviews de cada um dos 19 POIs devolveram **44 reviews** no total. Destas, **36 estavam identificadas como «DEMONSTRAÇÃO»**; as restantes oito não tinham essa marca no comentário. Não foi verificada a autenticidade das restantes.
- A leitura do histórico da conta autenticada devolveu **39 atividades**, abaixo do limite de 100 pedido. Esta contagem refere-se a uma conta, não ao total de atividades de todos os utilizadores.
- A coleção Qdrant da aplicação indicava **19 pontos e 17 vetores indexados** no momento da observação. A indexação ocorre em segundo plano; a pesquisa semântica medida devolveu 19 resultados.

As contagens de reviews referem-se apenas aos POIs devolvidos pela API, não incluem eventuais reviews de destinos e podem mudar com a utilização da aplicação. As avaliações de demonstração são dados existentes na aplicação, mas não devem ser interpretadas como satisfação de visitantes reais.

### 4.2 Leituras através da API

As medições foram sequenciais, feitas no cliente com HTTP local e sem sessão: uma chamada de aquecimento antes de cada série, seguida de dez repetições por operação, exceto cinco na pesquisa semântica. Indica-se a mediana das latências, incluindo API, comunicação com as bases e processamento da resposta; a cache não foi controlada.

| Operação | Parâmetros | Resultados | Repetições | Mediana |
|---|---|---:|---:|---:|
| Listagem de POIs | `GET /api/pois`, limite 100 | 19 | 10 | 55,440 ms |
| POIs por proximidade | `GET /api/pois/near`, latitude 41,1496, longitude -8,6109, raio 2 000 m | 14 | 10 | 54,608 ms |
| Reviews de um POI | `GET /api/reviews`, Torre dos Clérigos, limite 50 | 3 | 10 | 311,731 ms |
| Pesquisa semântica | `GET /api/search`, «jardim botânico no Porto», limite 20 | 19 | 5 | 76,371 ms |

A listagem e a proximidade usam o MongoDB; as reviews podem também envolver o PostgreSQL para obter nomes atuais, consoante a versão e configuração do backend. A pesquisa semântica inclui a geração do embedding e consultas ao Qdrant e ao MongoDB. Assim, os tempos são **ponta a ponta**, não tempos isolados das bases, e as operações não são diretamente comparáveis entre si.

### 4.3 PostgreSQL — índice de histórico com dados da aplicação

As 39 atividades devolvidas para a conta autenticada foram copiadas para uma tabela de teste num PostgreSQL 16.16 local e descartável. A cópia continha apenas o histórico dessa conta e o respetivo ID de utilizador foi substituído por um valor comum; a base da aplicação não foi alterada. A tabela de teste reproduziu as colunas usadas na consulta e a chave primária, não todo o esquema nem os dados dos restantes utilizadores.

Foi medida a consulta da aplicação que filtra por utilizador, ordena por `criado_em` e `atividade_id` descendentes e devolve até 50 atividades. Após a primeira série foi criado na cópia o índice `(utilizador_id, criado_em DESC)` definido em [postgresql/create_indexes.sql](postgresql/create_indexes.sql), seguido de `ANALYZE`. Em cada série foram feitas 30 medições após uma chamada de aquecimento; indica-se a mediana observada pelo cliente e a cache não foi controlada.

| Condição | Plano observado | Resultados | Mediana cliente |
|---|---|---:|---:|
| Sem índice secundário | `Seq Scan` + `Sort` | 39 | 0,560 ms |
| Com índice, escolha normal do PostgreSQL | `Seq Scan` + `Sort` | 39 | 0,435 ms |
| Com índice, leitura sequencial desencorajada | `Index Scan` + `Incremental Sort` | 39 | 0,410 ms |

O plano normal continuou a usar leitura sequencial mesmo depois da criação do índice, pelo que a diferença entre as duas primeiras medianas não pode ser atribuída ao seu uso. Com `enable_seqscan = off`, a leitura sequencial foi desencorajada e observou-se um `Index Scan`; a ordenação incremental continuou necessária para a ordenação adicional por ID. O resultado foi equivalente ao da consulta sem índice. As diferenças são pequenas e a ordem das séries, a cache e o ambiente podem influenciá-las; o ensaio não prova um ganho do índice na base original nem noutras cargas.

### 4.4 MongoDB — índice de reviews com dados da aplicação

Para comparar a mesma consulta com e sem índice, foram copiadas para um MongoDB 7.0.48 local e descartável as **44 reviews** devolvidas pela API para os 19 POIs e dois destinos disponíveis. A cópia usa os campos devolvidos pela API; não se assume que inclua reviews de alvos já removidos ou campos não expostos. A base da aplicação não foi alterada.

Foi selecionada a consulta de reviews da Torre dos Clérigos, com filtro por `alvo_tipo` e `alvo_id`, ordenação por `criado_em` descendente e limite 20. A primeira série não tinha índice secundário; antes da segunda foi criado na cópia o índice `{alvo_tipo: 1, alvo_id: 1, criado_em: -1}` definido em [mongo/schema.js](mongo/schema.js). Em cada série foram feitas 30 medições após uma chamada de aquecimento; a mediana é observada pelo cliente e a cache não foi controlada.

| Condição | Plano observado | Documentos / chaves examinados | Resultados | Mediana cliente |
|---|---|---:|---:|---:|
| Sem índice secundário | `COLLSCAN` + `SORT` | 44 / 0 | 3 | 0,976 ms |
| Com índice composto | `IXSCAN` + `FETCH` | 3 / 3 | 3 | 0,752 ms |

As duas séries devolveram as mesmas três reviews. Neste conjunto pequeno, o índice reduziu os documentos examinados de 44 para 3 e a mediana observada foi inferior em 0,224 ms. A diferença é pequena e depende do ambiente e da cache; não permite prever o ganho na base da aplicação nem sob carga. Os planos foram recolhidos na cópia, não na base original.

### 4.5 Pesquisa vetorial com os POIs da aplicação

Os 19 POIs foram lidos da API, codificados pelo modelo da aplicação e copiados para uma coleção de teste num Qdrant 1.14.1 local e separado. A coleção da aplicação não foi alterada. Foram usadas dez perguntas e três medições por pergunta, com uma consulta de aquecimento antes de cada série. As medianas são observadas pelo cliente e incluem comunicação local; a cache não foi controlada.

A primeira série usou pesquisa exata numa coleção sem HNSW. Depois foi configurado HNSW com `m=16`, `ef_construct=100`, `hnsw_ef=64` e limiares de indexação e de pesquisa completa de 10 KB; os 19 vetores estavam indexados antes da segunda série, que permitia pesquisa aproximada.

| Condição | Mediana cliente | Recall@10 face à pesquisa exata |
|---|---:|---:|
| Sem HNSW, pesquisa exata | 2,678 ms | Referência |
| Após indexação, pesquisa aproximada | 4,197 ms | 1,00 |

O recall@10 mede a proporção dos dez resultados exatos também devolvidos na pesquisa aproximada, não a relevância turística dos resultados. Neste ensaio a segunda série teve uma mediana superior; isso não prova que o índice seja sempre mais lento. Apesar de os vetores estarem indexados, o Qdrant pode escolher pesquisa completa numa consulta, pelo que não se afirma que todas tenham percorrido HNSW. A dimensão reduzida do conjunto, os limiares e o overhead local limitam a comparação.

### 4.6 Reprodução e limitações

Os resultados agregados das medições PostgreSQL e MongoDB encontram-se em [resultados_indices_dados_app_2026-12-08.json](resultados_indices_dados_app_2026-12-08.json), sem conteúdos do histórico ou das reviews. O procedimento e as latências do ensaio vetorial estão em [qdrant/experiencia_pois_reais.py](qdrant/experiencia_pois_reais.py) e [qdrant/resultados_pois_reais_2026-12-08_1220.json](qdrant/resultados_pois_reais_2026-12-08_1220.json). Para repetir o ensaio vetorial, disponibilizar a API e um Qdrant **dedicado a testes**, ambos em URLs locais, e indicar um ficheiro de saída:

```bash
.venv/bin/python qdrant/experiencia_pois_reais.py \
  --api http://127.0.0.1:8000 \
  --qdrant http://127.0.0.1:PORTA_TESTE \
  --output qdrant/resultados_pois_teste.json
```

O script cria uma coleção no Qdrant de teste e não a remove. O modelo tem de estar disponível localmente ou ser descarregado na primeira utilização. Os tempos dependem do hardware, da cache, da rede, do Docker e da concorrência; as poucas repetições não permitem caracterizar latências extremas nem carga concorrente.

Para reprodução da aplicação por outros elementos, o modo local descrito no [README](README.md) prepara containers separados e um seed com 17 POIs do Porto. As credenciais são geradas localmente e os volumes são persistentes; o seed não repõe locais apagados após a primeira inicialização. Os dados disponíveis noutro ambiente podem ser diferentes dos medidos aqui.

## 5. Validação

Foram executados 55 testes backend numa cópia isolada, incluindo testes de integração com PostgreSQL, MongoDB e Qdrant de teste. Foram verificadas a criação e reutilização de credenciais de teste, a preservação de alterações ao seed, a autenticação às bases e uma transação MongoDB. O lançador foi exercitado com um caminho alternativo para credenciais de teste; um segundo arranque preservou os dados e não recalculou embeddings. O comando normal deve ainda ser confirmado por outro elemento do grupo, como indicado no [README](README.md).

A interface do perfil foi exercitada num navegador com API simulada. Num ambiente isolado com os 17 POIs do seed, «jardim botânico no Porto» devolveu o Jardim Botânico do Porto em primeiro lugar. Este exemplo não prova a qualidade para todas as pesquisas.

Na validação da carga incremental, com MongoDB e Qdrant de teste e um gerador de vetores simulado, a primeira carga gerou dois vetores e a segunda não gerou nenhum. Após acrescentar um POI, alterar o texto de outro e mudar apenas a localização de um terceiro, foram gerados dois vetores e atualizado um payload. Foram também testadas alterações ao identificador do modelo e a reconstrução forçada. Isto comprova as operações evitadas nesse teste, não uma redução de tempo medida em produção.

A autenticação e a leitura do histórico da conta foram verificadas na aplicação durante a recolha dos dados. É necessário validar ainda a demonstração completa com o grupo no ambiente final, incluindo configuração, imagens e disponibilidade das bases.

## 6. Limitações e trabalho futuro

- Os 19 POIs observados são suficientes para demonstrar funcionalidades, mas não representam por si só uma carga de produção. As 36 reviews marcadas como demonstração não representam opiniões reais.
- A série de pesquisa aproximada teve maior latência no ensaio apresentado; alterar limiares, volume ou hardware pode produzir outro resultado. Mais testes devem considerar concorrência, custos de escrita e relevância dos resultados.
- Os ensaios de índices PostgreSQL e MongoDB foram feitos em cópias parciais obtidas pela API, não nas bases originais. A cópia PostgreSQL contém apenas o histórico de uma conta; a cópia MongoDB apenas as reviews dos alvos disponíveis.
- A similaridade não interpreta automaticamente uma categoria ou cidade como filtro obrigatório. É necessário selecioná-las nos filtros quando se pretende uma restrição exata.
- As bases não partilham uma transação distribuída. Operações interrompidas podem exigir repetição ou reconciliação; a sincronização incremental não elimina pontos obsoletos sem uma operação explícita.
- O modo local destina-se a desenvolvimento no próprio computador. A gestão de segredos, autenticação do Qdrant, backups, rede e monitorização exigiriam outra configuração num ambiente de produção.

## 7. Conclusão

A solução demonstra a integração de modelos relacional, documental/geográfico e vetorial numa aplicação turística. No histórico copiado, o PostgreSQL escolheu uma leitura sequencial mesmo com o índice; ao desencorajá-la, usou o índice, sem que as pequenas diferenças de latência permitam concluir um ganho geral. Nas reviews copiadas, o índice MongoDB reduziu os documentos examinados e a mediana observada. A pesquisa aproximada devolveu os mesmos dez vizinhos da pesquisa exata nas perguntas ensaiadas, mas com maior mediana nessa experiência. É necessário validar a demonstração com o grupo e repetir a avaliação quando existirem mais dados e cargas representativas.

## 8. Referências

- [Documentação de índices PostgreSQL 16](https://www.postgresql.org/docs/16/indexes.html).
- [Índices geoespaciais 2dsphere — MongoDB](https://www.mongodb.com/docs/manual/core/indexes/index-types/geospatial/2dsphere/).
- [Indexação — Qdrant](https://qdrant.tech/documentation/concepts/indexing/).
- [Modelo paraphrase-multilingual-MiniLM-L12-v2](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2).
- [Wikidata](https://www.wikidata.org/) — consulta de nomes e coordenadas dos locais acrescentados.
- Código e esquema no [README](README.md); resultados dos índices PostgreSQL e MongoDB em [resultados_indices_dados_app_2026-12-08.json](resultados_indices_dados_app_2026-12-08.json); procedimento e resultados do ensaio vetorial em [experiencia_pois_reais.py](qdrant/experiencia_pois_reais.py) e [resultados dos POIs](qdrant/resultados_pois_reais_2026-12-08_1220.json).
