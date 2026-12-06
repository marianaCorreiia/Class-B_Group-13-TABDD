CREATE TABLE IF NOT EXISTS favorito_poi (
    utilizador_id INT NOT NULL REFERENCES utilizador(utilizador_id) ON DELETE CASCADE,
    poi_id VARCHAR(64) NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (utilizador_id, poi_id)
);
