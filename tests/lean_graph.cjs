const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), vm = require("vm"), path = require("path");
const document = {
  createElement:()=>({getContext:()=>({measureText:s=>({width:s.length*7})})}),
  createElementNS:(_,tag)=>({tag,attrs:{},children:[],setAttribute(k,v){this.attrs[k]=v},append(n){this.children.push(n)}})
};
const context = vm.createContext({document,structuredClone});
for (const name of ["modele.js","carte.js"]) vm.runInContext(fs.readFileSync(path.join(__dirname,"..",name),"utf8"),context);
const {Modele:M,Carte}=vm.runInContext("({Modele,Carte})",context);
function sample(){
  return M.charger({nom:"Test",demande_par_jour:600,minutes_disponibles_par_jour:500,
    etapes:[{id:"a",nom:"Coupe",cycle_s:60,va_s:30,attente_avant_min:1},
            {id:"b",nom:"Soudure",cycle_s:35,va_s:24,attente_avant_min:0}],
    sortie:{attente_min:0}});
}
test("calculs et données absentes",()=>{
  const p=sample(),i=M.indicateurs(p);
  assert.equal(i.takt,50);assert.equal(i.traversee,155);assert.equal(i.va,54);
  assert.ok(M.analyse(p).some(x=>x.alerte && x.texte.includes("Coupe")));
  p.etapes[1].va_s=null;
  assert.ok(!M.analyse(p).some(x=>x.titre.includes("sans valeur")));
  p.etapes[0].cycle_s=null;
  assert.equal(M.indicateurs(p).traversee,null);
});
test("limite physique, takt et type de poste",()=>{
  const p=sample();p.etapes[0].capacite=30;p.etapes[0].stock_avant=31;
  assert.ok(M.problemes(p).length);
  p.etapes[0].stock_avant=0;p.takt_declare_s=15;
  assert.equal(M.problemes(p).length,0);
  assert.ok(M.analyse(p).some(x=>x.titre.includes("incohérent")));
  p.etapes[0].type="stockage";
  assert.equal(M.indicateurs(p).cycle,35);
});
test("retour matière et export SVG",()=>{
  const p=sample();p.liaisons=[{de:"a",vers:"b",libelle:"Normal"},{de:"b",vers:"a",libelle:"Retouche"}];
  p.etapes.reverse();
  const copy=M.charger(JSON.parse(JSON.stringify(p)));
  assert.equal(M.problemes(copy).length,0);
  assert.equal(M.indicateurs(copy).traversee,null);
  const svg=JSON.stringify(Carte.dessiner(copy,{exporter:true}));
  assert.match(svg,/Retouche/);assert.doesNotMatch(svg,/NaN|LIGNE DE TEMPS/);
  copy.etapes.push({id:"c",nom:"Finition"});
  assert.ok(M.analyse(copy).some(x=>x.alerte && x.texte==="Finition"));
  copy.liaisons.push(copy.liaisons[0]);assert.ok(M.problemes(copy).length);
});
