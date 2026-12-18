"use strict";

(() => {
  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  const icons = {
    plus: "M12 5v14M5 12h14", import: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5", save: "M4 4h13l3 3v13H4zM8 4v6h8V4M8 20v-6h8v6",
    check: "m5 12 4 4L19 6", map: "M3 4h7v5H3zM14 15h7v5h-7zM10 6h7v9M6 9v9h8",
    table: "M3 4h18v16H3zM3 9h18M9 9v11M3 14h18", download: "M12 3v12m-5-5 5 5 5-5M4 17v4h16v-4",
    print: "M7 8V3h10v5M7 17H3V9h18v8h-4M7 14h10v7H7z", time: "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM12 7v5l3 2",
    wait: "M6 3h12M6 21h12M7 3c0 6 3 6 5 9-2 3-5 3-5 9m10-18c0 6-3 6-5 9 2 3 5 3 5 9",
    va: "m3 13 5 4 11-11M15 6h4v4", takt: "M2 13h5l3-8 4 14 3-9 2 3h3",
    up: "M12 19V5m-6 6 6-6 6 6", down: "M12 5v14m-6-6 6 6 6-6",
    trash: "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"
  };
  function el(tag, attrs = {}, value = "") {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) if (v !== undefined) node.setAttribute(k, v);
    if (value !== "") node.textContent = value;
    return node;
  }
  function icone(key) {
    const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"), path = document.createElementNS(ns, "path");
    for (const [k, v] of Object.entries({viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 1.65, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"})) svg.setAttribute(k, v);
    path.setAttribute("d", icons[key]); svg.append(path);
    return svg;
  }
  for (const place of $$("[data-icon]")) place.append(icone(place.dataset.icon));
  function button(label, action, classe = "", icon = "") {
    const b = el("button", {"data-action": action, class: classe, type: "button"});
    if (icon) b.append(icone(icon));
    b.append(document.createTextNode(label));
    return b;
  }
  function iconButton(label, action, icon, disabled = false) {
    const b = button("", action, action.includes("supprimer") ? "danger bordered" : "bordered", icon);
    b.title = label; b.setAttribute("aria-label", label); b.disabled = disabled; return b;
  }

  let p = Modele.charger(Modele.exemple);
  let selection = p.etapes[0].id, vue = "carte", onglet = "etapes";
  let valide = false, modifie = false, demo = true, erreursVisibles = false;
  let zoom = 1, timer = 0;
  const jobId = location.pathname.match(/^\/carte\/([a-f0-9]{32})$/)?.[1];
  let editable = true, revision = 0;
  let review = {issues: [], evidence: []}, reviewAudio = null, corrections = [];
  function showReview() {
    if (!jobId || !editable) return;
    $("#review-panel").hidden = false;
    Verification.render($("#review-items"), review, p, {audio: reviewAudio, notice: annonce, corrections,
      changed: () => { signaler(); rafraichir(); }});
  }
  const sourceLabels = {
    nom: "Opération", relais: "Service intermédiaire",
    cycle_s: "Cycle", va_s: "Valeur ajoutée", stock_avant: "Stock avant", attente_avant_min: "Attente avant",
    acteur: "Responsable", transfert: "Transfert", fournisseur: "Fournisseur", client: "Client", pilotage: "Pilotage",
    demande_par_jour: "Demande quotidienne", minutes_disponibles_par_jour: "Temps disponible",
    stock: "Stock en sortie", attente_min: "Attente en sortie"
  };
  const plural = (n, un, plusieurs) => n + " " + (n === 1 ? un : plusieurs);
  function updateSummary() {
    if (!jobId || !editable) return;
    const steps = p.liaisons
      ? plural(p.etapes.length, "étape", "étapes") + " · " + plural(p.liaisons.length,"liaison physique","liaisons physiques")
      : p.etapes.map(e => e.nom).filter(Boolean).join(" → ");
    const approximate = p.flux_information.filter(f => f.libelle.startsWith("Approximatif")).length;
    const pending = Verification.pending(review, p).length;
    $("#analysis-summary-text").textContent = [steps || "Aucune étape renseignée",
      p.demande_par_jour == null ? "" : "Demande de " + p.demande_par_jour + " unités/jour",
      p.minutes_disponibles_par_jour == null ? "" : p.minutes_disponibles_par_jour + " min disponibles par jour",
      p.flux_information.length + " flux d’information" + (approximate ? " dont " + plural(approximate, "approximatif", "approximatifs") : ""),
      plural(pending, "point à vérifier", "points à vérifier")].filter(Boolean).join(" · ");
    $("#analysis-summary").hidden = false;
  }
  function showSources(type, id, field) {
    const flow = type === "flux" ? p.flux_information[Number(id)] : null;
    const entity = type === "etape" ? p.etapes.find(e => e.id === id) : type === "sortie" ? p.sortie : p;
    const name = flow ? "Flux F" + (Number(id) + 1) : type === "etape" ? entity?.nom : sourceLabels[field || id];
    const dialog = $("#source-dialog"), quotes = $("#source-quotes");
    $("#source-title").textContent = name || "Justificatifs";
    $("#source-value").textContent = flow?.libelle || (field && entity?.[field] != null ? String(entity[field]) : "");
    quotes.replaceChildren();
    const entries = (review.evidence || []).filter(({target: t}) => {
      if (type === "flux") return flow && t.scope === "flux" && t.flow &&
        ["de", "vers", "libelle"].every(key => t.flow[key] === flow[key]);
      return t.scope === type && (type !== "etape" || t.id === id) &&
        (!(field || type === "projet") || t.champ === (field || id));
    });
    for (const entry of entries) {
      const current = flow ? flow.libelle : entity?.[entry.target.champ];
      for (const source of entry.sources || []) {
        if (!source.quote) continue;
        const caption = [sourceLabels[entry.target.champ], source.start != null ? Number(source.start).toFixed(1) + " s" : "",
          source.value != null && source.value !== current ? "Valeur extraite différente de la valeur affichée" : "",
          {historique: "Ancienne mesure", cible: "Objectif", incertain: "À vérifier", conflit: "En conflit"}[source.status]]
          .filter(Boolean).join(" · ");
        quotes.append(el("p", {class: "hint"}, caption), el("blockquote", {}, source.quote));
      }
    }
    if (!quotes.childElementCount) quotes.append(el("p", {}, "Aucune citation associée à cette donnée. Consulte la transcription pour la vérifier."));
    $("#source-edit").onclick = () => {
      dialog.close();
      if (type === "sortie") { vue = "donnees"; onglet = "projet"; afficher(); }
      else ouvrirEditeur(type, id);
    };
    dialog.showModal();
  }
  $("#source-transcript").onclick = () => {
    $("#source-dialog").close();
    const evidence = $("#evidence");
    evidence.open = true;
    evidence.scrollIntoView({block: "start"});
    evidence.querySelector("summary").focus();
  };
  async function persist(approved) {
    if (!jobId) return true;
    const panel = $(".page"), bar = $(".appbar");
    panel.inert = bar.inert = true;
    try {
      Verification.invalidate(review, p);
      const decisions = (review.issues || []).map(({id, status}) => ({id, status}));
      const result = await Api.post("/api/jobs/" + jobId, {revision, approved, project:p, decisions});
      revision = result.revision;
      review = result.verification || review;
      corrections = result.corrections || [];
      showReview();
      modifie = false;
      return true;
    } catch (error) {
      annonce(error.message);
      return false;
    } finally {
      panel.inert = bar.inert = false;
    }
  }
  const notes = $("#notice"), editeur = $("#editor");
  function annonce(message) {
    notes.textContent = message;
    notes.hidden = !message;
    clearTimeout(timer);
    if (message) timer = setTimeout(() => { notes.hidden = true; }, 6500);
  }
  function signaler() {
    updateSummary();
    modifie = true; valide = false; $("#print-area").replaceChildren();
    Verification.invalidate(review, p);
    showReview();
  }
  function titre() { return p.nom.trim() || "Projet sans titre"; }
  function erreurs() {
    const section = $("#issues");
    const liste = erreursVisibles ? Modele.problemes(p) : [];
    section.replaceChildren(); section.hidden = !liste.length;
    if (!liste.length) return;
    section.append(el("strong", {}, "À corriger avant validation"));
    const ul = el("ul"); liste.forEach(s => ul.append(el("li", {}, s)));
    section.append(ul, button("Ouvrir les données", "corriger"));
  }
  function entete() {
    $("#project-name").textContent = titre();
    document.title = titre() + " · Atelier VSM";
    $("#demo-label").hidden = !demo;

    $("#project-meta").textContent = plural(p.etapes.length, "étape", "étapes") + "   ·   " + plural(p.flux_information.length, "flux d’information", "flux d’information");
    $("#state").textContent = valide ? "Validée" : "À valider";
    $("#state").classList.toggle("ok", valide);
    $("[data-action=valider]").disabled = valide;
    const i = Modele.indicateurs(p), stats = $("#stats");
    const lean = $("#lean-results");
    lean.replaceChildren(el("small", {class:"hint"}, valide ? "Carte validée" : "Calcul provisoire sur les mesures renseignées"));
    for (const item of Modele.analyse(p)) {
      const line=el("div",{class:item.alerte ? "lean-line alert" : "lean-line"});
      line.append(el("strong",{},item.titre),el("span",{},item.texte));
      lean.append(line);
    }
    stats.replaceChildren();
    const liste = [
      ["time", "Temps de traversée", Modele.duree(i.traversee), "Cycles + attentes déclarées"],
      ["wait", "Temps d’attente", Modele.duree(i.attente === null ? null : 60 * i.attente), "Attentes en amont et en sortie"],
      ["va", "Temps à valeur ajoutée", Modele.duree(i.va), "Somme des durées déclarées"],
      ["takt", "Takt time", Modele.valeur(i.takt, "s/u."), "Temps disponible / demande"]
    ];
    for (const [icon, label, valeur, aide] of liste) {
      const card = el("div", {class: "dashboard-stat"}), name = el("div");
      const badge = el("span", {class: "stat-icon" + (icon === "wait" ? " amber" : icon === "va" ? " green" : "")});
      badge.append(icone(icon));
      name.append(document.createTextNode(label), badge);
      card.append(name, el("strong", {}, valeur), el("small", {}, aide));
      stats.append(card);
    }
    erreurs();
  }
  function taille() {
    const svg = $("#map-scroll svg");
    if (!svg || vue !== "carte") return;
    const w = Number(svg.getAttribute("width"));
    const base = Math.max($("#map-scroll").clientWidth, Math.min(w, Math.max(760, w * .77)));
    svg.style.width = Math.round(base * zoom) + "px";
    $("#zoom-value").textContent = Math.round(zoom * 100) + " %";
    $("[data-action=moins]").disabled = zoom <= .35;
    $("[data-action=plus]").disabled = zoom >= 2.5;
  }
  function carte() {
    $("#map-scroll").replaceChildren(Carte.dessiner(p, {exporter: !editable}));
    taille();
  }
  function afficher(focusKey) {
    $("#map-panel").hidden = vue !== "carte"; $("#tools-map").hidden = vue !== "carte";
    $("#data-panel").hidden = vue !== "donnees";
    for (const b of $$("[data-view]")) b.setAttribute("aria-pressed", b.dataset.view === vue);
    if (vue === "carte") carte();
    else {
      for (const b of $$("[data-tab]")) b.setAttribute("aria-pressed", b.dataset.tab === onglet);
      editer(focusKey);
    }
  }
  function rafraichir() { entete(); afficher(); updateSummary(); }
  function champ(parent, cible, cle, label, options = {}) {
    const wrap = el("label", {class: "field"}, label);
    let input;
    if (options.choices) {
      input = el("select");
      for (const [v, txt] of options.choices) input.append(el("option", {value: v}, txt));
      if (cible[cle] && !options.choices.some(c => c[0] === cible[cle])) input.append(el("option", {value: cible[cle]}, "À vérifier · " + cible[cle]));
    } else {
      input = el("input", {type: options.number ? "number" : "text", placeholder: options.number ? "Non renseigné" : (options.placeholder || "")});
      if (options.number) { input.min = 0; input.step = "any"; input.inputMode = "decimal"; }
    }
    input.dataset.key = cle; input.value = cible[cle] ?? "";
    input.addEventListener(options.choices ? "change" : "input", () => {
      if (options.number && !input.validity.valid) return;
      const value = options.number ? (input.value === "" ? null : input.valueAsNumber) : input.value;
      if (cible[cle] === value) return;
      cible[cle] = value; signaler(); entete();
      if (cle === "type") afficher('[data-key="type"]');
      if (cle === "nom" && onglet === "etapes") {
        const current = editeur.querySelector(".step-list [aria-current=true] .step-name");
        if (current) current.textContent = value || "Étape à nommer";
      }
    });
    if (options.number) input.addEventListener("blur", () => {
      if (!input.validity.valid) {
        input.value = cible[cle] ?? "";
        annonce(label + " · saisie incorrecte. La dernière valeur valide a été conservée.");
      }
    });
    wrap.append(input); parent.append(wrap);
    if (editable && jobId && sourceLabels[cle] && (cle!=="nom" || cible.id)) {
      const same=t=>t.scope===(cible===p?"projet":cible===p.sortie?"sortie":"etape") && (t.id||null)===(cible.id||null) && t.champ===cle;
      const tag=el("small",{class:"proof-state"});
      function status() {
        const val=cible[cle];
        const choice=review.issues?.find(i=>same(i.target));
        const sources=review.evidence?.filter(x=>same(x.target)).flatMap(x=>x.sources)||[];
        const exact=sources.some(s=>s.value===val && s.status==="actuel" && s.quote);
        const empty=val==null || val==="" || val==="Transfert";
        const confirmed=choice?.status==="resolved" && choice.confirmed_value===val;
        const retained=review.retained?.some(t=>same(t) && t.value===val);
        tag.textContent=confirmed?"Vérifié":choice?.kind==="conflict" && empty?"Contradiction":empty?"Non renseigné":retained?"Correction conservée":exact?"Source identifiée":sources.length?"À vérifier":"Saisie sans citation";
        tag.dataset.level=confirmed||exact&&!retained?"ok":empty?"missing":"check";
      }
      wrap.append(tag); status();
      input.addEventListener(options.choices?"change":"input",status);
    }
    if (jobId && editable && sourceLabels[cle] && (cle !== "nom" || cible !== p)) {
      const type = cible === p ? "projet" : cible === p.sortie ? "sortie" : cible.id ? "etape" : "";
      if (type) {
        const source = el("button", {type: "button", class: "source-link", "aria-label": "Justificatif · " + label}, "Justificatif");
        source.onclick = () => showSources(type, type === "etape" ? cible.id : cle, cle);
        const group = el("div", {class: "field"}); wrap.replaceWith(group); group.append(wrap, source);
      }
    }
    return input;
  }
  function champs(parent, classe = "") { const div = el("div", {class: "fields " + classe}); parent.append(div); return div; }
  function section(parent, label) {
    const s = el("section", {class: "form-section"});
    s.append(el("h3", {}, label)); parent.append(s); return s;
  }
  const transferts = {choices: Modele.transferts.map(t => [t, t])};
  const num = {number: true};
  function deplacerEtape(i, j) {
    if (!editable || i === j || !p.etapes[i] || !p.etapes[j]) return;
    const [etape] = p.etapes.splice(i, 1);
    p.etapes.splice(j, 0, etape);
    selection = etape.id;
    signaler();
    rafraichir();
  }

  function ajouterPoignee(b, i) {
    const grip = el("span", {class: "step-grip", title: "Glisser pour déplacer", "aria-hidden": "true"}, "⠿");
    b.prepend(grip);
    grip.addEventListener("click", e => e.stopPropagation());
    grip.onpointerdown = start => {
      if (!start.isPrimary || start.button !== 0) return;
      start.preventDefault();
      const rows = [...b.parentElement.querySelectorAll("[data-step]")];
      const id = start.pointerId;
      grip.setPointerCapture(id);
      const offset = start.clientY - b.getBoundingClientRect().top;
      let target = i;
      b.classList.add("dragging");
      function move(e) {
        if (e.pointerId !== id) return;
        b.style.transform = "";
        const rect = b.getBoundingClientRect();
        b.style.transform = "translateY(" + (e.clientY - rect.top - offset) + "px)";
        target = rows.filter(row => {
          if (row === b) return false;
          const r = row.getBoundingClientRect();
          return e.clientY > r.top + r.height / 2;
        }).length;
        rows.forEach((row, k) => {
          row.classList.toggle("drop-before", k === target && target < i);
          row.classList.toggle("drop-after", k === target && target > i);
        });
      }
      function cancel() {
        grip.onpointermove = grip.onpointerup = grip.onlostpointercapture = null;
        document.removeEventListener("keydown", escape);
        if (grip.hasPointerCapture(id)) grip.releasePointerCapture(id);
        b.style.transform = "";
        rows.forEach(row => row.classList.remove("dragging", "drop-before", "drop-after"));
      }
      function escape(e) { if (e.key === "Escape") cancel(); }
      document.addEventListener("keydown", escape);
      grip.onpointermove = move;
      grip.onlostpointercapture = cancel;
      grip.onpointerup = e => {
        if (e.pointerId !== id) return;
        move(e);
        const bounds = b.parentElement.getBoundingClientRect();
        cancel();
        if (e.clientX >= bounds.left && e.clientX <= bounds.right &&
            e.clientY >= bounds.top && e.clientY <= bounds.bottom) deplacerEtape(i, target);
      };
    };
  }

  function editerEtapes() {
    const bloc = el("div", {class: "edit-layout"}), liste = el("div", {class: "step-list"}), form = el("div");
    bloc.append(liste, form); editeur.append(bloc);
    p.etapes.forEach((e, i) => {
      const b = el("button", {"data-step": e.id, "aria-current": e.id === selection});
      b.append(el("span", {class: "index"}, String(i + 1).padStart(2, "0")), el("span", {class: "step-name"}, e.nom || "Étape à nommer")); liste.append(b);
    });
    if (editable && p.etapes.length > 1) liste.querySelectorAll("[data-step]").forEach(ajouterPoignee);
    liste.append(button("Ajouter une étape", "ajouter-etape", "bordered", "plus"));
    const i = p.etapes.findIndex(e => e.id === selection);
    if (i < 0) { form.append(el("p", {class: "empty"}, "Ajoute la première étape du processus.")); return; }
    const e = p.etapes[i], head = el("div", {class: "editor-head"}), actions = el("div", {class: "actions"});
    actions.append(iconButton("Déplacer vers le début", "monter", "up", i === 0), iconButton("Déplacer vers la fin", "descendre", "down", i === p.etapes.length - 1), iconButton("Supprimer l’étape", "supprimer-etape", "trash"));
    head.append(el("h3", {}, "Étape " + (i + 1)), actions); form.append(head);
    const infos = champs(form, "two");
    champ(infos, e, "nom", "Nom de l’étape"); champ(infos, e, "acteur", "Acteur responsable");
    champ(infos,e,"type","Nature",{choices:[["","Opération"],["stockage","Stockage"]]});
    champ(infos,e,"capacite","Capacité du stock amont (unités)",num);
    if (e.type !== "stockage" || e.cycle_s != null || e.va_s != null) {
      const durations = champs(form, "two"); durations.style.marginTop = "13px";
      champ(durations, e, "cycle_s", "Temps de cycle (s / unité)", num); champ(durations, e, "va_s", "Dont valeur ajoutée (s / unité)", num);
    }
    if (e.type === "stockage") {
      form.append(el("p", {class:"hint"}, "Les temps de cycle et de valeur ajoutée sont exclus des calculs pour un stockage."));
    }
    const entree = section(form, "Avant cette étape"); entree.style.marginTop = "21px";
    const box = champs(entree);
    champ(box, e, "attente_avant_min", "Attente (min)", num); champ(box, e, "stock_avant", "Stock (unités)", num); champ(box, e, "transfert", "Mode de transfert", transferts);
    form.append(el("p", {class: "hint"}, "Case vide : non renseigné. Zéro : absence observée. Stock et attente associés à l’entrée de l’étape."));
  }
  function editerProjet() {
    const general = champs(section(editeur, "Identification du projet"), "two");
    champ(general, p, "nom", "Nom du projet"); champ(general, p, "pilotage", "Pilotage / planification");
    champ(general, p, "fournisseur", "Fournisseur"); champ(general, p, "client", "Client");
    champ(general, p, "relais", "Service intermédiaire");
    const rythme = champs(section(editeur, "Rythme de la demande"), "two");
    champ(rythme, p, "minutes_disponibles_par_jour", "Temps net disponible (min / jour)", num); champ(rythme, p, "demande_par_jour", "Demande client (unités / jour)", num);
    champ(rythme,p,"takt_declare_s","Takt annoncé (s / unité)",num);
    const out = champs(section(editeur, "Après la dernière étape"));
    champ(out, p.sortie, "attente_min", "Attente avant livraison (min)", num); champ(out, p.sortie, "stock", "Stock de sortie (unités)", num); champ(out, p.sortie, "transfert", "Mode de transfert", transferts);
  }
  function editerFlux() {
    const head = el("div", {class: "editor-head"});
    head.append(el("h3", {}, "Flux d’information"), button("Ajouter un flux", "ajouter-flux", "bordered", "plus")); editeur.append(head);
    const noms = {fournisseur: "Fournisseur", pilotage: "Pilotage", relais: "Service intermédiaire", client: "Client"};
    const options = [["", "Choisir…"], ...Modele.acteurs.filter(k => p[k].trim()).map(k => [k, noms[k] + " · " + p[k]]), ...p.etapes.map((e, i) => [e.id, (i + 1) + " · " + (e.nom || "Étape à nommer")])];
    p.flux_information.forEach((f, i) => {
      const row = el("div", {class: "flow-row", "data-row": i});
      row.append(el("strong", {class: "flow-id"}, "F" + (i + 1)));
      champ(row, f, "de", "Émetteur", {choices: options}); champ(row, f, "vers", "Destinataire", {choices: options}); champ(row, f, "libelle", "Information transmise");
      if (jobId && editable) {
        const source = el("button", {type: "button", class: "source-link"}, "Justificatif F" + (i + 1));
        source.onclick = () => showSources("flux", i);
        row.append(source);
      }
      const del = iconButton("Supprimer le flux F" + (i + 1), "supprimer-flux", "trash"); del.dataset.row = i; row.append(del); editeur.append(row);
    });
    if (!p.flux_information.length) editeur.append(el("p", {class: "empty"}, "Aucun flux d’information renseigné."));
    editeur.append(el("p", {class: "hint"}, "Les étapes et les acteurs nommés dans « Projet et sortie » peuvent émettre ou recevoir un flux."));
  }
  function editerLiaisons() {
    const custom=Array.isArray(p.liaisons);
    const header=el("div",{class:"editor-head"});
    const toggle=el("button",{type:"button",class:"bordered"},custom?"Revenir au parcours linéaire":"Modifier les liaisons");
    header.append(el("h3",{},custom?"Parcours personnalisé":"Parcours linéaire"),toggle);
    editeur.append(header,el("p",{class:"hint"},custom?
      "Les flèches suivent les liaisons définies ici. Déplacer une étape change sa position à l’écran. Les temps cumulés sont suspendus.":
      "Les flèches suivent l’ordre des étapes. Les liaisons personnalisées permettent les retours, les branches et les parcours parallèles."));
    toggle.onclick=async()=>{
      if(custom){
        if(!await confirmer("Rétablir l’ordre des étapes ?","Les liaisons personnalisées seront retirées.","Rétablir"))return;
        delete p.liaisons;
      }else p.liaisons=p.etapes.slice(1).map((s,i)=>({de:p.etapes[i].id,vers:s.id,libelle:""}));
      signaler(); rafraichir();
    };
    if(!custom)return;
    const options=[["","Choisir…"],...p.etapes.map((s,i)=>[s.id,(i+1)+" · "+s.nom])];
    p.liaisons.forEach((f,i)=>{
      const row=el("div",{class:"flow-row"});
      row.append(el("strong",{class:"flow-id"},"L"+(i+1)));
      champ(row,f,"de","Origine",{choices:options}); champ(row,f,"vers","Destination",{choices:options});
      champ(row,f,"libelle","Condition ou motif");
      const remove=iconButton("Retirer la liaison "+(i+1),"retirer-liaison","trash");
      remove.onclick=()=>{p.liaisons.splice(i,1); signaler(); rafraichir();};
      row.append(remove); editeur.append(row);
    });
    const add=el("button",{type:"button",class:"bordered"},"+ Ajouter une liaison");
    add.onclick=()=>{p.liaisons.push({de:"",vers:"",libelle:""}); signaler(); rafraichir();};
    editeur.append(add);
  }
  function editer(focusKey) {
    editeur.replaceChildren();
    ({etapes: editerEtapes, projet: editerProjet, flux: editerFlux, liaisons:editerLiaisons})[onglet]();
    if (focusKey) editeur.querySelector(focusKey)?.focus();
  }
  function confirmer(titre, phrase, ok) {
    const d = $("#confirm-dialog"); $("#confirm-title").textContent = titre; $("#confirm-message").textContent = phrase; $("#confirm-ok").textContent = ok;
    d.returnValue = ""; d.showModal();
    return new Promise(resolve => d.addEventListener("close", () => resolve(d.returnValue === "ok"), {once: true}));
  }
  function remplacer(projet, mode, sousOnglet = "etapes") {
    p = projet; valide = false; demo = false; erreursVisibles = false; selection = p.etapes[0]?.id || "";
    modifie = false; zoom = 1; vue = mode; onglet = sousOnglet; $("#print-area").replaceChildren(); annonce(""); rafraichir();
  }
  async function autoriserRemplacement() {
    return !modifie || await confirmer("Remplacer le projet ouvert ?", "Les modifications en cours n’ont pas été enregistrées en JSON.", "Remplacer");
  }
  function telecharger(contenu, nom, type) {
    const blob = new Blob([contenu], {type});
    const url = URL.createObjectURL(blob), a = el("a", {href: url, download: nom});
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 60000);
  }
  function basename() {
    return titre().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 100) || "projet-vsm";
  }
  function donneesManquantes() {
    let total = 0;
    for (const e of p.etapes) for (const k of Modele.mesures) if (e[k] === null) total++;
    for (const k of ["attente_min", "stock"]) if (p.sortie[k] === null) total++;
    return total;
  }
  function montrerImport() {
    $("#source").value = ""; $("#import-file").value = ""; $("#file-caption").textContent = "Choisir un fichier JSON, CSV ou TSV"; $("#import-error").textContent = ""; $("#import-dialog").showModal();
  }
  $("#import-file").addEventListener("change", async event => {
    const file = event.target.files[0];
    if (!file) return;
    try {
      const contenu = await file.text();
      if (event.target.files[0] !== file) return;
      $("#source").value = contenu; $("#file-caption").textContent = file.name; $("#import-error").textContent = "";
    } catch { $("#import-error").textContent = "Lecture impossible. Essaie de coller le contenu du fichier."; }
  });
  function ouvrirEditeur(type, id) {
    vue = "donnees";
    if (type === "etape") { selection = id; onglet = "etapes"; afficher('[data-key="nom"]'); }
    else if (type === "projet") { onglet = "projet"; afficher('[data-key="' + id + '"]'); }
    else { onglet = "flux"; afficher('[data-row="' + Number(id) + '"] [data-key="libelle"]'); }
  }
  async function action(nom, cible) {
    const i = p.etapes.findIndex(e => e.id === selection);
    switch (nom) {
      case "nouveau":
        if (await autoriserRemplacement()) { remplacer(Modele.projetVide(), "donnees", "projet"); editeur.querySelector("input").focus(); }
        break;
      case "importer": montrerImport(); break;
      case "lire": {
        try {
          const next = Modele.lire($("#source").value);
          if (!$("#source").value.trimStart().startsWith("{") && !next.nom) next.nom = "Projet importé";
          if (!await autoriserRemplacement()) return;
          $("#import-dialog").close(); remplacer(next, "donnees"); modifie = true;
          annonce("Données importées. Vérifie les étapes, les acteurs et les flux avant de valider la carte.");
        } catch (e) { $("#import-error").textContent = e.message; }
        break;
      }
      case "save":
        telecharger(JSON.stringify(p, null, 2), basename() + ".json", "application/json;charset=utf-8"); if (!jobId) modifie = false; annonce("Projet téléchargé au format JSON."); break;
      case "modele-json":
        telecharger(JSON.stringify(Modele.exemple, null, 2), "exemple-pompes.json", "application/json;charset=utf-8"); break;
      case "modele-csv": {
        const keys = ["id", "nom", "acteur", ...Modele.mesures, "transfert"];
        const rows = [keys.join(";"), ...Modele.exemple.etapes.map(e => keys.map(k => e[k]).join(";"))];
        telecharger("\uFEFF" + rows.join("\r\n"), "exemple-etapes.csv", "text/csv;charset=utf-8"); break;
      }
      case "corriger":
        vue = "donnees";
        onglet = !p.nom.trim() || p.demande_par_jour === 0 || p.minutes_disponibles_par_jour === 0 ? "projet" : "etapes";
        if (onglet === "etapes") {
          const souci = p.etapes.find(e => !e.nom.trim() || (e.va_s !== null && e.cycle_s !== null && e.va_s > e.cycle_s));
          if (souci) selection = souci.id;
          else if (p.etapes.length) onglet = "flux";
        }
        afficher(); break;
      case "valider": {
        if (Verification.pending(review, p).length) {
          showReview(); $("#review-panel").scrollIntoView({block: "start"});
          annonce("Vérifications requises avant validation."); return;
        }
        erreursVisibles = true; erreurs();
        if (Modele.problemes(p).length) { $("#issues").scrollIntoView({block: "nearest"}); return; }
        const n = donneesManquantes();
        if (n && !await confirmer("Valider avec des données manquantes ?", n + " mesure(s) de temps ou de stock restent non renseignées. La carte les indiquera par « n.r. » et seuls les totaux calculables seront affichés.", "Valider la carte")) return;
        if (!await persist(true)) return;
        valide = true; vue = "carte"; rafraichir(); annonce("Carte validée. L’export SVG et l’impression sont disponibles."); break;
      }
      case "export":
        $("#export-status").textContent = valide ? "Le SVG conserve le diagramme vectoriel. Pour un PDF, sélectionne « Enregistrer au format PDF » dans la fenêtre d’impression." : "Valide les données du projet pour exporter la cartographie.";
        for (const b of $$(".export-options button")) b.disabled = !valide;
        $("#export-dialog").showModal(); break;
      case "svg":
        if (valide) { telecharger(new XMLSerializer().serializeToString(Carte.dessiner(p, {exporter: true})), basename() + ".svg", "image/svg+xml;charset=utf-8"); $("#export-dialog").close(); }
        break;
      case "print":
        if (valide) { $("#export-dialog").close(); preparerImpression(); window.print(); }
        break;
      case "moins": zoom = Math.max(.35, zoom - .15); taille(); break;
      case "plus": zoom = Math.min(2.5, zoom + .15); taille(); break;
      case "ajuster": {
        const box = $("#map-scroll"), svg = box.querySelector("svg");
        zoom = 1; taille();
        zoom = box.clientWidth / Number.parseFloat(svg.style.width); taille(); break;
      }
      case "ajouter-etape": {
        let n = p.etapes.length + 1;
        while (p.etapes.some(e => e.id === "etape-" + n)) n++;
        const e = Modele.etapeVide("etape-" + n);
        p.etapes.push(e); selection = e.id; signaler(); entete(); editer('[data-key="nom"]'); break;
      }
      case "monter":
      case "descendre": {
        const j = i + (nom === "monter" ? -1 : 1);
        if (i < 0 || j < 0 || j >= p.etapes.length) break;
        deplacerEtape(i, j); break;
      }
      case "supprimer-etape": {
        if (i < 0) return;
        const nb = p.flux_information.filter(f => f.de === selection || f.vers === selection).length;
        if (!await confirmer("Supprimer cette étape ?", (p.etapes[i].nom || "L’étape") + " sera supprimée" + (nb ? " ainsi que " + nb + " flux d’information associé(s)" : "") + ".", "Supprimer")) return;
        p.flux_information = p.flux_information.filter(f => f.de !== selection && f.vers !== selection);
        if(p.liaisons) p.liaisons=p.liaisons.filter(f=>f.de!==selection && f.vers!==selection);
        p.etapes.splice(i, 1); selection = p.etapes[Math.min(i, p.etapes.length - 1)]?.id || ""; signaler(); rafraichir(); break;
      }
      case "ajouter-flux":
        p.flux_information.push({de: "", vers: "", libelle: ""}); signaler(); entete(); editer('[data-row="' + (p.flux_information.length - 1) + '"] select'); break;
      case "supprimer-flux":
        if (await confirmer("Supprimer ce flux ?", "Le lien F" + (Number(cible.dataset.row) + 1) + " sera retiré de la carte.", "Supprimer")) {
          p.flux_information.splice(Number(cible.dataset.row), 1); signaler(); rafraichir();
        }
        break;
    }
  }
  function preparerImpression() {
    const zone = $("#print-area"); zone.replaceChildren(valide ? Carte.dessiner(p, {exporter: true}) : el("p", {}, "Valide la carte dans Atelier VSM avant de l’imprimer."));
  }
  document.addEventListener("click", event => {
    const t = event.target.closest("button,[data-type]");
    if (!t) return;
    if (!editable && (t.dataset.type || t.dataset.view === "donnees" || t.dataset.tab || t.hasAttribute("data-step"))) return;
    if (t.matches("[data-close]")) { t.closest("dialog").close(); return; }
    if (t.id === "confirm-ok") { $("#confirm-dialog").close("ok"); return; }
    if (t.dataset.view) { vue = t.dataset.view; afficher(); return; }
    if (t.dataset.tab) { onglet = t.dataset.tab; afficher(); return; }
    if (t.hasAttribute("data-step")) { selection = t.dataset.step; editer(); return; }
    if (t.dataset.type) {
      if (jobId) showSources(t.dataset.type, t.dataset.id);
      else ouvrirEditeur(t.dataset.type, t.dataset.id);
      return;
    }
    if (t.dataset.action) action(t.dataset.action, t);
  });
  $("#map-scroll").addEventListener("keydown", e => {
    const g = e.target.closest("[data-type]");
    if (editable && g && ["Enter", " "].includes(e.key)) { e.preventDefault(); if (jobId) showSources(g.dataset.type, g.dataset.id); else ouvrirEditeur(g.dataset.type, g.dataset.id); }
  });
  window.addEventListener("beforeprint", preparerImpression);
  let transcriptDirty=false;
  window.addEventListener("beforeunload", event => { if (modifie || transcriptDirty) { event.preventDefault(); event.returnValue = ""; } });
  function transcriptionEditor() {
    const edit=$("#edit-text"), cancel=$("#cancel-text"), run=$("#extract-text"), rows=$("#text-lines"), state=$("#text-state");
    const endpoint="/api/jobs/"+jobId+"/transcript";
    function mode(active){
      edit.hidden=$("#transcript").hidden=active;
      cancel.hidden=run.hidden=rows.hidden=!active;
    }
    function status(message){state.hidden=false;state.textContent=message;}
    edit.onclick=async()=>{
      edit.disabled=true;
      try{
        const segments=await Api.request(endpoint);
        rows.replaceChildren();
        for(const segment of segments) {
          const label=el("label",{class:"revision-line"},Number(segment.start||0).toFixed(1)+" s · "+(segment.speaker||"Intervenant"));
          const field=el("textarea",{rows:2,maxlength:16000});
          field.value=segment.text;
          field.oninput=()=>{transcriptDirty=true;};
          label.append(field); rows.append(label);
        }
        mode(true);
        status("Nouvelle extraction à partir du texte corrigé. La carte originale reste disponible. Les corrections enregistrées sont reprises si le poste est identifiable.");
      }catch(e){status(e.message);}
      finally{edit.disabled=false;}
    };
    cancel.onclick=()=>{mode(false);rows.replaceChildren();state.hidden=true;transcriptDirty=false;};
    run.onclick=async()=>{
      if(modifie){status("Enregistrer les modifications de la carte avant de relancer l’extraction.");return;}
      const texts=[...rows.querySelectorAll("textarea")].map(f=>f.value);
      run.disabled=cancel.disabled=rows.inert=true;
      try{
        const copy=await Api.post(endpoint,{texts,revision});
        transcriptDirty=false; mode(false); edit.hidden=true;
        const update=async()=>{
          try{
            const result=await Api.request("/api/jobs/"+copy.id);
            if(["valide","brouillon"].includes(result.state)){
              status("Nouvelle extraction disponible · ");
              state.append(el("a",{href:"/carte/"+copy.id},"Ouvrir le brouillon"));
              edit.hidden=false;
            }else if(result.state==="erreur"){
              status("Analyse interrompue. La copie peut être relancée depuis les cartographies.");
              edit.hidden=false;
            }else{status(result.progress_label+" · "+result.progress+" %");setTimeout(update,2500);}
          }catch(e){status(e.message);edit.hidden=false;}
        };
        update();
      }catch(e){status(e.message);}
      finally{run.disabled=cancel.disabled=rows.inert=false;}
    };
  }
  new ResizeObserver(taille).observe($("#map-scroll"));
  async function mountWorkspace() {
    const [response, user] = await Promise.all([fetch("/"), Api.request("/api/me")]);
    if (!response.ok) throw Error("Navigation indisponible");
    const shell = new DOMParser().parseFromString(await response.text(), "text/html");
    const sidebar = shell.querySelector("#sidebar"), topbar = shell.querySelector("#topbar");
    if (!sidebar || !topbar) throw Error("Navigation indisponible");
    document.body.prepend(sidebar);
    $("#workspace-header").replaceWith(topbar);
    installSidebarToggle();
    $("#breadcrumb").textContent = "Cartographies / Éditeur";
    $("#account-name").textContent = $("#identity").textContent = user.login;
    $("#account-role").textContent = {admin:"Administrateur", analyste:"Analyste", lecteur:"Lecteur"}[user.role] || user.role;
    $("#account-avatar").textContent = user.login[0].toUpperCase();
    $("#new-nav").hidden = user.role === "lecteur";
    for (const item of sidebar.querySelectorAll("[data-nav]")) {
      if (item.dataset.nav === "projects") item.setAttribute("aria-current", "page");
      item.onclick = () => location.assign("/#" + item.dataset.nav);
    }
    $("#logout").onclick = async () => {
      if (modifie && !window.confirm("Quitter sans enregistrer les modifications ?")) return;
      try { await Api.post("/api/logout"); modifie = false; location.replace("/"); }
      catch (error) { annonce(error.message); }
    };
    $("#nav-count").hidden = true;
    sidebar.hidden = topbar.hidden = false;
    $("#back-projects").hidden = true;
    const jobs = await Api.request("/api/jobs");
    $("#nav-count").textContent = jobs.length;
    $("#nav-count").hidden = false;
  }
  async function start() {
    if (!jobId) { rafraichir(); return; }
    $(".page").hidden = true;
    $(".appbar nav").inert = true;
    $("#back-projects").hidden = false;
    mountWorkspace().catch(() => { $("#back-projects").hidden = false; });
    for (const name of ["nouveau", "importer"]) $("[data-action=" + name + "]").hidden = true;
    try {
      const job = await Api.request("/api/jobs/" + jobId);
      editable = job.editable; revision = job.revision;
      if (editable) $(".page").classList.add('review-layout');
      review = job.verification || {issues: [], evidence: []};
      corrections = job.corrections || [];
      remplacer(Modele.charger(job.project), job.state === "valide" ? "carte" : "donnees");
      valide = job.state === "valide";
      $("#store-draft").hidden = !editable;
      $("#store-draft").onclick = async () => {
        if (await persist(false)) { valide = false; entete(); annonce("Brouillon enregistré."); }
      };
      $("#transcript").textContent = job.transcript;
      if(editable) transcriptionEditor();
      if (job.audio_url && editable) {
        reviewAudio = $("#review-audio"); reviewAudio.src = job.audio_url; reviewAudio.hidden = false;
      }
      showReview();
      for (const note of job.notes) $("#extraction-notes").append(el("li", {}, note));
      $("#evidence").hidden = !editable;
      $("[data-view=donnees]").hidden = !editable;
      $("[data-action=valider]").hidden = !editable;
      $("[data-action=save]").textContent = "Télécharger le JSON";
      rafraichir();
      $(".page").hidden = false;
    } catch (error) {
      if (error.status === 401) { location.replace("/"); return; }
      $(".page").replaceChildren(el("p", {role:"alert"}, error.message));
      $(".page").hidden = false;
    } finally {
      $(".appbar nav").inert = false;
    }
  }
  start();
})();
