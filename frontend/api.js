async function getJson(path, options = {}) {
  const response = await fetch(path, options);
  const payload = await response.json();
  if (response.ok === false) {
    const error = new Error(typeof payload.detail === "string" ? payload.detail : "Verifica os dados introduzidos.");
    error.status = response.status;
    throw error;
  }
  return payload;
}

function sendJson(path, method, data) {
  return getJson(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}

function renderPoiTypes(select, types, placeholder, selected = select.value) {
  const options = [placeholder, ...types].map((type, index) => {
    const option = document.createElement("option");
    option.value = index === 0 ? "" : type;
    option.textContent = index === 0 ? type : type.charAt(0).toUpperCase() + type.slice(1);
    return option;
  });
  select.replaceChildren(...options);
  select.value = types.includes(selected) ? selected : "";
}
