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

function installSidebarToggle() {
  const topbar = document.getElementById("topbar");
  if (!topbar || topbar.querySelector(".sidebar-toggle")) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "sidebar-toggle";
  button.setAttribute("aria-controls", "sidebar");
  button.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="4" width="20" height="16" rx="3"/><path d="M9 4v16"/><path class="toggle-arrow" d="m16.5 9-3 3 3 3"/></svg>';
  function setCollapsed(collapsed) {
    document.body.classList.toggle("sidebar-collapsed", collapsed);
    button.setAttribute("aria-expanded", String(!collapsed));
    button.title = collapsed ? "Déployer la barre latérale" : "Replier la barre latérale";
    button.setAttribute("aria-label", button.title);
  }
  const key = "atelier-vsm.sidebar-collapsed";
  let collapsed = window.matchMedia("(max-width: 900px)").matches;
  try {
    const stored = localStorage.getItem(key);
    if (stored !== null) collapsed = stored === "1";
  } catch {}
  setCollapsed(collapsed);
  button.onclick = () => {
    collapsed = !collapsed;
    setCollapsed(collapsed);
    try { localStorage.setItem(key, collapsed ? "1" : "0"); } catch {}
  };
  topbar.prepend(button);
}

installSidebarToggle();

if (document.querySelector('#workspace')) {
  const get = id => document.getElementById(id);
  const labels = {admin:'Administrateur',analyste:'Analyste',lecteur:'Lecteur',attente:'En attente',transcription:'Transcription',extraction:'Extraction',brouillon:'À vérifier',valide:'Validée',erreur:'En erreur',rapide:'Rapide',equilibree:'Équilibrée',precision:'Haute précision'};
  const active = ['attente','transcription','extraction'];
  const titles = {overview:'Vue d’ensemble',projects:'Cartographies',new:'Nouvelle analyse',settings:'Paramètres',help:'Référence des données'};
  let connected=false, timer, pending, jobs=[], view='overview', user=null;
  let prefs={quality:'equilibree',speakers:'auto',vocabulary:'',repair_gaps:true};
  function el(tag,text='',className='') { const n=document.createElement(tag); n.textContent=text; n.className=className; return n; }
  function notice(message) { get('message').textContent=message; get('message').hidden=!message; }
  function failed(error) { if(error.status===401 && connected) signedOut(); notice(error.message); }
  function signedOut() {
    connected=false; clearTimeout(timer); jobs=[]; pending=null;
    for(const id of ['sidebar','topbar','workspace','settings-pane','help-pane','register-pane','portal-footer','demo-banner']) get(id).hidden=true;
    get('login-pane').hidden=false; get('projects').replaceChildren(); get('login').elements.login.focus();
  }
  async function navigate(next) {
    if(!connected) return;
    if(next==='new' && user.role==='lecteur') { notice('Un compte Analyste est nécessaire pour analyser une réunion.'); return; }
    view=next;
    get('workspace').hidden=!['overview','projects','new'].includes(next);
    get('overview-pane').hidden=next!=='overview'; get('projects-pane').hidden=!['overview','projects'].includes(next);
    get('upload-pane').hidden=next!=='new'; get('settings-pane').hidden=next!=='settings'; get('help-pane').hidden=next!=='help';
    get('breadcrumb').textContent=titles[next];
    for(const button of document.querySelectorAll('.sidebar [data-nav]')) { if(button.dataset.nav===next) button.setAttribute('aria-current','page'); else button.removeAttribute('aria-current'); }
    get('page-title').textContent=titles[next];
    get('page-description').textContent=next==='new'?'Transcription et extraction des données VSM.':next==='projects'?'Liste des projets accessibles.':'Projets et traitements';
    get('projects-title').textContent=next==='projects'?'Toutes les cartographies':'Cartographies récentes'; get('all-projects').hidden=next==='projects';
    for(const button of document.querySelectorAll('.new-analysis')) button.hidden=next==='new' || user.role==='lecteur';
    render();
    window.scrollTo(0, 0);
    if(next==='settings' && user.role==='admin') await loadTeam();
  }
  function render() {
    get('stat-total').textContent=jobs.length; get('nav-count').textContent=jobs.length;
    get('stat-review').textContent=jobs.filter(j=>j.state==='brouillon').length;
    get('stat-approved').textContent=jobs.filter(j=>j.state==='valide').length;
    get('stat-active').textContent=jobs.filter(j=>active.includes(j.state)).length;
    const search=get('project-search').value.toLocaleLowerCase('fr'); const status=get('project-status').value;
    let rows=jobs.filter(j=>(j.title+' '+j.name).toLocaleLowerCase('fr').includes(search) && (!status || (status==='active'?active.includes(j.state):j.state===status)));
    if(view==='overview') rows=rows.slice(0,5);
    const root=get('projects');root.replaceChildren();
    if(!rows.length) root.append(el('div',jobs.length?'Aucune cartographie ne correspond à ces filtres.':'Aucune cartographie.','empty-projects'));
    for(const job of rows) {
      const row=el('div','','project-row'), info=el('div','','project-file'), icon=el('span','▤','file-icon'), text=el('div');
      text.append(el('strong',job.title || job.name.replace(/\.[^.]+$/,'')),el('small',[labels[job.quality],job.model_used,job.name].filter(Boolean).join(' · ')));info.append(icon,text);
      const date=el('span',new Intl.DateTimeFormat('fr-FR',{day:'2-digit',month:'short',year:'numeric'}).format(new Date(job.created*1000)),'project-date');
      const badge=el('span',labels[job.state],'job-badge '+job.state);row.append(info,date,badge);
      if(['valide','brouillon'].includes(job.state)) { const a=el('a',job.state==='brouillon'?'Vérifier ↗':'Ouvrir ↗','project-open'); a.href='/carte/'+job.id;row.append(a); }
      else if(job.state==='erreur') { const retry=el('button','Relancer','project-open'); retry.onclick=async()=>{try{retry.disabled=true;await Api.post('/api/jobs/'+job.id+'/retry');pending=job.id;await list();}catch(e){failed(e);retry.disabled=false;}};row.append(retry);if(job.error){const error=el('small',job.error);error.className='job-error';row.append(error);} }
      else {const open=el('button','Suivre →','project-open');open.onclick=()=>{pending=job.id;get('upload-progress').hidden=false;navigate('new').catch(failed);renderProgress(job);};row.append(open);}
      if(active.includes(job.state) || job.state==='erreur') {
        const holder=el('div','','project-progress');
        const bar=el('progress','','analysis-progress');
        bar.max=100;bar.value=job.progress??5;bar.setAttribute('aria-label','Avancement de '+(job.title||job.name));
        const percent=el('span',(job.progress??5)+' % · '+(job.progress_label||labels[job.state]));
        holder.append(bar,percent);row.append(holder);
      }
      root.append(row);
    }
    if(pending) { const current=jobs.find(j=>j.id===pending); if(current) renderProgress(current); }
  }
  function renderProgress(job) {
    get('upload-progress').hidden=false;get('progress-label').textContent=[job.progress_label||labels[job.state],job.model_used].filter(Boolean).join(' · ');
    const percent=['brouillon','valide'].includes(job.state)?100:Math.max(0,Math.min(99,job.progress??5));
    get('analysis-progress').value=percent;get('analysis-progress').textContent=percent+' %';get('progress-percent').textContent=percent+' %';
    get('progress-open').hidden=!['brouillon','valide'].includes(job.state);get('progress-open').href='/carte/'+job.id;
    get('upload-progress').classList.toggle('progress-failed',job.state==='erreur');
    const stage={attente:0,transcription:1,extraction:2,brouillon:3,valide:3}[job.state]??0;
    [...get('upload-progress').querySelectorAll('li')].forEach((li,i)=>li.classList.toggle('reached',i<=stage));
    const seconds=Math.max(0,Math.floor(Date.now()/1000)-job.created);
    get('progress-detail').textContent=job.state==='erreur'?job.error:'Depuis l’envoi : '+Math.floor(seconds/60)+' min '+seconds%60+' s. ';
  }
  async function list() {
    clearTimeout(timer);
    try { jobs=await Api.request('/api/jobs');if(!connected)return;render(); }
    catch(e){failed(e);}
    if(connected) timer=setTimeout(list,jobs.some(j=>active.includes(j.state))?4000:25000);
  }
  function fillPreferences() {
    const form=get('preferences');for(const key of ['quality','speakers','vocabulary']) form.elements[key].value=prefs[key];form.elements.repair_gaps.checked=prefs.repair_gaps;
    get('upload').elements.quality.value=prefs.quality;get('upload').elements.speakers.value=prefs.speakers;
    get('summary-quality').textContent=labels[prefs.quality];
    get('summary-speakers').textContent=prefs.speakers==='auto'?'Détection automatique':prefs.speakers;
    get('summary-vocabulary').textContent=prefs.vocabulary.trim()?'Configuré ('+prefs.vocabulary.length+' caractères)':'Non configuré';
  }
  async function loadTeam() { const team=await Api.request('/api/users');get('team-list').replaceChildren(...team.map(u=>{const row=el('div','','team-row');row.append(el('strong',u.login),el('small',labels[u.role]));return row;})); }
  const engine=get('extraction-engine');
  function showEngine() {
    if(!connected)return;
    const offline=navigator.onLine===false;
    engine.querySelector('[value="groq"]').disabled=!user.groq || offline;
    if(!user.groq || offline)engine.value='qwen';
    const remote=engine.value==='groq';
    document.querySelector('.local-label').lastChild.textContent=remote?'Groq en ligne':'Qwen local';
    get('engine-hint').textContent=remote
      ? 'Seul le texte est envoyé à Groq. En cas de coupure, Qwen reprend l’analyse sur ce PC.'
      : offline || (user.groq_offline && !user.groq)
        ? 'Groq hors ligne. Qwen analyse la transcription sur ce PC.'
        : user.groq
          ? 'L’audio et la transcription restent sur ce PC.'
          : 'Traitement local. Pour activer Groq, ouvrir lancer-vsm-groq.cmd avec une clé API.';
    get('upload').querySelector('button').textContent=remote?'Lancer l’analyse avec Groq →':'Lancer l’analyse avec Qwen →';
  }
  engine.addEventListener('change',showEngine);
  window.addEventListener('offline',showEngine);
  window.addEventListener('online',showEngine);
  async function open(account) {
    user=account;connected=true;get('login-pane').hidden=get('register-pane').hidden=true;
    for(const id of ['sidebar','topbar','portal-footer'])get(id).hidden=false;
    get('demo-banner').hidden=!user.demo;get('identity').textContent=user.login;
    engine.value=user.groq && !user.groq_offline?'groq':'qwen';
    showEngine();
    get('account-name').textContent=get('profile-login').textContent=user.login;get('account-role').textContent=get('profile-role').textContent=labels[user.role];get('account-avatar').textContent=user.login[0].toUpperCase();
    get('new-nav').hidden=user.role==='lecteur';get('account-pane').hidden=get('admin-settings-link').hidden=user.role!=='admin';
    const section = location.hash.slice(1);
    await navigate(['projects','new','settings','help'].includes(section) && !(section === 'new' && user.role === 'lecteur') ? section : 'overview');
    try {prefs=await Api.request('/api/preferences');fillPreferences();}catch(e){failed(e);}
    await list();
  }
  function handle(id,callback) { const form=get(id);form.onsubmit=async event=>{event.preventDefault();const submit=form.querySelector('button');submit.disabled=true;try{notice('');await callback(new FormData(form));}catch(e){failed(e);}finally{submit.disabled=false;}}; }
  handle('login',async data=>{await Api.post('/api/login',Object.fromEntries(data));get('login').reset();await open(await Api.request('/api/me'));});
  function sendAudio(url,file) {
    return new Promise((resolve,reject)=>{
      const xhr=new XMLHttpRequest();xhr.open('POST',url);xhr.setRequestHeader('X-Atelier-Request','1');
      xhr.upload.onprogress=event=>{
        get('upload-progress').hidden=false;get('progress-open').hidden=true;
        if(event.lengthComputable) {
          const sent=Math.round(100*event.loaded/event.total);
          get('analysis-progress').value=sent*.05;get('progress-percent').textContent=Math.floor(sent*.05)+' %';
          get('progress-label').textContent='Envoi du fichier : '+sent+' %';
        } else get('progress-label').textContent='Envoi du fichier';
      };
      xhr.onload=()=>{try{const data=JSON.parse(xhr.responseText);if(xhr.status>=200&&xhr.status<300)resolve(data);else{const error=new Error(data.error||'Envoi impossible.');error.status=xhr.status;reject(error);}}catch(e){reject(e);}};
      xhr.onerror=()=>reject(Error('Connexion interrompue pendant l’envoi.'));
      xhr.send(file);
    });
  }
  handle('upload',async data=>{
    const file=data.get('file');if(!file.size||file.size>200*1024*1024)throw Error('Fichier limité à 200 Mo.');
    get('upload-progress').hidden=false;get('upload-progress').classList.remove('progress-failed');get('analysis-progress').value=0;get('progress-percent').textContent='0 %';get('progress-open').hidden=true;get('progress-label').textContent='Envoi du fichier';get('progress-detail').textContent='';
    const query=new URLSearchParams({name:file.name,title:data.get('title'),quality:data.get('quality'),speakers:data.get('speakers'),allow_guesses:data.has('allow_guesses')?'1':'0'});
    query.set('engine',data.get('engine')==='groq' && navigator.onLine!==false?'groq':'qwen');
    try{
      const job=await sendAudio('/api/jobs?'+query,file);pending=job.id;
      const selection=engine.value;
      get('upload').reset();engine.value=selection;showEngine();fillPreferences();notice('Fichier reçu.');await list();
    }catch(error){get('progress-label').textContent='Envoi interrompu';get('upload-progress').classList.add('progress-failed');throw error;}
  });
  handle('preferences',async data=>{const value={quality:data.get('quality'),speakers:data.get('speakers'),vocabulary:data.get('vocabulary').trim(),repair_gaps:data.has('repair_gaps')};prefs=await Api.post('/api/preferences',value);fillPreferences();get('preferences-status').textContent='Préférences enregistrées.';});
  get('preferences').oninput=()=>{get('preferences-status').textContent='Modifications non enregistrées.';};
  handle('account',async data=>{await Api.post('/api/users',Object.fromEntries(data));get('account').reset();await loadTeam();notice('Compte créé.');});
  handle('register',async data=>{const value=Object.fromEntries(data);if(value.password!==value.confirmation)throw Error('Les mots de passe diffèrent.');await Api.post('/api/register',{login:value.login,password:value.password});get('register').reset();signedOut();get('login').elements.login.value=value.login;notice('Compte créé.');});
  handle('password-change',async data=>{const value=Object.fromEntries(data);if(value.password!==value.confirmation)throw Error('Les mots de passe diffèrent.');await Api.post('/api/password',{current:value.current,password:value.password});get('password-change').reset();notice('Mot de passe modifié.');});
  get('register-open').onclick=()=>{get('login-pane').hidden=true;get('register-pane').hidden=false;notice('');};
  get('login-open').onclick=()=>{get('register').reset();signedOut();notice('');};
  get('settings-back').onclick=()=>navigate('overview').catch(failed);
  get('logout').onclick=async()=>{try{await Api.post('/api/logout');location.replace('/');}catch(e){failed(e);}};
  document.querySelectorAll('[data-nav]').forEach(button=>button.onclick=()=>navigate(button.dataset.nav).catch(failed));
  get('project-search').oninput=render;get('project-status').onchange=render;
  Api.request('/api/me').then(open).catch(e=>{signedOut();if(e.status!==401)failed(e);});
}
