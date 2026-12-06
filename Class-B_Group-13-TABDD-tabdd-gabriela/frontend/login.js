const authFeedback = document.querySelector("#auth-feedback");
const loginForm = document.querySelector("#login-form");

if (new URLSearchParams(window.location.search).get("registado") === "1") {
  authFeedback.textContent = "Conta criada. Já podes entrar.";
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = new FormData(loginForm);
  try {
    await sendJson("/api/auth/login", "POST", {
      email: values.get("email"), password: values.get("password"),
    });
    loginForm.reset();
    window.location.assign("/");
  } catch (error) {
    authFeedback.textContent = error.message;
  }
});
