import os

from qdrant_client import QdrantClient, models

client = QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"))

if client.collection_exists("pois"):
    print("A coleção 'pois' já existe.")
else:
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
    print("Coleção 'pois' criada.")