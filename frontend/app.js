const statusDot = document.querySelector("#api-status-dot");
const statusLabel = document.querySelector("#api-status");
const destinationSelect = document.querySelector("#destination-select");
const typeSelect = document.querySelector("#type-select");
const searchInput = document.querySelector("#search-input");
const destinationForm = document.querySelector("#destination-form");
const nearbyForm = document.querySelector("#nearby-form");
const poiList = document.querySelector("#poi-list");
const feedback = document.querySelector("#feedback");
const resultCount = document.querySelector("#result-count");
const detail = document.querySelector("#poi-detail");
const reviewList = document.querySelector("#review-list");
const reviewCount = document.querySelector("#review-count");
const mapFrame = document.querySelector("#map-frame");
const mapLink = document.querySelector("#map-link");
let selectedPoiId = "";
let selectedPoi = null;
let currentUser = null;
let displayedReviews = [];
let favoriteIds = new Set();
let favoritesAvailable = false;
let mode = "destination";
let poisById = new Map();

function accountFeedback(message) {
  document.querySelector("#account-feedback").textContent = message;
}

function setStatus(online, message) {
  statusDot.classList.toggle("is-online", online);
  statusDot.classList.toggle("is-offline", online === false);
  statusLabel.textContent = message;
}

function setFeedback(message) {
  feedback.textContent = message;
}

function addOption(select, value, label) {
  const option = document.createElement("option");
  option.value = value;
  option.textContent = label;
  select.append(option);
}

async function loadDestinations() {
  const destinations = await getJson("/api/destinations");
  for (const destination of destinations) {
    addOption(destinationSelect, destination.id, destination.nome);
  }
}

function makePoiRow(poi) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "poi-row";
  button.dataset.poiId = poi.id;
  button.setAttribute("aria-label", `Ver ${poi.nome}`);

  const symbol = document.createElement(poi.capa_url ? "img" : "span");
  if (poi.capa_url) {
    symbol.className = "poi-thumbnail";
    symbol.src = poi.capa_url;
    symbol.alt = "";
    symbol.loading = "lazy";
    symbol.referrerPolicy = "no-referrer";
    symbol.addEventListener("error", () => {
      const fallback = document.createElement("span");
      fallback.className = "poi-symbol";
      fallback.setAttribute("aria-hidden", "true");
      fallback.textContent = poi.tipo.slice(0, 1).toUpperCase();
      symbol.replaceWith(fallback);
    });
  } else {
    symbol.className = "poi-symbol";
    symbol.setAttribute("aria-hidden", "true");
    symbol.textContent = poi.tipo.slice(0, 1).toUpperCase();
  }

  const text = document.createElement("span");
  const name = document.createElement("span");
  name.className = "poi-name";
  name.textContent = poi.nome;
  const meta = document.createElement("span");
  meta.className = "poi-meta";
  meta.textContent = `${poi.tipo} · ${poi.destino_nome || "Portugal"}`;
  text.append(name, meta);

  const rating = document.createElement("span");
  rating.className = "poi-rating";
  rating.textContent = poi.rating_medio ? `★ ${Number(poi.rating_medio).toFixed(1)}` : "POI";
  button.append(symbol, text, rating);
  button.addEventListener("click", () => selectPoi(poi.id));
  return button;
}

function renderPois(pois) {
  poisById = new Map(pois.map((poi) => [poi.id, poi]));
  poiList.replaceChildren(...pois.map(makePoiRow));
  resultCount.textContent = String(pois.length);
  if (pois.length === 0) {
    selectedPoiId = "";
    selectedPoi = null;
    displayedReviews = [];
    updateAccountActions();
    setFeedback("Não encontrámos resultados. Experimenta alterar os filtros ou o raio.");
    detail.innerHTML = "<p class=\"eyebrow\">DETALHE</p><h2>Sem resultados</h2><p class=\"muted\">Ajusta a pesquisa para explorar outros lugares.</p>";
    reviewList.replaceChildren();
    reviewCount.textContent = "0";
    return;
  }
  setFeedback(`${pois.length} ${pois.length === 1 ? "lugar encontrado" : "lugares encontrados"}`);
  selectPoi(pois[0].id);
}

async function loadDestinationPois() {
  const parameters = new URLSearchParams();
  if (destinationSelect.value) parameters.set("destino_id", destinationSelect.value);
  if (typeSelect.value) parameters.set("tipo", typeSelect.value);
  const term = searchInput.value.trim();
  if (term && term.length < 2) throw new Error("Escreve pelo menos dois caracteres para pesquisar.");
  if (term) parameters.set("q", term);
  const suffix = parameters.size ? `?${parameters.toString()}` : "";
  renderPois(await getJson(`/api/${term ? "search" : "pois"}${suffix}`));
}

async function loadNearbyPois() {
  const parameters = new URLSearchParams({
    latitude: document.querySelector("#latitude-input").value,
    longitude: document.querySelector("#longitude-input").value,
    raio_m: document.querySelector("#radius-select").value,
  });
  const type = document.querySelector("#nearby-type-select").value;
  if (type) parameters.set("tipo", type);
  renderPois(await getJson(`/api/pois/near?${parameters.toString()}`));
}

function updateMap(poi) {
  const coordinates = poi.localizacao && poi.localizacao.coordinates;
  if (coordinates === undefined || coordinates.length < 2) return;
  const longitude = Number(coordinates[0]);
  const latitude = Number(coordinates[1]);
  const bbox = `${longitude - 0.02},${latitude - 0.012},${longitude + 0.02},${latitude + 0.012}`;
  const parameters = new URLSearchParams({
    bbox,
    layer: "mapnik",
    marker: `${latitude},${longitude}`,
  });
  mapFrame.src = `https://www.openstreetmap.org/export/embed.html?${parameters.toString()}`;
  mapFrame.title = `Mapa centrado em ${poi.nome}`;
  mapLink.href = `https://www.openstreetmap.org/?mlat=${latitude}&mlon=${longitude}#map=16/${latitude}/${longitude}`;
}

function renderReviews(reviews) {
  displayedReviews = reviews;
  reviewCount.textContent = String(reviews.length);
  if (reviews.length === 0) {
    reviewList.innerHTML = "<p class=\"muted\">Ainda não existem reviews para este lugar.</p>";
    return;
  }
  const items = reviews.map((review) => {
    const article = document.createElement("article");
    article.className = "review-item";
    const topline = document.createElement("div");
    topline.className = "review-topline";
    const author = document.createElement("span");
    author.className = "review-author";
    author.textContent = review.utilizador_nome || "Visitante";
    const rating = document.createElement("span");
    rating.className = "review-rating";
    rating.textContent = `${"★".repeat(Number(review.rating))} ${review.rating}/5`;
    topline.append(author, rating);
    const comment = document.createElement("p");
    comment.className = "review-comment";
    comment.textContent = review.comentario;
    article.append(topline, comment);
    if (currentUser && review.utilizador_id === currentUser.utilizador_id) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "review-delete";
      remove.textContent = "Eliminar review";
      remove.addEventListener("click", async () => {
        if (!window.confirm("Queres eliminar esta review?")) return;
        const poiId = selectedPoiId;
        const reviewFeedback = document.querySelector("#review-feedback");
        remove.disabled = true;
        try {
          await getJson(`/api/me/reviews/${encodeURIComponent(review.id)}`, { method: "DELETE" });
        } catch (error) {
          remove.disabled = false;
          reviewFeedback.textContent = error.message;
          return;
        }
        try {
          if (selectedPoiId === poiId) {
            const [poi, updatedReviews] = await Promise.all([
              getJson(`/api/pois/${encodeURIComponent(poiId)}`),
              getJson(`/api/reviews?alvo_tipo=POI&alvo_id=${encodeURIComponent(poiId)}`),
            ]);
            if (selectedPoiId === poiId) {
              selectedPoi = poi;
              renderReviews(updatedReviews);
              const row = [...poiList.querySelectorAll(".poi-row")].find((item) => item.dataset.poiId === poiId);
              if (row) row.querySelector(".poi-rating").textContent = poi.rating_medio
                ? `★ ${Number(poi.rating_medio).toFixed(1)}` : "POI";
              reviewFeedback.textContent = "Review eliminada.";
            }
          }
        } catch (error) {
          reviewFeedback.textContent = `Review eliminada, mas não foi possível atualizar a lista: ${error.message}`;
        }
      });
      article.append(remove);
    }
    return article;
  });
  reviewList.replaceChildren(...items);
}

async function selectPoi(poiId) {
  selectedPoiId = poiId;
  selectedPoi = null;
  renderReviews([]);
  updateAccountActions();
  for (const row of poiList.querySelectorAll(".poi-row")) {
    row.classList.toggle("is-selected", row.dataset.poiId === poiId);
  }
  try {
    const [poi, reviews] = await Promise.all([
      getJson(`/api/pois/${encodeURIComponent(poiId)}`),
      getJson(`/api/reviews?alvo_tipo=POI&alvo_id=${encodeURIComponent(poiId)}`),
    ]);
    if (selectedPoiId !== poiId) return;
    selectedPoi = poi;
    updateAccountActions();
    const heading = document.createElement("h2");
    heading.textContent = poi.nome;
    const description = document.createElement("p");
    description.className = "muted";
    description.textContent = poi.descricao || "Sem descrição disponível.";
    const eyebrow = document.createElement("p");
    eyebrow.className = "eyebrow";
    eyebrow.textContent = `${poi.tipo} · ${poi.destino_nome || "Portugal"}`;
    const meta = document.createElement("div");
    meta.className = "detail-meta";
    const price = document.createElement("span");
    price.textContent = poi.preco_nivel === undefined ? "Preço não indicado" : `Preço ${"€".repeat(Number(poi.preco_nivel)) || "gratuito"}`;
    const categories = document.createElement("span");
    categories.textContent = (poi.categorias || []).join(" · ");
    meta.append(price, categories);
    detail.replaceChildren(eyebrow, heading, description, meta);
    if (poi.capa_url) {
      const cover = document.createElement("img");
      cover.className = "poi-cover";
      cover.src = poi.capa_url;
      cover.alt = `Capa de ${poi.nome}`;
      cover.referrerPolicy = "no-referrer";
      cover.addEventListener("error", () => { cover.hidden = true; });
      detail.append(cover);
    }
    updateMap(poi);
    renderReviews(reviews);
  } catch (error) {
    setFeedback(error.message);
  }
}

function updateAccountActions() {
  const favoriteButton = document.querySelector("#favorite-button");
  favoriteButton.hidden = !currentUser || !selectedPoi;
  if (!favoriteButton.hidden) {
    const isFavorite = favoriteIds.has(selectedPoi.id);
    const label = favoritesAvailable
      ? (isFavorite ? "Remover lugar dos favoritos" : "Guardar lugar nos favoritos")
      : "Favoritos indisponíveis";
    favoriteButton.disabled = !favoritesAvailable;
    favoriteButton.setAttribute("aria-pressed", String(isFavorite));
    favoriteButton.setAttribute("aria-label", label);
    favoriteButton.title = label;
  }
  document.querySelector("#review-form").hidden = !currentUser || !selectedPoi;
}

async function refreshFavorites() {
  try {
    const favorites = await getJson("/api/me/favorite-pois");
    favoriteIds = new Set(favorites.map((item) => item.poi_id));
    favoritesAvailable = true;
    updateAccountActions();
    document.querySelector("#favorite-feedback").textContent = "";
  } catch (error) {
    favoritesAvailable = false;
    document.querySelector("#favorite-feedback").textContent = `Não foi possível carregar os favoritos: ${error.message}`;
    updateAccountActions();
    throw error;
  }
}

async function loadAccount() {
  const accountLink = document.querySelector("#account-link");
  try {
    currentUser = await getJson("/api/me");
    document.querySelector("#mode-recommendations").hidden = false;
    accountLink.href = "/profile.html";
    accountLink.textContent = "Perfil";
    document.querySelector("#admin-nav").hidden = currentUser.tipo_utilizador !== "Administrador";
    await refreshFavorites();
  } catch (error) {
    if (error.status === 401) {
      currentUser = null;
      document.querySelector("#mode-recommendations").hidden = true;
      document.querySelector("#admin-nav").hidden = true;
      favoriteIds.clear();
      favoritesAvailable = false;
      accountLink.href = "/login.html";
      accountLink.textContent = "Entrar / Registar";
    } else {
      accountFeedback(error.message);
    }
  }
  updateAccountActions();
  renderReviews(displayedReviews);
}

document.querySelector("#favorite-button").addEventListener("click", async () => {
  if (!selectedPoi || !favoritesAvailable) return;
  const poiId = selectedPoi.id;
  const method = favoriteIds.has(poiId) ? "DELETE" : "PUT";
  const favoriteFeedback = document.querySelector("#favorite-feedback");
  favoritesAvailable = false;
  updateAccountActions();
  try {
    await getJson(`/api/me/favorite-pois/${encodeURIComponent(poiId)}`, { method });
  } catch (error) {
    favoritesAvailable = true;
    updateAccountActions();
    favoriteFeedback.textContent = error.message;
    return;
  }
  try {
    await refreshFavorites();
    favoriteFeedback.textContent = method === "PUT" ? "Lugar guardado nos favoritos." : "Favorito removido.";
  } catch (error) {
    favoriteFeedback.textContent = `Operação guardada, mas não foi possível atualizar o perfil: ${error.message}`;
  }
});

document.querySelector("#review-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selectedPoiId) return;
  const form = event.currentTarget;
  const poiId = selectedPoiId;
  const values = new FormData(form);
  const feedback = document.querySelector("#review-feedback");
  try {
    await sendJson(`/api/me/reviews/POI/${encodeURIComponent(poiId)}`, "POST", {
      rating: Number(values.get("rating")), comentario: values.get("comentario"),
    });
    form.reset();
    feedback.textContent = "Review guardada.";
  } catch (error) {
    feedback.textContent = error.message;
    return;
  }
  try {
    if (selectedPoiId === poiId) await selectPoi(poiId);
  } catch (error) {
    feedback.textContent = `Review guardada, mas não foi possível atualizar o perfil: ${error.message}`;
  }
});

function setMode(nextMode) {
  mode = nextMode;
  const destinationMode = mode === "destination";
  const nearbyMode = mode === "nearby";
  destinationForm.hidden = destinationMode === false;
  nearbyForm.hidden = !nearbyMode;
  document.querySelector("#mode-destination").classList.toggle("is-active", destinationMode);
  document.querySelector("#mode-destination").setAttribute("aria-selected", String(destinationMode));
  document.querySelector("#mode-nearby").classList.toggle("is-active", nearbyMode);
  document.querySelector("#mode-nearby").setAttribute("aria-selected", String(nearbyMode));
  document.querySelector("#mode-recommendations").classList.toggle("is-active", mode === "recommendations");
  document.querySelector("#mode-recommendations").setAttribute("aria-selected", String(mode === "recommendations"));
}

destinationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  setFeedback("A pesquisar...");
  try {
    await loadDestinationPois();
  } catch (error) {
    setFeedback(error.message);
  }
});
nearbyForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  setFeedback("A procurar por proximidade...");
  try {
    await loadNearbyPois();
  } catch (error) {
    setFeedback(error.message);
  }
});
document.querySelector("#mode-destination").addEventListener("click", () => setMode("destination"));
document.querySelector("#mode-nearby").addEventListener("click", () => setMode("nearby"));
document.querySelector("#mode-recommendations").addEventListener("click", async () => {
  setMode("recommendations");
  setFeedback("A procurar recomendações...");
  try {
    const recommendations = await getJson("/api/me/recommendations");
    renderPois(recommendations);
    if (!recommendations.length) setFeedback("Ainda não há recomendações. Avalia alguns lugares ou define preferências.");
  } catch (error) {
    setFeedback(error.message);
  }
});
destinationSelect.addEventListener("change", () => destinationForm.requestSubmit());
typeSelect.addEventListener("change", () => destinationForm.requestSubmit());

async function start() {
  try {
    await getJson("/api/health");
    setStatus(true, "MongoDB ligado");
    await loadDestinations();
    await loadDestinationPois();
  } catch (error) {
    setStatus(false, "MongoDB indisponível");
    setFeedback(error.message);
  }
  await loadAccount();
}

start();
