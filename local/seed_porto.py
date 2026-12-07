from datetime import datetime, timezone

from pymongo.database import Database

POIS = [
    ("poi_clerigos", "Torre dos Clérigos", "monumento", 41.1456, -8.614, "Torre barroca com vista panorâmica sobre o centro histórico do Porto."),
    ("poi_lello", "Livraria Lello", "livraria", 41.1468, -8.6146, "Livraria histórica conhecida pela escadaria e pela arquitetura neogótica."),
    ("poi_bolhao", "Mercado do Bolhão", "mercado", 41.1497, -8.6048, "Mercado tradicional para descobrir produtos e sabores do Porto."),
    ("poi_209da083b6e54413950f2f41c1d3ce71", "Sé do Porto", "monumento", 41.1428, -8.6113, "Catedral histórica do Porto, situada no centro histórico da cidade."),
    ("poi_b9122844c192424b950b87998bdc949a", "Palácio da Bolsa", "monumento", 41.141369, -8.615686, "Palácio histórico do Porto, conhecido pelo Salão Árabe."),
    ("poi_f8c063123aca45f388f42019b386cc00", "Igreja de São Francisco", "monumento", 41.141, -8.616, "Igreja histórica junto à Ribeira, conhecida pelo interior em talha dourada."),
    ("poi_f83134e3684a400a8eae08a269f0019d", "Igreja do Carmo", "monumento", 41.147486, -8.616266, "Igreja histórica no centro do Porto, com fachada lateral revestida a azulejos."),
    ("poi_2800a79cd6914a0cb3145e45ab33adfd", "Igreja de Santo Ildefonso", "monumento", 41.146289, -8.606484, "Igreja do Porto conhecida pela fachada revestida a azulejos."),
    ("poi_83d4829dafb643cabd3b30cba88f4f7b", "Casa do Infante", "monumento", 41.140693, -8.614462, "Edifício histórico na Ribeira do Porto, associado à história da cidade."),
    ("poi_b810d36a346c48a6a936910d1dd8fe4e", "Museu do Carro Elétrico", "museu", 41.147159, -8.632998, "Museu dedicado à história dos carros elétricos e dos transportes no Porto."),
    ("poi_59b184897743485d911338539a6be407", "Centro Português de Fotografia", "museu", 41.14473, -8.61593, "Centro dedicado à fotografia, instalado no antigo edifício da Cadeia da Relação."),
    ("poi_9343f854d3f14ca085301c02a9efb210", "Museu do Holocausto do Porto", "museu", 41.15298, -8.63772, "Museu dedicado à memória e à educação sobre o Holocausto."),
    ("poi_a9767195a0914b2fb0fdd5c7a9cb0a9f", "Jardim Botânico do Porto", "jardim", 41.153335, -8.643079, "Jardim botânico da Universidade do Porto, com coleções de plantas."),
    ("poi_77ddfb809e8b4370847037ac2f384f01", "Jardins do Palácio de Cristal", "jardim", 41.14706, -8.62646, "Jardins públicos com percursos e vistas sobre o rio Douro."),
    ("poi_de234925b76f45baad5bf09c82c6f5b2", "Parque da Cidade do Porto", "parque", 41.16861111, -8.67833333, "Parque urbano com lagos, caminhos e espaços verdes, junto ao litoral."),
    ("poi_2af6ffd4506442b6841075de15204f82", "Casa da Música", "sala de concertos", 41.158886111, -8.630711111, "Sala de concertos na Boavista, com programação musical e arquitetura contemporânea."),
    ("poi_a17d473d55a2449ba9342873d073aca7", "Café Majestic", "café", 41.147169, -8.606553, "Café histórico na Rua de Santa Catarina, conhecido pela decoração Arte Nova."),
]


def preparar_porto(database: Database) -> bool:
    if database.inicializacao.find_one({"_id": "porto_v1"}):
        return False
    agora = datetime.now(timezone.utc)
    database.destinos.update_one(
        {"_id": "dest_porto"},
        {"$setOnInsert": {
            "nome": "Porto", "pais": "Portugal", "regiao": "Norte",
            "descricao": "Uma cidade de ruas históricas, miradouros e vida junto ao Douro.",
            "centro": {"type": "Point", "coordinates": [-8.6109, 41.1496]},
            "n_pois": 0, "n_reviews": 0, "rating_medio": None,
            "reviews_recentes": [], "atualizado_em": agora,
        }},
        upsert=True,
    )
    for poi_id, nome, tipo, lat, lon, descricao in POIS:
        database.pois.update_one(
            {"_id": poi_id},
            {"$setOnInsert": {
                "destino_id": "dest_porto", "destino_nome": "Porto",
                "nome": nome, "tipo": tipo, "descricao": descricao,
                "localizacao": {"type": "Point", "coordinates": [lon, lat]},
                "n_reviews": 0, "rating_medio": None, "reviews_recentes": [],
                "atualizado_em": agora,
            }},
            upsert=True,
        )
    total = database.pois.count_documents({"destino_id": "dest_porto"})
    database.destinos.update_one({"_id": "dest_porto"}, {"$set": {"n_pois": total}})
    database.inicializacao.insert_one({"_id": "porto_v1", "concluido_em": agora})
    return True
