const profileFeedback = document.querySelector("#profile-feedback");
const profileForm = document.querySelector("#profile-form");
const preferencesForm = document.querySelector("#preferences-form");
const preferencesFeedback = document.querySelector("#preferences-feedback");
const destinationSelect = document.querySelector("#profile-destination");
const destinationFeedback = document.querySelector("#destination-feedback");
const destinationFavorite = document.querySelector("#destination-favorite");
let destinations = [];
let favoriteDestinations = new Set();
let destinationFavoritesAvailable = false;

function formatDate(value) {
  return value ? new Date(value).toLocaleString("pt-PT") : "Não indicado";
}

function showProfile(user) {
  document.querySelector("#profile-name").textContent = user.nome;
  document.querySelector("#profile-email").textContent = user.email;
  document.querySelector("#profile-country").textContent = user.pais_origem || "Não indicado";
  document.querySelector("#profile-created").textContent = formatDate(user.criado_em);
  profileForm.elements.nome.value = user.nome;
  profileForm.elements.email.value = user.email;
  profileForm.elements.pais_origem.value = user.pais_origem || "";
}

profileForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = new FormData(profileForm);
  const button = profileForm.querySelector("button");
  button.disabled = true;
  try {
    const user = await sendJson("/api/me", "PUT", {
      nome: values.get("nome"), email: values.get("email"),
      pais_origem: values.get("pais_origem") || null,
    });
    showProfile(user);
    profileFeedback.textContent = "Dados atualizados.";
  } catch (error) {
    profileFeedback.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

async function loadPreferences() {
  try {
    const [available, selected] = await Promise.all([
      getJson("/api/preferences"), getJson("/api/me/preferences"),
    ]);
    const weights = new Map(selected.map((item) => [item.preferencia_id, item.peso]));
    const fields = available.map((preference) => {
      const label = document.createElement("label");
      label.className = "field";
      label.textContent = preference.nome;
      const select = document.createElement("select");
      select.name = String(preference.preferencia_id);
      for (let weight = 0; weight <= 5; weight += 1) {
        const option = document.createElement("option");
        option.value = String(weight);
        option.textContent = weight ? String(weight) : "Não selecionada";
        select.append(option);
      }
      select.value = String(weights.get(preference.preferencia_id) || 0);
      label.append(select);
      return label;
    });
    document.querySelector("#preferences-list").replaceChildren(...fields);
    preferencesFeedback.textContent = available.length ? "" : "Não há preferências disponíveis.";
    preferencesForm.hidden = !available.length;
  } catch (error) {
    preferencesFeedback.textContent = `Não foi possível carregar as preferências: ${error.message}`;
  }
}

preferencesForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = preferencesForm.querySelector("button");
  button.disabled = true;
  try {
    const preferences = [...preferencesForm.querySelectorAll("select")]
      .filter((select) => Number(select.value) > 0)
      .map((select) => ({ preferencia_id: Number(select.name), peso: Number(select.value) }));
    await sendJson("/api/me/preferences", "PUT", { preferencias: preferences });
    preferencesFeedback.textContent = "Preferências guardadas.";
  } catch (error) {
    preferencesFeedback.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

function updateDestinationFavorites() {
  const selected = favoriteDestinations.has(destinationSelect.value);
  destinationFavorite.disabled = !destinationFavoritesAvailable || !destinationSelect.value;
  destinationFavorite.textContent = selected ? "Remover dos favoritos" : "Guardar nos favoritos";
  destinationFavorite.setAttribute("aria-pressed", String(selected));
  const names = [...favoriteDestinations].map((id) => destinations.find((item) => item.id === id)?.nome || id);
  document.querySelector("#favorite-destinations").textContent = names.length
    ? `Destinos favoritos: ${names.join(", ")}` : "Ainda não tens destinos favoritos.";
}

async function loadDestinationReviews() {
  const id = destinationSelect.value;
  const list = document.querySelector("#destination-reviews");
  list.textContent = "A carregar...";
  try {
    const reviews = await getJson(`/api/reviews?alvo_tipo=DESTINO&alvo_id=${encodeURIComponent(id)}`);
    if (destinationSelect.value !== id) return;
    if (!reviews.length) {
      list.textContent = "Ainda não existem reviews para este destino.";
      return;
    }
    list.replaceChildren(...reviews.map((review) => {
      const item = document.createElement("article");
      item.className = "review-item";
      const title = document.createElement("strong");
      title.textContent = `${review.utilizador_nome || "Visitante"} · ${review.rating}/5`;
      const comment = document.createElement("p");
      comment.className = "review-comment";
      comment.textContent = review.comentario;
      item.append(title, comment);
      return item;
    }));
  } catch (error) {
    if (destinationSelect.value === id) list.textContent = `Não foi possível carregar as reviews: ${error.message}`;
  }
}

async function loadDestinations() {
  try {
    destinations = await getJson("/api/destinations");
    destinationSelect.replaceChildren(...destinations.map((destination) => {
      const option = document.createElement("option");
      option.value = destination.id;
      option.textContent = destination.nome;
      return option;
    }));
    if (!destinations.length) {
      destinationFeedback.textContent = "Ainda não existem destinos.";
      return;
    }
    document.querySelector("#destination-content").hidden = false;
    destinationFeedback.textContent = "";
    await Promise.all([
      loadDestinationReviews(),
      (async () => {
        try {
          favoriteDestinations = new Set((await getJson("/api/me/favorites")).map((item) => item.destino_id));
          destinationFavoritesAvailable = true;
          updateDestinationFavorites();
        } catch (error) {
          destinationFeedback.textContent = `Não foi possível carregar os favoritos: ${error.message}`;
        }
      })(),
    ]);
  } catch (error) {
    destinationFeedback.textContent = `Não foi possível carregar os destinos: ${error.message}`;
  }
}

destinationSelect.addEventListener("change", () => {
  updateDestinationFavorites();
  loadDestinationReviews();
});

destinationFavorite.addEventListener("click", async () => {
  const id = destinationSelect.value;
  const method = favoriteDestinations.has(id) ? "DELETE" : "PUT";
  destinationFavoritesAvailable = false;
  updateDestinationFavorites();
  try {
    await getJson(`/api/me/favorites/${encodeURIComponent(id)}`, { method });
    if (method === "PUT") favoriteDestinations.add(id);
    else favoriteDestinations.delete(id);
    destinationFeedback.textContent = method === "PUT" ? "Destino guardado nos favoritos." : "Favorito removido.";
  } catch (error) {
    destinationFeedback.textContent = error.message;
  } finally {
    destinationFavoritesAvailable = true;
    updateDestinationFavorites();
  }
});

document.querySelector("#destination-review-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const id = destinationSelect.value;
  const values = new FormData(form);
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    await sendJson(`/api/me/reviews/DESTINO/${encodeURIComponent(id)}`, "POST", {
      rating: Number(values.get("rating")), comentario: values.get("comentario"),
    });
    form.reset();
    destinationFeedback.textContent = "Review guardada.";
    if (destinationSelect.value === id) await loadDestinationReviews();
    await loadSection("/api/me/reviews", "#my-reviews-list", renderReviews);
  } catch (error) {
    destinationFeedback.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

function renderFavorites(favorites) {
  const list = document.querySelector("#favorites-list");
  if (!favorites.length) {
    list.textContent = "Ainda não tens lugares favoritos.";
    return;
  }
  list.replaceChildren(...favorites.map((favorite) => {
    const row = document.createElement("div");
    row.className = "favorite-row";
    const name = document.createElement("span");
    name.textContent = favorite.nome || `${favorite.poi_id} (lugar indisponível)`;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "review-delete";
    remove.textContent = "Remover";
    remove.setAttribute("aria-label", `Remover ${name.textContent} dos favoritos`);
    remove.addEventListener("click", async () => {
      remove.disabled = true;
      try {
        await getJson(`/api/me/favorite-pois/${encodeURIComponent(favorite.poi_id)}`, { method: "DELETE" });
      } catch (error) {
        remove.disabled = false;
        profileFeedback.textContent = error.message;
        return;
      }
      row.remove();
      if (!list.children.length) list.textContent = "Ainda não tens lugares favoritos.";
      profileFeedback.textContent = "Favorito removido.";
    });
    row.append(name, remove);
    return row;
  }));
}

function renderReviews(reviews) {
  const list = document.querySelector("#my-reviews-list");
  if (!reviews.length) {
    list.textContent = "Ainda não escreveste reviews.";
    return;
  }
  list.replaceChildren(...reviews.map((review) => {
    const article = document.createElement("article");
    article.className = "review-item";
    const title = document.createElement("div");
    title.className = "review-topline";
    const name = document.createElement("strong");
    name.textContent = review.alvo_nome || `${review.alvo_id} (indisponível)`;
    const rating = document.createElement("span");
    rating.className = "review-rating";
    rating.textContent = `${review.rating}/5`;
    title.append(name, rating);
    const comment = document.createElement("p");
    comment.className = "review-comment";
    comment.textContent = review.comentario;
    const date = document.createElement("p");
    date.className = "muted";
    date.textContent = formatDate(review.criado_em);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "review-delete";
    remove.textContent = "Eliminar review";
    remove.addEventListener("click", async () => {
      if (!window.confirm("Queres eliminar esta review?")) return;
      remove.disabled = true;
      try {
        await getJson(`/api/me/reviews/${encodeURIComponent(review.id)}`, { method: "DELETE" });
      } catch (error) {
        remove.disabled = false;
        profileFeedback.textContent = error.message;
        return;
      }
      article.remove();
      if (!list.children.length) list.textContent = "Ainda não escreveste reviews.";
      profileFeedback.textContent = "Review eliminada.";
      if (review.alvo_tipo === "DESTINO" && review.alvo_id === destinationSelect.value) {
        await loadDestinationReviews();
      }
    });
    article.append(title, comment, date, remove);
    return article;
  }));
}

function renderActivity(activity) {
  const list = document.querySelector("#activity-list");
  if (!activity.length) {
    list.textContent = "Ainda não tens atividade registada.";
    return;
  }
  list.replaceChildren(...activity.map((item) => {
    const row = document.createElement("p");
    row.className = "muted";
    row.textContent = `${item.tipo} · ${item.alvo_id || item.termo_pesquisa || ""} · ${formatDate(item.criado_em)}`;
    return row;
  }));
}

async function loadSection(path, selector, render) {
  try {
    render(await getJson(path));
  } catch (error) {
    document.querySelector(selector).textContent = `Não foi possível carregar: ${error.message}`;
  }
}

document.querySelector("#logout-button").addEventListener("click", async () => {
  try {
    await getJson("/api/auth/logout", { method: "POST" });
    window.location.assign("/");
  } catch (error) {
    profileFeedback.textContent = error.message;
  }
});

async function loadProfile() {
  let user;
  try {
    user = await getJson("/api/me");
  } catch (error) {
    if (error.status === 401) {
      document.querySelector("#profile-login").hidden = false;
    } else {
      profileFeedback.textContent = error.message;
    }
    return;
  }
  showProfile(user);
  document.querySelector("#admin-link").hidden = user.tipo_utilizador !== "Administrador";
  document.querySelector("#profile-content").hidden = false;
  await Promise.all([
    loadSection("/api/me/favorite-pois", "#favorites-list", renderFavorites),
    loadSection("/api/me/reviews", "#my-reviews-list", renderReviews),
    loadSection("/api/me/activity", "#activity-list", renderActivity),
    loadPreferences(),
    loadDestinations(),
  ]);
}

loadProfile();
