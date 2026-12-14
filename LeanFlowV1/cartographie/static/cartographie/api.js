"use strict";

// Appels JSON vers le serveur Django, avec le jeton CSRF de la page.
const Api = {
  async request(url, options = {}) {
    const token = document.querySelector("meta[name=csrf-token]")?.content || "";
    const response = await fetch(url, {credentials: "same-origin", ...options, headers: {"X-CSRFToken": token, ...options.headers}});
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(data.error || "Échec de la requête.");
      error.status = response.status;
      throw error;
    }
    return data;
  },
  post(url, data = {}) {
    return this.request(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)});
  }
};
