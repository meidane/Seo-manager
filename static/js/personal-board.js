(() => {
  'use strict';
  const root = document.querySelector('#my-board');
  if (!root) return;
  const $ = s => root.querySelector(s);
  const api = '/personal/api/board/';
  const lanes = {day:'امروز',doing:'در حال انجام',todo:'برای انجام',future:'آینده',idea:'ایده'};
  const fa = n => String(n).replace(/\d/g, d=>'۰۱۲۳۴۵۶۷۸۹'[d]);
  const esc = s => String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const clock = n => [Math.floor(n/60),n%60].map(x=>String(x).padStart(2,'0')).join(':');
  const start = t => +t.time.slice(0,2)*60 + +t.time.slice(3);
  const formatDay = d => new Intl.DateTimeFormat('fa-IR',{weekday:'short',day:'numeric',month:'long',timeZone:'UTC'}).format(new Date(d));
  let data, day, seq=0, names, drag, focusTask, busy=false;
  const list = k => $(`[data-lane="${k}"] .pb-list`);
  const get = id => data.tasks.find(t=>t.id===+id);
  const filter = $('#pb-project');
  function init() {
    const opts = data.projects.map(([id,n])=>`<option value="${id}">${esc(n)}</option>`).join('');
    filter.innerHTML = '<option value="">همه پروژه‌ها</option>'+opts;
    const active = data.projects.filter(p=>p[2]).map(([id,n])=>`<option value="${id}">${esc(n)}</option>`).join('');
    $('.pb-grid').innerHTML = Object.entries(lanes).map(([k,label])=>`
      <section data-lane="${k}">
        <header><b>${label}</b><span></span></header>
        <form><select name="project" aria-label="پروژه">${active}</select>
        ${k==='day'?'<input aria-label="ساعت" type="time" required name="time" value="09:00">':''}
        <div><input name="title" placeholder="افزودن تسک…" maxlength="255" autocomplete="off" required><button aria-label="ثبت">＋</button></div></form>
        ${k==='day'?'<nav><button data-step="-1">→</button><button data-step="0"></button><button data-step="1">←</button></nav>':''}
        <div class="pb-list"></div>
      </section>`).join('');
    choose();

  }
  function choose() {
    root.querySelectorAll('form select').forEach(el=>{
      const id = filter.value || data.personal;
      if ([...el.options].some(o=>+o.value===+id)) el.value=id;
      else el.selectedIndex=-1;
      el.required=true;
    });
  }
  function render() {
    const query=$('#pb-search').value.trim().toLowerCase();
    const rows=data.tasks.filter(t=>(!filter.value || t.project===+filter.value) && t.title.toLowerCase().includes(query));
    $('#pb-total').textContent=fa(rows.length)+' کار باز';
    for (const k of Object.keys(lanes)) {
      const col=list(k), section=col.parentNode;
      if (k==='day') {
        const slots=rows.filter(t=>t.date===day).sort((a,b)=>start(a)-start(b));
        section.querySelector('header b').textContent=day===data.today?'امروز':'برنامه روز';
        section.querySelector('header span').textContent=fa(clock(slots.reduce((a,t)=>a+(t.minutes||60),0)))+' ساعت';
        $('[data-step="0"]').textContent=formatDay(day);
        const tracks=[];
        const blocks=slots.map(t=>{
          const m=start(t), duration=t.minutes||60;
          let track=tracks.findIndex(end=>end<=m);
          if(track<0) track=tracks.length;
          tracks[track]=m+duration;
          return `<article class="pb-slot" draggable="true" data-id="${t.id}" style="top:${m*1.2}px;height:${Math.max(18,duration*1.2)}px;--track:${track}" title="${esc(t.title)} · ${fa(duration)} دقیقه">
            <button data-edit>${esc(t.title)}</button><small>${fa(t.time)} · ${fa(duration)} دقیقه</small><i title="تغییر مدت"></i></article>`;
        });
        col.innerHTML=`<div class="pb-hours" style="--tracks:${tracks.length||1};min-width:${Math.max(1,tracks.length)*116+44}px;height:${Math.max(1440,...tracks)*1.2}px">`+
          Array.from({length:24},(_,i)=>`<button data-hour="${i}" style="top:${i*72}px">${fa(clock(i*60))}</button>`).join('')+blocks.join('')+'</div>';
        continue;
      }
      const items=rows.filter(t=>t.lane===k);
      section.querySelector('header span').textContent=fa(items.length);
      col.innerHTML=items.map(t=>`<article data-id="${t.id}" draggable="true">
        <div><button data-done title="اتمام" aria-label="اتمام">✓</button><button data-open>${esc(t.title)}</button></div>
        <footer><small>${esc(names.get(t.project))}</small><button data-edit title="زمان و ستون">${t.date?fa(t.label.slice(5)):'＋ زمان'}</button></footer>
        ${t.late?'<small class="pb-late">مهلت تحویل گذشته</small>':''}</article>`).join('')||'<p>تسکی نیست</p>';
    }
  }
  async function load() {
    const n=++seq;
    try {
      const next=await App.fetchJSON(api);
      if(n!==seq) return;
      if(data && data.owner!==next.owner){location.reload();return;}
      const first=!data;
      if(first || day===data.today) day=next.today;
      data=next; names=new Map(data.projects.map(([id,name])=>[id,name]));
      if(first) init();
      render();
      if(first) list('day').scrollTop=7*72;
    } catch { $('#pb-total').textContent='دریافت ناموفق'; }
  }
  function changed(t) {
    ++seq;
    if(get(t.id)) Object.assign(get(t.id),t); else data.tasks.unshift(t);
    render();
    if(document.querySelector('#pb-calendar')?.open) window.Calendar?.refreshAll();
  }
  async function patch(t,fields) {
    if(busy) return;
    busy=true;
    try {
      changed(await App.fetchJSON(api,{method:'PATCH',body:{id:t.id,version:t.version,...fields}}));
      if(fields.date===day || fields.minutes){
        const slot=root.querySelector('.pb-slot[data-id="'+t.id+'"]');
        if(slot) slot.scrollIntoView({block:'nearest',inline:'nearest'});
      }
      return true;
    } catch { await load(); return false; }
    finally {busy=false;}
  }
  filter.onchange=()=>{choose();render();};
  $('#pb-search').oninput=()=>data&&render();
  $('#pb-refresh').onclick=load;
  root.addEventListener('submit',async e=>{
    e.preventDefault();
    const form=e.target, f=form.elements;
    if(form.id==='pb-editor'){
      if(await patch(focusTask,{lane:f.lane.value,date:f.date.value,time:f.time.value,minutes:+f.minutes.value})) $('#pb-dialog').close();
      return;
    }
    const lane=form.closest('section').dataset.lane;
    if(form.dataset.saving || !f.title.value.trim()) return;
    const body={title:f.title.value.trim(),project:+f.project.value,owner:data.owner};
    if(lane==='day') Object.assign(body,{date:day,time:f.time.value,minutes:60}); else body.lane=lane;
    const sig=JSON.stringify(body);
    if(sig!==form.dataset.sig){form.dataset.sig=sig;form.dataset.key=crypto.randomUUID();}
    body.key=form.dataset.key; form.dataset.saving='1'; f.title.readOnly=true;
    try {
      const result=await App.fetchJSON('/personal/api/capture/',{method:'POST',body});
      form.dataset.sig=''; f.title.value='';
      if(result.task) changed(result.task); else await load();
      App.toast('ثبت شد','ok');
    } catch {} finally {delete form.dataset.saving; f.title.readOnly=false;f.title.focus();}
  });
  root.addEventListener('click',async e=>{
    const b=e.target.closest('button');
    if(!b || !data)return;
    const t=get(b.closest('article')?.dataset.id);
    if(b.hasAttribute('data-plan')){
      $('#pb-editor').elements.date.value=new Intl.DateTimeFormat('fa-IR-u-nu-latn',{timeZone:'UTC'}).format(new Date(day));
    } else if(b.hasAttribute('data-step')){
      const step=+b.dataset.step;
      day=step?new Date(Date.parse(day)+step*86400000).toISOString().slice(0,10):data.today;
      render();
    } else if(b.hasAttribute('data-hour')){
      const f=$('[data-lane="day"] form').elements;
      f.time.value=clock(+b.dataset.hour*60);f.title.focus();
    } else if(b.hasAttribute('data-open')) window.openTask(t.id);
    else if(b.hasAttribute('data-edit')){
      focusTask=t;
      const f=$('#pb-editor').elements;
      $('#pb-dialog b').textContent=t.title;
      f.lane.value=t.lane;f.time.value=t.time;f.minutes.value=t.minutes||60;f.date.value=t.label||'';
      $('#pb-dialog').showModal();
    } else if(b.hasAttribute('data-done')){
      try {await App.fetchJSON('/tasks/api/'+t.id+'/status/',{method:'PATCH',body:{status:'done'}});await load();window.Calendar?.refreshAll();} catch {}
    }
  });
  root.ondragstart=e=>{
    const a=e.target.closest('article');
    if(!a)return;
    drag=get(a.dataset.id); e.dataTransfer.setData('text/plain',drag.title);
  };
  root.ondragover=e=>{if(drag && e.target.closest('[data-lane]')) e.preventDefault();};
  root.ondragend=()=>{drag=null;};
  root.ondrop=e=>{
    const lane=e.target.closest('[data-lane]')?.dataset.lane;
    if(!lane||!drag)return;
    e.preventDefault();
    if(lane==='day' && e.target.closest('.pb-hours')){
      const m=Math.max(0,Math.min(1425,Math.round((e.clientY-$('.pb-hours').getBoundingClientRect().top)/18)*15));
      patch(drag,{date:day,time:clock(m),minutes:drag.minutes||60});
    } else if(lane!=='day' && lane!==drag.lane) patch(drag,{lane});
    drag=null;
  };
  root.addEventListener('pointerdown',e=>{
    if(!e.target.matches('.pb-slot i'))return;
    e.preventDefault();
    const handle=e.target,a=handle.parentNode,t=get(a.dataset.id),y=e.clientY;
    let minutes=t.minutes||60;
    a.draggable=false;handle.setPointerCapture(e.pointerId);
    handle.onpointermove=ev=>{
      minutes=Math.max(15,Math.min(1440,Math.round(((t.minutes||60)+(ev.clientY-y)/1.2)/15)*15));
      a.style.height=minutes*1.2+'px';
      a.querySelector('small').textContent=fa(minutes)+' دقیقه';
    };
    handle.onpointerup=()=>{handle.onpointermove=null;a.draggable=true;patch(t,{minutes});};
    handle.onpointercancel=render;
  });
  window.addEventListener('personal:refresh',load);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden && !busy)load();});
  window.addEventListener('pageshow',e=>{if(e.persisted)load();});
  load();
})();
