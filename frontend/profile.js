const profileFeedback = document.querySelector("#profile-feedback");
const profileForm = document.querySelector("#profile-form");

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
  ]);
}

loadProfile();
