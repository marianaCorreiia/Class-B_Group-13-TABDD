const turismo = db.getSiblingDB("smart_tourism");
const reviews = turismo.getCollection("reviews");
const indexes = reviews.getIndexes();
const oldIndex = indexes.find((index) => index.name === "uq_reviews_utilizador_alvo");
const expected = { utilizador_id: 1, alvo_tipo: 1, alvo_id: 1 };
const otherUnique = indexes.find((index) =>
  index.unique && index.name !== "uq_reviews_utilizador_alvo" &&
  JSON.stringify(index.key) === JSON.stringify(expected)
);

if (otherUnique) {
  throw new Error(`Existe outro índice único para reviews: ${otherUnique.name}. Migração interrompida.`);
}

if (oldIndex) {
  if (!oldIndex.unique || JSON.stringify(oldIndex.key) !== JSON.stringify(expected)) {
    throw new Error("O índice existente não corresponde ao esperado; migração interrompida.");
  }
}

reviews.createIndex(
  { utilizador_id: 1, alvo_tipo: 1, alvo_id: 1, criado_em: -1 },
  { name: "idx_reviews_utilizador_alvo" },
);
if (oldIndex) {
  reviews.dropIndex(oldIndex.name);
}
console.log("Índice de reviews atualizado; os documentos existentes foram preservados.");
