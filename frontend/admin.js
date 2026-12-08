const adminFeedback = document.querySelector("#admin-feedback");
const adminList = document.querySelector("#admin-destinations");
const adminForm = document.querySelector("#destination-admin-form");
const poiList = document.querySelector("#admin-pois");
const poiForm = document.querySelector("#poi-admin-form");
const poiDestination = document.querySelector("#poi-destination");
const poiTypeForm = document.querySelector("#poi-type-form");
const poiType = document.querySelector("#poi-type");

poiTypeForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = poiTypeForm.querySelector("button");
  button.disabled = true;
  let created;
  try {
    created = await sendJson("/api/admin/poi-types", "POST", {
      nome: new FormData(poiTypeForm).get("nome"),
    });
    poiTypeForm.reset();
  } catch (error) {
    adminFeedback.textContent = error.message;
    button.disabled = false;
    return;
  }
  try {
    renderPoiTypes(poiType, await getJson("/api/poi-types"), "Seleciona um tipo", created.nome);
    adminFeedback.textContent = "Tipo adicionado e selecionado.";
  } catch (error) {
    adminFeedback.textContent = `Tipo adicionado, mas não foi possível atualizar a lista: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});

function validateCover(file) {
  if (file.size > 2 * 1024 * 1024) throw new Error("A imagem não pode ultrapassar 2 MB.");
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
    throw new Error("Usa uma imagem JPG, PNG ou WebP.");
  }
}

async function uploadCover(poiId, file) {
  validateCover(file);
  return getJson(`/api/admin/pois/${encodeURIComponent(poiId)}/cover`, {
    method: "PUT", headers: { "Content-Type": file.type }, body: file,
  });
}

function renderDestinations(destinations) {
  const selected = poiDestination.value;
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = destinations.length ? "Seleciona um destino" : "Adiciona primeiro um destino";
  poiDestination.replaceChildren(placeholder, ...destinations.map((destination) => {
    const option = document.createElement("option");
    option.value = destination.id;
    option.textContent = `${destination.nome} · ${destination.pais}`;
    return option;
  }));
  poiDestination.value = destinations.some((destination) => destination.id === selected) ? selected : "";
  if (!destinations.length) {
    adminList.textContent = "Ainda não existem destinos.";
    return;
  }
  adminList.replaceChildren(...destinations.map((destination) => {
    const row = document.createElement("div");
    row.className = "favorite-row";
    const name = document.createElement("span");
    name.textContent = `${destination.nome} · ${destination.pais}`;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "review-delete";
    remove.textContent = "Eliminar";
    remove.setAttribute("aria-label", `Eliminar ${destination.nome}`);
    remove.addEventListener("click", async () => {
      if (!window.confirm(`Queres eliminar o destino ${destination.nome}?`)) return;
      remove.disabled = true;
      try {
        await getJson(`/api/admin/destinations/${encodeURIComponent(destination.id)}`, { method: "DELETE" });
      } catch (error) {
        remove.disabled = false;
        adminFeedback.textContent = error.message;
        return;
      }
      try {
        renderDestinations(await getJson("/api/admin/destinations"));
        adminFeedback.textContent = "Destino eliminado.";
      } catch (error) {
        adminFeedback.textContent = `Destino eliminado, mas não foi possível atualizar a lista: ${error.message}`;
      }
    });
    row.append(name, remove);
    return row;
  }));
}

adminForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = new FormData(adminForm);
  const button = adminForm.querySelector("button");
  button.disabled = true;
  try {
    await sendJson("/api/admin/destinations", "POST", {
      nome: values.get("nome"), pais: values.get("pais"), regiao: values.get("regiao"),
      descricao: values.get("descricao"), latitude: Number(values.get("latitude")),
      longitude: Number(values.get("longitude")),
    });
    adminForm.reset();
  } catch (error) {
    adminFeedback.textContent = error.message;
    button.disabled = false;
    return;
  }
  try {
    renderDestinations(await getJson("/api/admin/destinations"));
    adminFeedback.textContent = "Destino adicionado.";
  } catch (error) {
    adminFeedback.textContent = `Destino adicionado, mas não foi possível atualizar a lista: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});

function renderPois(pois) {
  if (!pois.length) {
    poiList.textContent = "Ainda não existem pontos de interesse.";
    return;
  }
  poiList.replaceChildren(...pois.map((poi) => {
    const row = document.createElement("div");
    row.className = "favorite-row admin-poi-row";
    const name = document.createElement("span");
    name.textContent = `${poi.nome} · ${poi.destino_nome || poi.destino_id} · ${poi.tipo}`;
    const image = document.createElement("img");
    image.className = "poi-thumbnail";
    image.alt = `Capa de ${poi.nome}`;
    image.referrerPolicy = "no-referrer";
    image.hidden = !poi.capa_url;
    image.addEventListener("error", () => { image.hidden = true; });
    if (poi.capa_url) image.src = poi.capa_url;
    const coverForm = document.createElement("form");
    coverForm.className = "cover-form";
    const label = document.createElement("label");
    label.className = "field";
    label.append(`Capa de ${poi.nome} (JPG, PNG ou WebP até 2 MB)`);
    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = "image/jpeg,image/png,image/webp";
    fileInput.required = true;
    label.append(fileInput);
    const save = document.createElement("button");
    save.type = "submit";
    save.className = "search-button";
    save.textContent = "Guardar capa";
    coverForm.append(label, save);
    coverForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      save.disabled = true;
      remove.disabled = true;
      try {
        const result = await uploadCover(poi.id, fileInput.files[0]);
        image.src = result.capa_url;
        image.hidden = false;
        coverForm.reset();
        adminFeedback.textContent = "Capa guardada.";
      } catch (error) {
        adminFeedback.textContent = error.message;
      } finally {
        save.disabled = false;
        remove.disabled = false;
      }
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "review-delete";
    remove.textContent = "Eliminar";
    remove.setAttribute("aria-label", `Eliminar ${poi.nome}`);
    remove.addEventListener("click", async () => {
      if (!window.confirm(`Queres eliminar ${poi.nome}? A capa, as reviews, os favoritos e o histórico associados serão apagados definitivamente.`)) return;
      remove.disabled = true;
      try {
        await getJson(`/api/admin/pois/${encodeURIComponent(poi.id)}`, { method: "DELETE" });
      } catch (error) {
        if (error.status === 404) {
          row.remove();
          if (!poiList.children.length) poiList.textContent = "Ainda não existem pontos de interesse.";
        } else {
          remove.disabled = false;
        }
        adminFeedback.textContent = error.message;
        return;
      }
      row.remove();
      if (!poiList.children.length) poiList.textContent = "Ainda não existem pontos de interesse.";
      adminFeedback.textContent = "Lugar eliminado.";
    });
    row.append(image, name, remove, coverForm);
    return row;
  }));
}

poiForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = new FormData(poiForm);
  const button = poiForm.querySelector("button");
  button.disabled = true;
  const file = values.get("capa");
  let poi;
  try {
    if (file.size) validateCover(file);
    poi = await sendJson("/api/admin/pois", "POST", {
      destino_id: values.get("destino_id"), nome: values.get("nome"), tipo: values.get("tipo"),
      descricao: values.get("descricao"), latitude: Number(values.get("latitude")),
      longitude: Number(values.get("longitude")),
    });
    poiForm.reset();
  } catch (error) {
    adminFeedback.textContent = error.message;
    button.disabled = false;
    return;
  }
  let message = "Lugar adicionado.";
  if (file.size) {
    try {
      await uploadCover(poi.id, file);
      message = "Lugar adicionado com capa.";
    } catch (error) {
      message = `Lugar adicionado, mas a capa não foi guardada: ${error.message} Podes tentar novamente na lista abaixo.`;
    }
  }
  if (poi.aviso) message += ` ${poi.aviso}`;
  try {
    renderPois(await getJson("/api/admin/pois"));
    adminFeedback.textContent = message;
  } catch (error) {
    adminFeedback.textContent = `${message} Não foi possível atualizar a lista: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});

async function loadAdmin() {
  try {
    const [destinations, pois, types] = await Promise.all([
      getJson("/api/admin/destinations"), getJson("/api/admin/pois"), getJson("/api/poi-types"),
    ]);
    renderDestinations(destinations);
    renderPois(pois);
    renderPoiTypes(poiType, types, "Seleciona um tipo");
    document.querySelector("#admin-content").hidden = false;
  } catch (error) {
    if (error.status === 401) {
      document.querySelector("#admin-login").hidden = false;
    } else {
      adminFeedback.textContent = error.message;
    }
  }
}

loadAdmin();
