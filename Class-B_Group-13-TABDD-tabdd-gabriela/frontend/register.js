const authFeedback = document.querySelector("#auth-feedback");
const registerForm = document.querySelector("#register-form");

registerForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = new FormData(registerForm);
  try {
    await sendJson("/api/auth/register", "POST", {
      nome: values.get("nome"), email: values.get("email"), password: values.get("password"),
      pais_origem: values.get("pais_origem") || null,
    });
    registerForm.reset();
    window.location.assign("/login.html?registado=1");
  } catch (error) {
    authFeedback.textContent = error.message;
  }
});
