INDEX_HTML = r"""<!doctype html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FilesMCP</title>
<meta name="robots" content="noindex,nofollow">
<style>
:root{--bg:#f6f7f9;--card:#fff;--fg:#1c2330;--mut:#667085;--line:#e3e7ee;--acc:#2563eb;--accfg:#fff;--ok:#16794a;--err:#b42318;--code:#f0f2f6;--warn:#b45309}
@media (prefers-color-scheme:dark){:root{--bg:#0f141b;--card:#171e28;--fg:#e8ecf3;--mut:#9aa6b8;--line:#2a3442;--acc:#4f8cff;--accfg:#0b1220;--ok:#4ade80;--err:#f87171;--code:#202a37;--warn:#fbbf24}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,Segoe UI,Roboto,sans-serif}
header{display:flex;gap:12px;align-items:center;justify-content:space-between;padding:14px 22px;border-bottom:1px solid var(--line);background:var(--card);position:sticky;top:0;z-index:5}
h1{font-size:18px;margin:0}h2{font-size:15px;margin:0 0 10px}main{max-width:1180px;margin:0 auto;padding:18px;display:grid;gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.grow{flex:1}
button,input,textarea{font:inherit;color:inherit}
button{background:var(--acc);color:var(--accfg);border:0;border-radius:8px;padding:9px 16px;cursor:pointer;font-weight:600}
button.sec{background:transparent;color:var(--fg);border:1px solid var(--line)}button.sm{padding:4px 10px;font-weight:500}
button.danger{background:#dc2626;color:#fff}
button:disabled{opacity:.5;cursor:wait}
input,textarea{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px 10px}
textarea{width:100%;min-height:70px;resize:vertical}
table{width:100%;border-collapse:collapse;font-size:13.5px}th,td{padding:8px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
.scroll{overflow:auto;max-height:460px}.mut{color:var(--mut)}.ok{color:var(--ok)}.err{color:var(--err)}.warn{color:var(--warn)}
code,pre{background:var(--code);border-radius:6px;font:12.5px/1.45 ui-monospace,Consolas,monospace}code{padding:2px 6px;word-break:break-all}
pre{padding:10px;overflow:auto;max-height:280px;margin:8px 0 0;white-space:pre-wrap}
.drop{border:2px dashed var(--line);border-radius:10px;padding:18px;text-align:center;color:var(--mut)}.drop.on{border-color:var(--acc);color:var(--fg)}
.chip{font-size:12px;padding:2px 8px;border:1px solid var(--line);border-radius:999px;color:var(--mut)}
.hide{display:none!important}.stack{display:grid;gap:16px}
.req{border:1px solid var(--line);border-radius:10px;padding:12px;margin-top:10px}
.req.pending{border-left:4px solid #f59e0b}.req.fulfilled{border-left:4px solid #22c55e}.req.cancelled{border-left:4px solid #9ca3af;opacity:.8}
.pill{display:inline-block;font-size:11px;padding:2px 8px;border-radius:999px;background:var(--code);margin-left:6px}
.small{font-size:13px}
</style></head><body>
<header><h1>FilesMCP <span class="chip" id="ver"></span></h1><div class="row"><span class="chip" id="rootinfo"></span><button class="sec sm hide" id="logout">Esci</button></div></header>
<main>
<section class="card" id="login"><h2>Accesso</h2>
<p class="mut">Inserisci il token <code>MCP_TOKEN</code>. Resta solo in questa scheda del browser.</p>
<div class="row"><input type="password" id="tok" placeholder="MCP_TOKEN" class="grow" autocomplete="current-password"><button id="go">Entra</button></div>
<div id="lerr" class="err"></div></section>

<div id="app" class="hide stack">
<section class="card"><h2>Connettore MCP</h2>
<p class="mut" style="margin-top:0">URL per un client MCP HTTP. Trattalo come una password.</p>
<div class="row"><code id="mcpurl" class="grow"></code><button class="sec sm" data-copy="mcpurl">Copia</button></div>
<details style="margin-top:10px"><summary class="mut">Claude Code / header</summary>
<pre id="mcpalt"></pre></details>
</section>

<section class="card"><h2>Carica file</h2>
<div class="drop" id="drop">Trascina un file qui oppure <input type="file" id="fileInput"></div>
<div class="row" style="margin-top:10px"><input id="notes" class="grow" placeholder="Note (opzionale)"><button id="uploadBtn">Carica</button></div>
<div id="upmsg" class="mut small" style="margin-top:8px"></div>
</section>

<section class="card">
<div class="row" style="justify-content:space-between"><h2>File disponibili <span class="pill" id="count">0</span></h2>
<div class="row"><input id="q" placeholder="Filtra..." style="min-width:220px"><button class="sec sm" id="refresh">Aggiorna</button></div></div>
<div class="scroll"><table><thead><tr><th>Nome</th><th>Tipo</th><th>Dimensione</th><th>Caricato</th><th>Note</th><th>Azioni</th></tr></thead><tbody id="files"></tbody></table></div>
</section>

<section class="card">
<div class="row" style="justify-content:space-between"><h2>Richieste file dall'agente <span class="pill" id="reqcount">0</span></h2>
<button class="sec sm" id="refreshReq">Aggiorna</button></div>
<p class="mut small" style="margin-top:0">Quando l'agente MCP ha bisogno di un file, la richiesta compare qui. Puoi caricare il file direttamente nella richiesta.</p>
<div id="requests"></div>
</section>

<section class="card"><h2>Stato</h2><pre id="statusBox"></pre></section>
</div>
</main>
<script>
const $ = (id)=>document.getElementById(id);
let token = sessionStorage.getItem('fmcp_token') || '';
function hdrs(json){ const h={'Authorization':'Bearer '+token}; if(json) h['Content-Type']='application/json'; return h; }
function esc(s){ return (s??'').toString().replace(/[&<>"']/g, c=>({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[c])); }
function fmtBytes(n){ if(n==null) return ''; const u=['B','KB','MB','GB']; let i=0,x=Number(n); while(x>=1024&&i<u.length-1){x/=1024;i++;} return (i?x.toFixed(1):x)+' '+u[i]; }
function showApp(on){ $('login').classList.toggle('hide', on); $('app').classList.toggle('hide', !on); $('logout').classList.toggle('hide', !on); }
async function api(path, opts={}){
  const r = await fetch(path, { ...opts, headers: { ...(opts.headers||{}), ...hdrs(opts.json) } });
  const ct = r.headers.get('content-type')||'';
  const body = ct.includes('application/json') ? await r.json() : await r.text();
  if(!r.ok){ throw new Error((body && body.detail) || (body && body.error) || ('HTTP '+r.status)); }
  return body;
}
function setMcpInfo(){
  const base = location.origin;
  const url = base + '/mcp/' + encodeURIComponent(token);
  $('mcpurl').textContent = url;
  $('mcpalt').textContent =
`# Claude Code\nclaude mcp add --transport http files-mcp ${base}/mcp --header "Authorization: Bearer ${token}"\n\n# HTTP header\nAuthorization: Bearer ${token}\nURL: ${base}/mcp`;
}
async function loadStatus(){
  const s = await api('/api/status');
  $('ver').textContent = 'v'+(s.version||'');
  $('rootinfo').textContent = s.root || '';
  $('statusBox').textContent = JSON.stringify(s, null, 2);
}
async function loadFiles(){
  const q = $('q').value.trim();
  const data = await api('/api/files' + (q?('?q='+encodeURIComponent(q)):''));
  const rows = data.files || [];
  $('count').textContent = rows.length;
  $('files').innerHTML = rows.map(f=>`<tr>
    <td><strong>${esc(f.name)}</strong><div class="mut small"><code>${esc(f.id)}</code></div></td>
    <td class="small">${esc(f.mime||'')}</td>
    <td class="small">${fmtBytes(f.size)}</td>
    <td class="small">${esc((f.uploaded_at||'').replace('T',' ').replace('Z',' UTC'))}</td>
    <td class="small">${esc(f.notes||'')}</td>
    <td class="small" style="white-space:nowrap">
      <a href="/api/files/${encodeURIComponent(f.id)}/content?download=1" onclick="return dl(event,'${esc(f.id)}')">download</a>
      &nbsp; <a href="#" onclick="return delFile('${esc(f.id)}')">elimina</a>
    </td>
  </tr>`).join('') || '<tr><td colspan="6" class="mut">Nessun file.</td></tr>';
}
window.dl = async (ev, id) => {
  ev.preventDefault();
  const r = await fetch('/api/files/'+encodeURIComponent(id)+'/content?download=1', {headers: hdrs(false)});
  if(!r.ok){ alert('Errore download'); return false; }
  const blob = await r.blob();
  const a = document.createElement('a');
  const cd = r.headers.get('content-disposition')||'';
  const m = cd.match(/filename="?([^";]+)"?/);
  a.href = URL.createObjectURL(blob); a.download = m?m[1]:id; a.click(); URL.revokeObjectURL(a.href);
  return false;
};
window.delFile = async (id) => {
  if(!confirm('Eliminare il file '+id+'?')) return false;
  await api('/api/files/'+encodeURIComponent(id), {method:'DELETE'});
  await reloadAll(); return false;
};
async function loadRequests(){
  const data = await api('/api/requests');
  const reqs = data.requests || [];
  const pending = reqs.filter(r=>r.status==='pending').length;
  $('reqcount').textContent = pending + ' pending / ' + reqs.length;
  $('requests').innerHTML = reqs.map(r=>`
    <div class="req ${esc(r.status||'pending')}">
      <div class="row" style="justify-content:space-between">
        <div><strong>${esc(r.title)}</strong> <span class="pill">${esc(r.status)}</span></div>
        <div class="mut small">${esc((r.created_at||'').replace('T',' ').replace('Z',' UTC'))} · <code>${esc(r.id)}</code></div>
      </div>
      ${r.description?`<div class="small" style="margin-top:6px">${esc(r.description)}</div>`:''}
      ${r.suggested_name?`<div class="mut small">Nome suggerito: <code>${esc(r.suggested_name)}</code></div>`:''}
      ${r.fulfilled_file_id?`<div class="small ok" style="margin-top:6px">File caricato: <code>${esc(r.fulfilled_file_id)}</code></div>`:''}
      ${r.status==='pending'?`
      <div class="row" style="margin-top:10px">
        <input type="file" id="reqfile_${esc(r.id)}">
        <button class="sm" onclick="fulfillReq('${esc(r.id)}')">Carica per questa richiesta</button>
        <button class="sm sec" onclick="cancelReq('${esc(r.id)}')">Annulla</button>
      </div>
      <div id="reqmsg_${esc(r.id)}" class="small mut"></div>`:''}
    </div>`).join('') || '<div class="mut">Nessuna richiesta.</div>';
}
window.fulfillReq = async (id) => {
  const inp = document.getElementById('reqfile_'+id);
  const msg = document.getElementById('reqmsg_'+id);
  if(!inp.files || !inp.files[0]){ msg.textContent='Seleziona un file.'; msg.className='small err'; return; }
  msg.textContent='Caricamento...'; msg.className='small mut';
  const fd = new FormData(); fd.append('file', inp.files[0]);
  try{
    await api('/api/requests/'+encodeURIComponent(id)+'/fulfill', {method:'POST', body:fd});
    msg.textContent='Caricato.'; msg.className='small ok';
    await reloadAll();
  }catch(e){ msg.textContent=String(e.message||e); msg.className='small err'; }
};
window.cancelReq = async (id) => {
  await api('/api/requests/'+encodeURIComponent(id)+'/cancel', {method:'POST'});
  await reloadAll();
};
async function reloadAll(){ await Promise.all([loadStatus(), loadFiles(), loadRequests()]); }

$('go').onclick = async () => {
  token = $('tok').value.trim();
  if(!token){ $('lerr').textContent='Inserisci il token.'; return; }
  $('lerr').textContent='';
  try{
    sessionStorage.setItem('fmcp_token', token);
    setMcpInfo();
    await reloadAll();
    showApp(true);
  }catch(e){
    sessionStorage.removeItem('fmcp_token');
    $('lerr').textContent = 'Token non valido o server non raggiungibile.';
  }
};
$('logout').onclick = () => { sessionStorage.removeItem('fmcp_token'); token=''; $('tok').value=''; showApp(false); };
$('refresh').onclick = reloadAll;
$('refreshReq').onclick = reloadAll;
$('q').addEventListener('input', ()=>{ clearTimeout(window._qt); window._qt=setTimeout(loadFiles, 250); });

$('uploadBtn').onclick = async () => {
  const inp = $('fileInput');
  if(!inp.files || !inp.files[0]){ $('upmsg').textContent='Seleziona un file.'; $('upmsg').className='err small'; return; }
  const f = inp.files[0];
  $('upmsg').textContent='Caricamento...'; $('upmsg').className='mut small';
  const fd = new FormData(); fd.append('file', f); fd.append('notes', $('notes').value||'');
  try{
    const rec = await api('/api/files', {method:'POST', body:fd});
    $('upmsg').textContent = 'Caricato: '+rec.name+' ('+rec.id+')'; $('upmsg').className='ok small';
    inp.value=''; $('notes').value='';
    await reloadAll();
  }catch(e){ $('upmsg').textContent=String(e.message||e); $('upmsg').className='err small'; }
};

const drop = $('drop');
drop.addEventListener('dragover', e=>{ e.preventDefault(); drop.classList.add('on'); });
drop.addEventListener('dragleave', ()=>drop.classList.remove('on'));
drop.addEventListener('drop', e=>{ e.preventDefault(); drop.classList.remove('on'); if(e.dataTransfer.files.length){ $('fileInput').files = e.dataTransfer.files; } });

document.addEventListener('click', async (e)=>{
  const btn = e.target.closest('[data-copy]'); if(!btn) return;
  const txt = $(btn.dataset.copy).textContent;
  try{ await navigator.clipboard.writeText(txt); btn.textContent='Copiato'; setTimeout(()=>btn.textContent='Copia',1200);}catch{}
});

(async function boot(){
  if(token){
    try{ setMcpInfo(); await reloadAll(); showApp(true); } catch { sessionStorage.removeItem('fmcp_token'); token=''; showApp(false); }
  }
})();
</script>
</body></html>
"""
