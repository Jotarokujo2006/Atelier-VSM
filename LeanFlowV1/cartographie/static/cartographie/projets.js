"use strict";

// Fichier choisi, envoi en cours, confirmation de suppression et suivi de la file de transcription.
(() => {
  const depot = document.getElementById("depot");
  if (depot) {
    const zone = depot.querySelector(".dropzone"), input = zone.querySelector("input"), titre = zone.querySelector(".drop-title");
    const montrer = () => {
      const f = input.files[0];
      titre.textContent = f ? f.name + " · " + (f.size / 1048576).toFixed(1) + " Mo" : titre.dataset.vide;
      zone.classList.toggle("filled", !!f);
    };
    input.addEventListener("change", montrer);
    for (const type of ["dragenter", "dragover"]) zone.addEventListener(type, e => { e.preventDefault(); zone.classList.add("over"); });
    for (const type of ["dragleave", "drop"]) zone.addEventListener(type, () => zone.classList.remove("over"));
    zone.addEventListener("drop", e => { e.preventDefault(); if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; montrer(); } });
    depot.addEventListener("submit", () => {
      const bouton = depot.querySelector("button");
      bouton.disabled = true;
      bouton.textContent = "Envoi de l’enregistrement…";
    });
  }

  for (const form of document.querySelectorAll("form[data-confirm]")) {
    form.addEventListener("submit", e => { if (!confirm(form.dataset.confirm)) e.preventDefault(); });
  }

  const suivi = document.querySelector("[data-suivi]");
  if (suivi) {
    let avant = null;
    const verifier = async () => {
      try {
        const etats = JSON.stringify(await Api.request(suivi.dataset.suivi));
        if (avant !== null && etats !== avant) { location.reload(); return; }
        avant = etats;
      } catch (error) { if (error.status === 401) { location.reload(); return; } }
      setTimeout(verifier, 4000);
    };
    verifier();
  }
})();
