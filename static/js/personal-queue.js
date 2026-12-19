// Shared by the capture page and the service worker. Never persist credentials.
const CaptureQueue = (() => {
  const url='/personal/api/capture/';
  function store(op) {
    return new Promise((resolve,reject)=>{
      const req=indexedDB.open('personal-capture-v1',1);
      req.onupgradeneeded=()=>req.result.createObjectStore('outbox',{keyPath:'key'});
      req.onerror=()=>reject(req.error);
      req.onsuccess=()=>{
        const db=req.result;
        const tx=db.transaction('outbox','readwrite');
        const result=op(tx.objectStore('outbox'));
        tx.oncomplete=()=>{db.close();resolve(result.result);};
        tx.onabort=()=>{db.close();reject(tx.error);};
      };
    });
  }
  async function config(){
    const res=await fetch(url,{cache:'no-store',redirect:'error'});
    if(!res.ok) throw Error('ابتدا وارد حساب اصلی شوید');
    return res.json();
  }
  async function send(item,cfg){
    if(item.owner!==cfg.owner)throw Error('حساب تغییر کرده است');
    const res=await fetch(url,{method:'POST',redirect:'error',headers:{
      'Content-Type':'application/json','X-CSRFToken':cfg.csrf},body:JSON.stringify(item)});
    if(!res.ok){
      const err=await res.json().catch(()=>({}));
      throw Error(err.detail||'ثبت ناموفق بود');
    }
    const result=await res.json();
    if(!result.id)throw Error('پاسخ نامعتبر');
    return result;
  }
  async function flush(cfg){
    const rows=await store(s=>s.getAll());
    if(!rows.length)return 0;
    cfg=cfg||await config();
    let count=0, failure;
    for(const row of rows.filter(r=>r.owner===cfg.owner)){
      try {await send(row,cfg);await store(s=>s.delete(row.key));count++;}
      catch(err){failure=err;}
    }
    if(failure) throw failure;
    return count;
  }
  return {config,send,flush,add:item=>store(s=>s.put(item)),pending:async owner=>(await store(s=>s.getAll())).filter(r=>r.owner===owner).length};
})();
