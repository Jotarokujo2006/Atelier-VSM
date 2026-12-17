"use strict";

const Verification = (() => {
  function node(tag, text = "", attrs = {}) {
    const element = document.createElement(tag);
    element.textContent = text;
    for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
    return element;
  }
  function entity(project, target) {
    return target.scope === "projet" ? project : target.scope === "sortie" ? project.sortie
      : project.etapes.find(step => step.id === target.id);
  }
  function value(project, target) {
    if (target.scope === "structure") return project.etapes.map(({id, nom}) => ({id, nom}));
    return entity(project, target)?.[target.champ] ?? null;
  }
  function invalidate(review, project) {
    for (const issue of review.issues || []) {
      if (issue.status !== "pending" && JSON.stringify(value(project, issue.target)) !== JSON.stringify(issue.confirmed_value)) issue.status = "pending";
    }
  }
  function pending(review, project) {
    invalidate(review, project);
    return (review.issues || []).filter(issue => issue.status === "pending");
  }
  function render(root, review, project, options) {
    const remaining = pending(review, project);
    root.replaceChildren();
    root.append(node("h2", remaining.length ? remaining.length + (remaining.length === 1 ? " point à vérifier" : " points à vérifier") : "Vérifications terminées"));

    const absent = remaining.filter(issue => issue.kind === "missing" && [null, ""].includes(value(project, issue.target)));
    if (absent.length) {
      const leave = node("button", absent.length === 1 ? "Laisser le champ vide" : "Laisser les " + absent.length + " champs vides", {type: "button", class: "bordered"});
      leave.onclick = () => {
        for (const issue of absent) { issue.status = "unknown"; issue.confirmed_value = value(project, issue.target); }
        options.changed();
      };
      root.append(leave);
    }
    const audio = options.audio;
    function source(parent, item) {
      const box = node("blockquote", item.quote || "Aucune mesure établie dans la transcription.");
      if (item.quote) {
        const label = Number.isFinite(item.start) ? Number(item.start).toFixed(1) + " s" : "Source";
        if (audio) {
          const listen = node("button", "Écouter à " + label, {type: "button", class: "bordered"});
          listen.onclick = () => {
            audio.currentTime = Math.max(0, item.start - 1);
            audio.play().catch(() => options.notice("Lecture audio indisponible."));
          };
          box.append(listen);
        } else box.append(node("small", " — " + label));
      }
      parent.append(box);
    }
    for (const issue of review.issues || []) {
      const card = node("details", "", {class: "review-card"});
      card.open = issue === remaining[0];
      card.append(node("summary", issue.label + " — " + ({pending: "à vérifier", resolved: "confirmé", unknown: "laissé non renseigné"}[issue.status] || "à vérifier")));
      const structure = issue.target.scope === "structure";
      card.append(node("p", issue.kind === "conflict" ? "Valeurs contradictoires dans les sources."
        : structure ? "Structure du parcours à vérifier dans les données."
        : "Donnée non établie dans la transcription."));
      const target = entity(project, issue.target);
      function decide(status, selected) {
        if (!structure && target) target[issue.target.champ] = selected;
        issue.status = status;
        issue.confirmed_value = value(project, issue.target);
        options.changed();
      }
      const offered = new Set();
      for (const item of issue.sources || []) {
        source(card, item);
        if (!structure && target && item.value !== null && !offered.has(JSON.stringify(item.value)) && ["actuel", "incertain", "conflit"].includes(item.status)) {
          offered.add(JSON.stringify(item.value));
          const choose = node("button", "Retenir " + item.value, {type: "button", class: "bordered"});
          choose.onclick = () => decide("resolved", item.value);
          card.append(choose);
        }
      }
      if (!structure && target) {
        const field = issue.target.champ;
        const numeric = ["cycle_s", "va_s", "stock_avant", "attente_avant_min", "stock", "attente_min", "demande_par_jour", "minutes_disponibles_par_jour"].includes(field);
        const label = node("label", "Valeur vérifiée", {class: "field"});
        let input;
        if (field === "transfert") {
          input = node("select");
          for (const mode of ["Transfert", "Poussé", "Tiré", "FIFO"]) input.append(node("option", mode, {value: mode}));
        } else input = node("input", "", {type: numeric ? "number" : "text", ...(numeric ? {min: "0", step: "any"} : {})});
        input.value = target[field] ?? "";
        label.append(input);
        card.append(label);
        const confirm = node("button", "Confirmer cette valeur", {type: "button", class: "bordered"});
        confirm.onclick = () => {
          if (!input.value.trim() || input.value === "Transfert" || numeric && (!input.checkValidity() || !Number.isFinite(Number(input.value)))) {
            options.notice("Valeur invalide. Une valeur absente peut rester non renseignée.");
            return;
          }
          decide("resolved", numeric ? Number(input.value) : input.value.trim());
        };
        card.append(confirm);
      }
      const unknown = node("button", structure ? "Confirmer" : "Laisser non renseigné", {type: "button", class: "bordered"});
      unknown.onclick = () => decide(structure ? "resolved" : "unknown",
        issue.target.champ === "transfert" ? "Transfert" : ["acteur", "fournisseur", "client", "pilotage"].includes(issue.target.champ) ? "" : null);
      card.append(unknown);
      root.append(card);
    }
    const proofs = node("details", "", {class: "review-card"});
    proofs.append(node("summary", "Propositions et sources (" + (review.evidence || []).length + " champs)"));
    for (const entry of review.evidence || []) {
      const owner = entity(project, entry.target);
      const labels = {cycle_s: "Cycle (s)", va_s: "Valeur ajoutée (s)", stock_avant: "Stock avant", attente_avant_min: "Attente avant (min)",
        acteur: "Responsable", transfert: "Transfert en amont", stock: "Stock en sortie", attente_min: "Attente en sortie (min)",
        fournisseur: "Fournisseur", client: "Client", pilotage: "Pilotage", demande_par_jour: "Demande quotidienne", minutes_disponibles_par_jour: "Temps net disponible (min/jour)"};
      const title = (owner?.nom ? owner.nom + " — " : "") + (labels[entry.target.champ] || "Proposition");
      proofs.append(node("h3", title));
      for (const item of entry.sources || []) source(proofs, item);
    }
    root.append(proofs);
    if (review.history?.length) {
      const history = node("details", "", {class: "review-card"});
      history.append(node("summary", "Historique des vérifications"));
      for (const decision of review.history) {
        const label = review.issues.find(i => i.id === decision.id)?.label || "Vérification";
        const text = decision.status === "unknown" ? "laissé non renseigné" : decision.status === "pending" ? "à vérifier" : "confirmé";
        history.append(node("p", label + " — " + text + " — " + new Date(decision.at * 1000).toLocaleString("fr-FR")));
      }
      root.append(history);
    }
  }
  return {render, pending, invalidate};
})();
