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
