"use strict";

const Modele = (() => {
  const transferts = ["Transfert", "Poussé", "Tiré", "FIFO"];
  const mesures = ["cycle_s", "va_s", "attente_avant_min", "stock_avant"];
  const colonnes = ["nom", "acteur", ...mesures, "transfert"];
  const acteurs = ["fournisseur", "pilotage", "relais", "client"];
  const exemple = {
    version: 1,
    nom: "Assemblage de pompes",
    fournisseur: "Magasin composants",
    pilotage: "Planification atelier",
    client: "Service irrigation",
    demande_par_jour: 80,
    minutes_disponibles_par_jour: 420,
    etapes: [
      {id: "kit", nom: "Préparation du kit", acteur: "Magasinier", cycle_s: 120, va_s: 60, attente_avant_min: 30, stock_avant: 12, transfert: "Transfert"},
      {id: "montage", nom: "Assemblage", acteur: "Monteur", cycle_s: 240, va_s: 210, attente_avant_min: 45, stock_avant: 18, transfert: "Poussé"},
      {id: "controle", nom: "Contrôle final", acteur: "Technicien qualité", cycle_s: 90, va_s: 0, attente_avant_min: 15, stock_avant: 6, transfert: "FIFO"}
    ],
    sortie: {attente_min: 0, stock: 0, transfert: "Transfert"},
    flux_information: [
      {de: "client", vers: "pilotage", libelle: "Commande hebdomadaire"},
      {de: "pilotage", vers: "fournisseur", libelle: "Besoins composants"},
      {de: "pilotage", vers: "montage", libelle: "Ordre de fabrication"}
    ]
  };

  function projetVide() {
    return {version: 1, nom: "", fournisseur: "", pilotage: "", relais: "", client: "", demande_par_jour: null,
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
      if (value.type === "stockage") e.type = "stockage";
      if (value.capacite != null) e.capacite = nombre(value.capacite, "Capacité");
      return e;
    });
    if (data.takt_declare_s != null) p.takt_declare_s = nombre(data.takt_declare_s, "Takt annoncé");
    if (data.liaisons != null) {
      if (!Array.isArray(data.liaisons)) throw Error("Liste des liaisons physiques invalide.");
      p.liaisons = data.liaisons.map(f => ({de: chaine(f.de,"Origine"), vers: chaine(f.vers,"Destination"), libelle: chaine(f.libelle,"Liaison")}));
    }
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
      if (e.capacite != null && e.stock_avant != null && e.stock_avant > e.capacite) erreurs.push("Étape " + (i+1) + " · le stock dépasse la capacité déclarée.");
      if (!e.nom.trim()) erreurs.push("Nommer l’étape " + (i + 1) + ".");
      if (e.va_s !== null && e.cycle_s !== null && e.va_s > e.cycle_s) erreurs.push("Étape " + (i + 1) + " · la valeur ajoutée dépasse le temps de cycle.");
    });
    if (p.liaisons) {
      const ids = new Set(p.etapes.map(s=>s.id));
      const edges = new Set();
      for (const {de,vers} of p.liaisons) {
        const key = JSON.stringify([de,vers]);
        if (de===vers || !ids.has(de) || !ids.has(vers) || edges.has(key)) erreurs.push("Liaison physique en double ou invalide.");
        edges.add(key);
      }
      if (ids.size>1 && !p.liaisons.length) erreurs.push("Relier les étapes ou revenir au mode séquentiel.");
    }
    const ids = new Set([...p.etapes.map(e => e.id), ...acteurs.filter(a => p[a]?.trim())]);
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
    const ops = p.etapes.filter(e=>e.type !== "stockage");
    const cycle = total(ops.map(e => e.cycle_s));
    const attente = p.etapes.length ? total([...p.etapes.map(e => e.attente_avant_min), p.sortie.attente_min]) : null;
    const va = total(ops.map(e => e.va_s));
    const traversee = cycle !== null && attente !== null ? cycle + 60 * attente : null;
    const takt = p.demande_par_jour > 0 && p.minutes_disponibles_par_jour > 0 ? p.minutes_disponibles_par_jour * 60 / p.demande_par_jour : null;
    if (p.liaisons) return {cycle:null, attente:null, va:null, traversee:null, takt};
    return {cycle, attente, va, traversee, takt};
  }

  function analyse(p) {
    const {takt,va,traversee}=indicateurs(p);
    const result=[];
    const add=(titre,texte,alerte=false)=>result.push({titre,texte,alerte});
    const ops=p.etapes.filter(s=>s.type!=="stockage");
    const timed=ops.filter(s=>s.cycle_s!=null);
    if (p.liaisons) {
      add("Parcours personnalisé","Cumuls suspendus tant que les fréquences de passage ne sont pas connues.");
      const linked=new Set(p.liaisons.flatMap(f=>[f.de,f.vers]));
      const isolated=p.etapes.filter(s=>!linked.has(s.id));
      if (p.etapes.length>1 && isolated.length) add("Étapes sans liaison",isolated.map(s=>s.nom).join(", "),true);
    }
    if (timed.length) {
      const max=Math.max(...timed.map(s=>s.cycle_s));
      add(timed.length===ops.length && !p.liaisons ? "Goulot potentiel" : "Cycle maximal observé",
        timed.filter(s=>s.cycle_s===max).map(s=>s.nom).join(", ")+" · "+valeur(max,"s")+" ("+timed.length+"/"+ops.length+" cycles connus)");
    }
    if (takt!=null && p.takt_declare_s!=null && Math.abs(p.takt_declare_s-takt)>.5)
      add("Takt incohérent","Annoncé "+valeur(p.takt_declare_s,"s")+" · calculé "+valeur(takt,"s"),true);
    if (takt!=null && !p.liaisons) for (const s of timed) {
      if (s.cycle_s>takt) add("Cycle supérieur au takt",s.nom+" · +"+valeur(s.cycle_s-takt,"s")+" par unité. Vérifier la capacité du poste.",true);
    }
    if (traversee>0 && va!=null && ops.every(s=>s.va_s<=s.cycle_s)) {
      add("Temps sans valeur ajoutée",duree(traversee-va)+" · "+(100*(traversee-va)/traversee).toFixed(1)+" % de la traversée");
    }
    const waits=[...p.etapes.map(e=>[e.nom,e.attente_avant_min]),["Livraison",p.sortie.attente_min]].filter(x=>x[1]>0);
    if(waits.length) {
      const [nom,minutes]=waits.sort((a,b)=>b[1]-a[1])[0];
      add("Attente maximale observée",duree(minutes*60)+" avant "+nom+" · examiner la fréquence des transferts.");
    }
    for (const s of p.etapes) if(s.capacite!=null && s.stock_avant!=null && s.stock_avant>=s.capacite && s.stock_avant>0)
      add("Stock à contrôler",s.nom+" · "+s.stock_avant+" unités pour "+s.capacite+" places.",true);
    if(!timed.length) add("Temps de cycle absents","Identification du goulot impossible.");
    if(takt==null) add("Takt indisponible","La demande et le temps disponible par jour sont nécessaires.");
    return result;
  }

  function lireTableau(source) {
    const s = source.replace(/^\uFEFF/, "").trim();
    const ligne = s.split(/\r?\n/, 1)[0];
    const sep = ligne.includes("\t") ? "\t" : ligne.includes(";") ? ";" : ",";
    const lignes = [];
    let ligneEnCours = [], cellule = "", dansGuillemets = false, fermee = false;
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      if (dansGuillemets) {
        if (c !== '"') cellule += c;
        else if (s[i + 1] === '"') { cellule += '"'; i++; }
        else { dansGuillemets = false; fermee = true; }
      } else if (c === sep || c === "\n" || c === "\r") {
        ligneEnCours.push(cellule.trim());
        cellule = ""; fermee = false;
        if (c !== sep) {
          if (c === "\r" && s[i + 1] === "\n") i++;
          if (ligneEnCours.some(Boolean)) lignes.push(ligneEnCours);
          ligneEnCours = [];
        }
      } else if (c === '"' && !cellule && !fermee) dansGuillemets = true;
      else if (c === '"' || (fermee && c.trim())) throw Error("Guillemets incorrects dans le tableau.");
      else cellule += c;
    }
    if (dansGuillemets) throw Error("Une cellule entre guillemets n’est pas fermée.");
    ligneEnCours.push(cellule.trim());
    if (ligneEnCours.some(Boolean)) lignes.push(ligneEnCours);
    const entetes = (lignes.shift() || []).map(k => k.toLowerCase().trim());
    if (!entetes.includes("nom")) throw Error("Le tableau doit inclure la colonne « nom ». Le modèle CSV donne les en-têtes acceptés.");
    if (new Set(entetes).size !== entetes.length) throw Error("Une colonne apparaît plusieurs fois.");
    for (const k of entetes) if (!["id", ...colonnes].includes(k)) throw Error("Colonne inconnue « " + k + " ». Vérifier les en-têtes du modèle CSV.");
    if (!lignes.length) throw Error("Le tableau ne contient aucune étape.");
    const etapes = lignes.map((row, i) => {
      if (row.length !== entetes.length) throw Error("Ligne " + (i + 2) + " · nombre de colonnes incorrect.");
      return Object.fromEntries(entetes.map((k, j) => [k, row[j]]));
    });
    return charger({etapes});
  }

  function lire(source) {
    const s = source.replace(/^\uFEFF/, "").trim();
    if (!s) throw Error("Coller des données ou sélectionner un fichier.");
    if (!s.startsWith("{") && !s.startsWith("[")) return lireTableau(s);
    let doc;
    try { doc = JSON.parse(s); } catch (e) { throw Error("JSON invalide · " + e.message); }
    return charger(doc);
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

  return {exemple, acteurs, mesures, transferts, projetVide, etapeVide, charger, problemes, indicateurs, analyse, lire, valeur, duree};
})();
