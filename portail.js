"use strict";

const Api = {
  async request(url, options = {}) {
    const response = await fetch(url, {...options, headers: {"X-Atelier-Request":"1", ...options.headers}});
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.error || "Échec de la requête.");
      error.status = response.status;
      throw error;
    }
    return data;
  },
  post(url, data = {}) {
    return this.request(url, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)});
  }
};

if (document.querySelector("#workspace")) {
  const get = id => document.getElementById(id);
  const labels = {admin:"Administrateur", analyste:"Analyste", lecteur:"Lecteur", attente:"En attente",
    transcription:"Transcription en cours", brouillon:"À vérifier", valide:"Validée", erreur:"Échec du traitement",
    rapide:"Rapide", equilibree:"Équilibrée", precision:"Haute précision"};
  let connected = false, timer, pending;
  function notice(message) {
    get("message").textContent = message;
    get("message").hidden = !message;
  }
  function signedOut() {
    connected = false;
    clearTimeout(timer);
    get("identity").textContent = "";
    get("projects").replaceChildren();
    get("workspace").hidden = get("logout").hidden = get("settings-open").hidden = true;
    get("settings-pane").hidden = get("register-pane").hidden = true;
    get("login-pane").hidden = false;
    get("login").elements.login.focus();
  }
  function failed(error) {
    if (error.status === 401 && connected) signedOut();
    notice(error.message);
  }
  async function list() {
    clearTimeout(timer);
    try {
      const jobs = await Api.request("/api/jobs");
      if (!connected) return;
      const current = jobs.find(j => j.id === pending);
      if (current?.state === "brouillon") { location.assign("/carte/" + current.id); return; }
      const root = get("projects");
      root.replaceChildren();
      if (!jobs.length) root.textContent = "Aucune cartographie accessible pour le moment.";
      for (const job of jobs) {
        const row = document.createElement("div"), info = document.createElement("div");
        row.className = "project-row";
        const name = document.createElement("strong"), status = document.createElement("small");
        name.textContent = job.name;
        status.textContent = labels[job.state] + " · " + labels[job.quality] + (job.error ? " · " + job.error : "");
        info.append(name, status); row.append(info);
        if (["valide","brouillon"].includes(job.state)) {
          const a = document.createElement("a"); a.href = "/carte/" + job.id; a.textContent = "Ouvrir"; row.append(a);
        } else if (job.state === "erreur") {
          const retry = document.createElement("button"); retry.textContent = "Réessayer"; retry.className = "bordered";
          retry.onclick = async () => {
            try { retry.disabled = true; await Api.post("/api/jobs/" + job.id + "/retry"); pending = job.id; await list(); }
            catch (error) { failed(error); } finally { retry.disabled = false; }
          };
          row.append(retry);
        }
        root.append(row);
      }
    } catch (error) { failed(error); }
    if (connected) { clearTimeout(timer); timer = setTimeout(list, 4000); }
  }
  async function open(user) {
    connected = true;
    get("login-pane").hidden = get("register-pane").hidden = get("settings-pane").hidden = true;
    get("workspace").hidden = get("logout").hidden = get("settings-open").hidden = false;
    get("identity").textContent = user.login + " · " + labels[user.role];
    get("upload-pane").hidden = user.role === "lecteur";
    get("account-pane").hidden = user.role !== "admin";
    await list();
  }
  function handle(id, callback) {
    const form = get(id);
    form.onsubmit = async event => {
      event.preventDefault();
      const submit = form.querySelector("button");
      submit.disabled = true;
      try { notice(""); await callback(new FormData(form)); }
      catch (error) { failed(error); }
      finally { submit.disabled = false; }
    };
  }
  handle("login", async data => {
    const user = await Api.post("/api/login", Object.fromEntries(data));
    get("login").reset(); await open(user);
  });
  handle("upload", async data => {
    const file = data.get("file");
    if (!file.size || file.size > 200 * 1024 * 1024) throw Error("Choisir un fichier entre 1 octet et 200 Mio.");
    notice("Envoi de l’enregistrement…");
    const query = new URLSearchParams({name:file.name, quality:data.get("quality")});
    const job = await Api.request("/api/jobs?" + query, {method:"POST",body:file});
    pending = job.id; get("upload").reset(); notice("Enregistrement reçu. Le brouillon s’ouvrira dès qu’il sera prêt."); await list();
  });
  handle("account", async data => {
    await Api.post("/api/users", Object.fromEntries(data)); get("account").reset(); notice("Compte créé.");
  });
  get("register-open").onclick = () => {
    get("login").reset();
    notice("");
    get("login-pane").hidden = true;
    get("register-pane").hidden = false;
    get("register").elements.login.focus();
  };
  get("login-open").onclick = () => { get("register").reset(); notice(""); signedOut(); };
  handle("register", async data => {
    const {login, password, confirmation} = Object.fromEntries(data);
    if (password !== confirmation) throw Error("Les mots de passe diffèrent.");
    await Api.post("/api/register", {login, password});
    get("register").reset();
    signedOut();
    get("login").elements.login.value = login;
    get("login").elements.password.focus();
    notice("Compte créé. Tu peux te connecter.");
  });
  get("settings-open").onclick = () => {
    notice("");
    get("workspace").hidden = true;
    get("settings-pane").hidden = false;
    get("settings-back").focus();
  };
  get("settings-back").onclick = () => {
    get("password-change").reset();
    get("account").reset();
    notice("");
    get("settings-pane").hidden = true;
    get("workspace").hidden = false;
    get("settings-open").focus();
  };
  handle("password-change", async data => {
    const {current, password, confirmation} = Object.fromEntries(data);
    if (password !== confirmation) throw Error("Les mots de passe diffèrent.");
    await Api.post("/api/password", {current, password});
    get("password-change").reset();
    notice("Mot de passe modifié.");
  });
  get("logout").onclick = async () => {
    try { await Api.post("/api/logout"); location.replace("/"); } catch (error) { failed(error); }
  };
  Api.request("/api/me").then(open).catch(error => { signedOut(); if (error.status !== 401) failed(error); });
}
