"use strict";

const Modele = (() => {
  const transferts = ["Transfert", "Poussé", "Tiré", "FIFO"];
  const mesures = ["cycle_s", "va_s", "attente_avant_min", "stock_avant"];
  const acteurs = ["fournisseur", "pilotage", "client"];
  function projetVide() {
    return {version: 1, nom: "", fournisseur: "", pilotage: "", client: "", demande_par_jour: null,
      minutes_disponibles_par_jour: null, etapes: [], sortie: {attente_min: null, stock: null, transfert: "Transfert"}, flux_information: []};
  }

  function etapeVide(id) {
    return {id, nom: "", acteur: "", cycle_s: null, va_s: null, attente_avant_min: null, stock_avant: null, transfert: "Transfert"};
  }

  function nombre(value, label) {
    if (value == null || (typeof value === "string" && !value.trim())) return null;
    if (typeof value !== "number" && typeof value !== "string") throw Error(label + " doit être un nombre.");
    const n = typeof value === "number" ? value : Number(value.trim().replace(",", "."));
    if (!Number.isFinite(n) || n < 0) throw Error(label + " doit être un nombre positif ou nul.");
    return n;
  }

  function chaine(value, label) {
    if (value == null) return "";
    if (typeof value !== "string") throw Error(label + " doit contenir du texte.");
    return value.trim();
  }

  function objet(value, label) {
    if (!value || typeof value !== "object" || Array.isArray(value)) throw Error(label + " doit être un objet.");
    return value;
  }

  function transfert(value) {
    if (value == null || value === "") return "Transfert";
    const match = transferts.find(t => t.toLocaleLowerCase("fr") === String(value).trim().toLocaleLowerCase("fr"));
    if (!match) throw Error("Transfert inconnu. Valeurs acceptées : " + transferts.join(", ") + ".");
    return match;
  }

  function charger(data) {
    objet(data, "Le projet");
    if (data.version !== undefined && data.version !== 1) throw Error("Version du format non prise en charge.");
    if (!Array.isArray(data.etapes)) throw Error("Le JSON doit contenir un tableau « etapes ».");
    const p = projetVide();
    for (const k of ["nom", ...acteurs]) p[k] = chaine(data[k], k);
    for (const k of ["demande_par_jour", "minutes_disponibles_par_jour"]) p[k] = nombre(data[k], k);
    const ids = new Set(acteurs);
    const explicites = new Set(data.etapes.map(v => typeof v?.id === "string" ? v.id.trim() : ""));
    p.etapes = data.etapes.map((value, i) => {
      const label = "Étape " + (i + 1);
      objet(value, label);
      let id = chaine(value.id, label + " · id");
      if (!id) {
        let index = i + 1;
        do { id = "etape-" + index++; } while (explicites.has(id) || ids.has(id));
      }
      if (ids.has(id)) throw Error(label + " · identifiant réservé ou dupliqué « " + id + " ».");
      ids.add(id);
      const e = etapeVide(id);
      for (const k of ["nom", "acteur"]) e[k] = chaine(value[k], label + " · " + k);
      for (const k of mesures) e[k] = nombre(value[k], label + " · " + k);
      e.transfert = transfert(value.transfert);
      return e;
    });
    const sortie = data.sortie === undefined ? {} : objet(data.sortie, "sortie");
    p.sortie = {attente_min: nombre(sortie.attente_min, "Attente en sortie"), stock: nombre(sortie.stock, "Stock en sortie"), transfert: transfert(sortie.transfert)};
    const flux = data.flux_information === undefined ? [] : data.flux_information;
    if (!Array.isArray(flux)) throw Error("« flux_information » doit être un tableau.");
    p.flux_information = flux.map((f, i) => {
      objet(f, "Flux " + (i + 1));
      return Object.fromEntries(["de", "vers", "libelle"].map(k => [k, chaine(f[k], "Flux " + (i + 1) + " · " + k)]));
    });
    return p;
  }

  function problemes(p) {
    const erreurs = [];
    if (!p.nom.trim()) erreurs.push("Renseigner le nom du projet.");
    if (!p.etapes.length) erreurs.push("Ajouter au moins une étape.");
    for (const k of ["demande_par_jour", "minutes_disponibles_par_jour"]) {
      if (p[k] !== null && p[k] <= 0) erreurs.push(k === "demande_par_jour" ? "La demande doit être supérieure à zéro." : "Le temps disponible doit être supérieur à zéro.");
    }
    p.etapes.forEach((e, i) => {
      if (!e.nom.trim()) erreurs.push("Nommer l’étape " + (i + 1) + ".");
      if (e.va_s !== null && e.cycle_s !== null && e.va_s > e.cycle_s) erreurs.push("Étape " + (i + 1) + " · la valeur ajoutée dépasse le temps de cycle.");
    });
    const ids = new Set([...p.etapes.map(e => e.id), ...acteurs.filter(a => p[a].trim())]);
    p.flux_information.forEach((f, i) => {
      if (!ids.has(f.de) || !ids.has(f.vers)) erreurs.push("Flux F" + (i + 1) + " · choisir deux extrémités renseignées.");
      else if (f.de === f.vers) erreurs.push("Flux F" + (i + 1) + " · choisir deux extrémités distinctes.");
      if (!f.libelle.trim()) erreurs.push("Nommer le flux F" + (i + 1) + ".");
    });
    return erreurs;
  }

  function total(values) {
    return values.length && values.every(v => v !== null) ? values.reduce((s, v) => s + v, 0) : null;
  }

  function indicateurs(p) {
    const cycle = total(p.etapes.map(e => e.cycle_s));
    const attente = p.etapes.length ? total([...p.etapes.map(e => e.attente_avant_min), p.sortie.attente_min]) : null;
    const va = total(p.etapes.map(e => e.va_s));
    const traversee = cycle !== null && attente !== null ? cycle + 60 * attente : null;
    const takt = p.demande_par_jour > 0 && p.minutes_disponibles_par_jour > 0 ? p.minutes_disponibles_par_jour * 60 / p.demande_par_jour : null;
    return {cycle, attente, va, traversee, takt};
  }

  const format = new Intl.NumberFormat("fr-FR", {maximumFractionDigits: 2});
  function valeur(v, unite = "") {
    if (v === null || !Number.isFinite(v)) return "n.r.";
    return format.format(v) + (unite ? " " + unite : "");
  }

  function duree(s) {
    if (s === null) return "n.r.";
    const centiemes = Math.round(s * 100);
    if (centiemes < 6000) return valeur(centiemes / 100, "s");
    const h = Math.floor(centiemes / 360000), m = Math.floor(centiemes % 360000 / 6000), sec = centiemes % 6000 / 100;
    return [h && h + " h", m && m + " min", sec && valeur(sec, "s")].filter(Boolean).join(" ");
  }

  return {acteurs, mesures, transferts, projetVide, etapeVide, charger, problemes, indicateurs, valeur, duree};
})();
