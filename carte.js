"use strict";

const Carte = (() => {
  const ns = "http://www.w3.org/2000/svg";
  const ink = "#193b36", teal = "#15765f", amber = "#ae5a20", muted = "#536b65", rule = "#b9c9bf";
  const font = "Arial, Helvetica, sans-serif";

  function element(parent, tag, attrs = {}, content = null) {
    const el = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (content !== null) el.textContent = content;
    if (parent) parent.append(el);
    return el;
  }

  function rect(p, x, y, width, height, attrs = {}) {
    return element(p, "rect", {x, y, width, height, ...attrs});
  }

  function trait(p, d, stroke = rule, attrs = {}) {
    return element(p, "path", {d, fill: "none", stroke, "stroke-width": 1.4, "stroke-linejoin": "round", ...attrs});
  }

  function texte(p, x, y, value, attrs = {}) {
    return element(p, "text", {x, y, fill: ink, "font-size": 13, ...attrs}, value);
  }

  const ctx = document.createElement("canvas").getContext("2d");
  function lignes(value, largeur, taille, gras = 400) {
    ctx.font = gras + " " + taille + "px Arial";
    const resultat = [];
    let ligne = "";
    for (const mot of (value || "À renseigner").trim().split(/\s+/)) {
      const proposition = ligne ? ligne + " " + mot : mot;
      if (ctx.measureText(proposition).width <= largeur) { ligne = proposition; continue; }
      if (ligne) resultat.push(ligne);
      ligne = "";
      for (const c of mot) {
        if (ligne && ctx.measureText(ligne + c).width > largeur) { resultat.push(ligne); ligne = ""; }
        ligne += c;
      }
    }
    resultat.push(ligne);
    return resultat;
  }

  function paragraphe(p, x, y, lines, leading, attrs) {
    lines.forEach((line, i) => texte(p, x, y + leading * i, line, attrs));
  }

  function bande(p, y, label, w) {
    const t = texte(p, 26, y, label, {"font-size": 10, "font-weight": 700, "letter-spacing": 1.4, fill: muted});
    ctx.font = "700 10px Arial";
    const start = 40 + ctx.measureText(t.textContent).width + label.length * 1.4;
    trait(p, "M" + start + " " + (y - 4) + "H" + (w - 26), "#d3ded4", {"stroke-width": 1});
  }

  function fleche(defs, id, color) {
    const marker = element(defs, "marker", {id, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto-start-reverse"});
    element(marker, "path", {d: "M1 1L9 5L1 9Z", fill: color});
  }

  function atelier(p, x, y, couleur) {
    trait(p, "M" + x + " " + (y + 13) + "v-9l6 3v-4l6 4v-8h4v14z", couleur, {"stroke-width": 1.6});
  }

  function cible(p, type, id, label) {
    return element(p, "g", {"data-type": type, "data-id": id, tabindex: 0, role: "button", "aria-label": "Modifier " + label, cursor: "pointer"});
  }

  function dessiner(p, {exporter = false} = {}) {
    const pas = 282, debut = 222, demi = 84;
    const count = p.etapes.length, w = debut * 2 + pas * Math.max(0, count - 1);
    const largeur = Math.max(820, w), decalage = (largeur - w) / 2;
    const centre = i => debut + decalage + i * pas;
    const marge = 27;
    const svg = element(null, "svg", {"xmlns": ns, "font-family": font, "aria-label": "VSM · " + (p.nom || "Nouveau projet"), role: exporter ? "img" : "group"});
    element(svg, "title", {}, "Cartographie · " + (p.nom || "Projet sans titre"));
    const defs = element(svg, "defs");
    const prefixe = exporter ? "export-" : "apercu-";
    const reference = id => "url(#" + prefixe + id + ")";
    fleche(defs, prefixe + "pointe-matiere", teal); fleche(defs, prefixe + "pointe-info", amber);
    const pattern = element(defs, "pattern", {id: prefixe + "points", width: 18, height: 18, patternUnits: "userSpaceOnUse"});
    element(pattern, "circle", {cx: 1, cy: 1, r: 0.8, fill: "#d9e2d8"});
    const fond = rect(svg, 0, 0, largeur, 1, {fill: "#fafbf6"});
    const grille = rect(svg, 0, 0, largeur, 1, {fill: reference("points")});
    const indic = Modele.indicateurs(p);
    const titre = exporter ? lignes(p.nom, largeur - 60, 25, 700) : [];
    const top = exporter ? 28 + titre.length * 30 : 0;
    if (exporter) paragraphe(svg, marge, 39, titre, 30, {"font-size": 25, "font-weight": 700});
    bande(svg, top + 25, "FLUX D’INFORMATION", largeur);
    const roles = {fournisseur: "FOURNISSEUR", pilotage: "PILOTAGE", client: "CLIENT"};
    const coords = {fournisseur: 115, pilotage: largeur / 2, client: largeur - 115};
    const acteurY = top + 44;
    const entrees = new Map();
    const visibles = Modele.acteurs.filter(k => k !== "relais" || p.relais);
    if (p.relais) {
      roles.relais = "INTERMÉDIAIRE";
      coords.pilotage = 115 + (largeur - 230) / 3;
      coords.relais = largeur - coords.pilotage;
    }
    const etiquettes = visibles.map(k => lignes(p[k] || "Non renseigné", 154, 13, 700));
    const hauteurActeur = 36 + Math.max(...etiquettes.map(t => t.length)) * 15;
    function groupe(type, id, label) { return exporter ? element(svg, "g") : cible(svg, type, id, label); }
    visibles.forEach((k, i) => {
      const x = coords[k], y = acteurY, actif = Boolean(p[k]);
      const g = groupe("projet", k, roles[k].toLowerCase());
      rect(g, x - 89, y, 178, hauteurActeur, {rx: 5, fill: actif ? "#eff3e9" : "#f8f9f4", stroke: actif ? "#90a59a" : rule, "stroke-dasharray": actif ? "" : "4 3"});
      if (k === "pilotage" || k === "relais") {
        for (let n = 0; n < 3; n++) trait(g, "M" + (x - 75) + " " + (y + 10 + n * 4) + "h12", muted);
      } else atelier(g, x - 76, y + 7, muted);
      texte(g, x - 50, y + 19, roles[k], {"font-size": 9, "font-weight": 700, "letter-spacing": 1.1, fill: muted});
      paragraphe(g, x - 75, y + 38, etiquettes[i], 15, {"font-weight": 700});
      if (actif) entrees.set(k, {x, y: y + hauteurActeur});
    });
    const valid = p.flux_information.map((f, i) => ({...f, numero: i + 1})).filter(f => {
      const eligible = k => entrees.has(k) || p.etapes.some(e => e.id === k);
      return f.de !== f.vers && eligible(f.de) && eligible(f.vers);
    });
    const piste = acteurY + hauteurActeur + 18;
    const bandeMatiere = piste + valid.length * 22 + 24, carteY = bandeMatiere + 40;
    p.etapes.forEach((e, i) => entrees.set(e.id, {x: centre(i), y: carteY - 1}));
    bande(svg, bandeMatiere, "FLUX DE MATIÈRE", largeur);
    const ports = new Map();
    valid.forEach(f => [f.de, f.vers].forEach(k => ports.set(k, (ports.get(k) || 0) + 1)));
    const utilises = new Map();
    function borne(k) {
      const rang = (utilises.get(k) || 0) + 1;
      utilises.set(k, rang);
      const a = entrees.get(k), n = ports.get(k);
      return {x: a.x + (rang - (n + 1) / 2) * Math.min(14, 100 / n), y: a.y};
    }
    valid.forEach((f, i) => {
      const a = borne(f.de), b = borne(f.vers), y = piste + i * 22;
      const g = groupe("flux", String(f.numero - 1), "le flux F" + f.numero);
      const style = {"stroke-dasharray": "5 3", "marker-end": reference("pointe-info")};
      trait(g, "M" + a.x + " " + a.y + "V" + y + "H" + b.x + "V" + b.y, amber, style);
      const x = (a.x + b.x) / 2 + (Math.abs(a.x - b.x) < 35 ? 21 : 0);
      rect(g, x - 14, y - 8, 28, 16, {rx: 4, fill: "#fff2df", stroke: "#d5ab81"});
      texte(g, x, y + 3.5, "F" + f.numero, {"font-size": 10, "text-anchor": "middle", "font-weight": 700, fill: "#874212"});
    });
    const noms = p.etapes.map(e => lignes(e.nom || "Étape à nommer", 146, 15, 700));
    const operateurs = p.etapes.map(e => lignes(e.acteur || "Acteur n.r.", 145, 12));
    const entete = 32 + Math.max(1, ...noms.map(a => a.length)) * 18;
    const graphFooter = p.liaisons ? 34 : 0;
    const hCarte = entete + 56 + 14 * Math.max(1, ...operateurs.map(a => a.length)) + graphFooter;
    const yFlux = carteY + 32;
    const porteIn = 14, porteOut = largeur - 14, yActeur = acteurY + hauteurActeur / 2;
    const stocks = [];
    function liaison(start, end, stock, attente, type, out = false) {
      const arrow = {"stroke-width": 2.1, "marker-end": reference("pointe-matiere")};
      if (out) trait(svg, "M" + start + " " + yFlux + "H" + end + "V" + yActeur + "H" + (coords.client + 90), teal, arrow);
      else trait(svg, "M" + start + " " + yFlux + "H" + (end - 3), teal, arrow);
      const x = (start + end) / 2;
      stocks.push({x, attente});
      element(svg, "path", {d: "M" + x + " " + (yFlux - 33) + "l11 19h-22z", fill: "#fff1d7", stroke: amber, "stroke-width": 1.4});
      texte(svg, x, yFlux - 18, "I", {"text-anchor": "middle", "font-size": 11, "font-weight": 700, fill: amber});
      texte(svg, x, yFlux + 20, Modele.valeur(stock, "u."), {"text-anchor": "middle", "font-size": 12, "font-weight": 700});
      if (type !== "Transfert") texte(svg, x, yFlux + 37, type, {"text-anchor": "middle", "font-size": 11, fill: muted});
    }
    if (count && !p.liaisons) {
      trait(svg, "M" + (coords.fournisseur - 89) + " " + yActeur + "H" + porteIn + "V" + yFlux, teal, {"stroke-width": 2.1});
      p.etapes.forEach((e, i) => liaison(i ? centre(i - 1) + demi : porteIn, centre(i) - demi, e.stock_avant, e.attente_avant_min, e.transfert));
      liaison(centre(count - 1) + demi, porteOut, p.sortie.stock, p.sortie.attente_min, p.sortie.transfert, true);
    }
    p.etapes.forEach((e, i) => {
      const x = centre(i) - demi, g = groupe("etape", e.id, e.nom || "l’étape");
      rect(g, x, carteY, demi * 2, hCarte, {rx: 5, fill: "#fff", stroke: "#6e9987", "stroke-width": 1.4});
      rect(g, x + 1, carteY + 1, demi * 2 - 2, entete, {rx: 4, fill: "#e5efe5"});
      texte(g, x + 12, carteY + 16, (e.type==="stockage" ? "STOCKAGE " : "ÉTAPE ") + String(i + 1).padStart(2, "0"), {"font-size": 9, "letter-spacing": 1.2, "font-weight": 700, fill: teal});
      paragraphe(g, x + 12, carteY + 37, noms[i], 18, {"font-size": 15, "font-weight": 700});
      paragraphe(g, x + 12, carteY + entete + 18, operateurs[i], 14, {"font-size": 12, fill: muted});
      const bas = carteY + hCarte - graphFooter;
      if (p.liaisons && e.type !== "stockage") {
        for (const [j, label, value, unit] of [[0, "Stock avant", e.stock_avant, "u."], [1, "Attente", e.attente_avant_min, "min"]]) {
          texte(g, x + 12, bas + 7 + j*17, label, {"font-size": 11, fill: muted});
          texte(g, x + demi * 2 - 12, bas + 7 + j*17, Modele.valeur(value, unit), {"text-anchor": "end", "font-size": 12});
        }
      }
      if (e.type==="stockage") {
        texte(g,x+12,bas-27,"Stock · "+Modele.valeur(e.stock_avant,"u."),{"font-size":11});
        texte(g,x+12,bas-10,"Attente · "+Modele.valeur(e.attente_avant_min,"min"),{"font-size":11});
      } else for (const [j, k, lab] of [[0, "cycle_s", "Cycle"], [1, "va_s", "Valeur ajoutée"]]) {
        texte(g, x + 12, bas - 27 + j * 17, lab, {"font-size": 11, fill: muted});
        texte(g, x + demi * 2 - 12, bas - 27 + j * 17, Modele.valeur(e[k], "s"), {"text-anchor": "end", "font-size": 12, "font-weight": 700});
      }
    });
    if (!count) texte(svg, largeur / 2, carteY + 46, "Ajouter une étape pour tracer le flux physique.", {"text-anchor": "middle", fill: muted});
    const yChrono = carteY + hCarte + 34;
    if (!p.liaisons) bande(svg, yChrono, "LIGNE DE TEMPS", largeur);
    const yHaut = yChrono + 37, yBas = yHaut + 22;
    if (count && !p.liaisons) {
      let chemin = "M" + porteIn + " " + yHaut;
      p.etapes.forEach((e, i) => {
        const x = centre(i);
        chemin += "H" + (x - demi) + "V" + yBas + "H" + (x + demi) + "V" + yHaut;
        texte(svg, x, yBas + 18, e.type==="stockage" ? "Stockage" : Modele.valeur(e.cycle_s, "s"), {"text-anchor": "middle", fill: teal, "font-weight": 700, "font-size": 12});
      });
      trait(svg, chemin + "H" + porteOut, teal, {"stroke-width": 2});
      stocks.forEach(s => texte(svg, s.x, yHaut - 8, Modele.valeur(s.attente, "min"), {"text-anchor": "middle", fill: muted, "font-size": 12}));
    }
    let y = yBas + 46;
    if (p.liaisons) {
      const positions=new Map(p.etapes.map((step,i)=>[step.id,centre(i)]));
      const bottom=carteY+hCarte;
      const edges=p.liaisons.filter(f=>positions.has(f.de)&&positions.has(f.vers)&&f.de!==f.vers);
      const lanes=new Map();
      const pin=(id,sign)=>{
        const key=sign+":"+id, n=lanes.get(key)||0;
        lanes.set(key,n+1);
        const total=edges.filter(f=>f[sign===1?"de":"vers"]===id).length;
        return positions.get(id)+sign*(12+52*(n+1)/(total+1));
      };
      const badges=[];
      edges.forEach((f,i)=>{
        const a=pin(f.de,1),b=pin(f.vers,-1),lane=bottom+50+i*29;
        trait(svg,"M"+a+" "+(bottom+12)+"V"+lane+"H"+b+"V"+(bottom+12),"#fafbf6",{"stroke-width":5});
        trait(svg,"M"+a+" "+bottom+"V"+lane+"H"+b+"V"+(bottom+3),teal,{"marker-end":reference("pointe-matiere"),"stroke-width":1.8});
        badges.push({x:(a+b)/2,lane});
      });
      badges.forEach(({x,lane},i)=>{
        rect(svg,x-16,lane-10,32,20,{rx:4,fill:"#e5efe5",stroke:teal});
        texte(svg,x,lane+4,"L"+(i+1),{"text-anchor":"middle","font-size":11,fill:teal});
      });
      y=bottom+58+edges.length*29;
      for (const [i,f] of edges.entries()) {
        const name=id=>p.etapes.find(s=>s.id===id).nom;
        const lines=lignes("L"+(i+1)+"   "+name(f.de)+" → "+name(f.vers)+(f.libelle?" · "+f.libelle:""),largeur-70,12);
        paragraphe(svg,marge,y,lines,15,{fill:teal,"font-size":12});
        y+=lines.length*15+6;
      }
      y+=10;
    }
    if (valid.length) {
      for (const f of valid) {
        const nom = id => Modele.acteurs.includes(id) ? p[id] : p.etapes.find(e => e.id === id)?.nom || "Étape à nommer";
        const legende = lignes((f.libelle || "Flux à nommer") + "  ·  " + nom(f.de) + " → " + nom(f.vers), largeur - 108, 12);
        texte(svg, marge, y, "F" + f.numero, {fill: amber, "font-weight": 700, "font-size": 11});
        paragraphe(svg, marge + 31, y, legende, 15, {fill: muted, "font-size": 12});
        y += legende.length * 15 + 3;
      }
    }
    if (exporter) {
      y += 10;
      trait(svg, "M27 " + y + "H" + (largeur - 27));
      y += 23;
      const resume = lignes("Traversée : " + Modele.duree(indic.traversee) + "     ·     Attentes : " + Modele.duree(indic.attente === null ? null : indic.attente * 60) + "     ·     Valeur ajoutée : " + Modele.duree(indic.va) + "     ·     Takt : " + Modele.valeur(indic.takt, "s/u."), largeur - 54, 13, 700);
      paragraphe(svg, marge, y, resume, 17, {"font-weight": 700});
      y += resume.length * 17 + 6;
      texte(svg, marge, y, p.liaisons ? "L = liaison entre postes  ·  Cumuls suspendus  ·  n.r. = non renseigné" : "I = stock en unités  ·  Niveaux haut / bas = attente / cycle  ·  n.r. = non renseigné", {"font-size": 11, fill: muted});
      y += 12;
    }
    const hauteur = y + 15;
    for (const el of [fond, grille]) el.setAttribute("height", hauteur);
    svg.setAttribute("viewBox", "0 0 " + largeur + " " + hauteur);
    svg.setAttribute("width", largeur);
    svg.setAttribute("height", hauteur);
    return svg;
  }
  return {dessiner};
})();
