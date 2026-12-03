(() => {
  "use strict";

  const form = document.getElementById("kc-form-login");
  const password = document.getElementById("password");
  const toggle = document.getElementById("toggle-password");
  const visibilityStatus = document.getElementById("password-visibility-status");
  const submit = document.getElementById("kc-login");
  const label = submit.querySelector(".button-label");
  const feedback = document.getElementById("form-feedback");

  // Keep Keycloak's locale selector, after the form in both reading and tab order.
  const locale = document.getElementById("login-select-toggle");
  if (locale) {
    const utility = locale.closest(".pf-v5-c-login__main-header-utilities");
    document.querySelector(".login-column").append(locale);
    utility.remove();
  }

  function notifyDesk() {
    form.dispatchEvent(new Event("folio:form-state"));
  }

  function setPasswordVisible(visible, announce = true) {
    password.type = visible ? "text" : "password";
    toggle.firstChild.textContent = visible ? "隐藏" : "显示";
    toggle.setAttribute("aria-pressed", String(visible));
    visibilityStatus.textContent = announce ? (visible ? "密码已显示。" : "密码已隐藏。") : "";
  }

  toggle.addEventListener("click", () => setPasswordVisible(password.type === "password"));

  function clearError() {
    if (feedback.dataset.tone !== "error") return;
    feedback.dataset.tone = "empty";
    feedback.setAttribute("role", "status");
    feedback.replaceChildren();
    for (const input of form.querySelectorAll('[aria-invalid="true"]')) {
      input.setAttribute("aria-invalid", "false");
      input.removeAttribute("aria-describedby");
      input.closest(".field").dataset.invalid = "false";
    }
  }

  function setPending(pending) {
    submit.dataset.state = pending ? "loading" : "idle";
    submit.setAttribute("aria-busy", String(pending));
    submit.setAttribute("aria-disabled", String(pending));
    label.textContent = pending ? "正在登录…" : "登录";
    notifyDesk();
  }

  form.addEventListener("submit", (event) => {
    if (submit.dataset.state === "loading") {
      event.preventDefault();
      return;
    }
    setPasswordVisible(false, false);
    clearError();
    setPending(true);
  });

  form.addEventListener("input", (event) => {
    if (event.target.name === "username" || event.target.name === "password") {
      clearError();
    }
  });

  // A restored page needs a usable form and a masked password.
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
      setPasswordVisible(false, false);
      setPending(false);
    }
  });
})();
