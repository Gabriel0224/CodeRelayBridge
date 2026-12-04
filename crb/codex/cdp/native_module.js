(async()=>{
 const r=globalThis.__crbRequire;
 if(typeof r?.m?.mcZ1==='function')return true;
 if(globalThis.__crbNativeModuleLoad)return globalThis.__crbNativeModuleLoad;
 const load=async()=>{
  const plans=new Map(),started=performance.now();let slice=started,count=0;
  for(const key of Object.keys(r.m)){
   if(++count>60000||performance.now()-started>1500)throw Error('Codex native module discovery budget exceeded');
   const source=Function.prototype.toString.call(r.m[key]);
   // Read the current App's own lazy import plan. Never replay chunk numbers
   // from another build, and never invoke the dynamic tool dispatcher.
   const marker=/\.then\(\w+\.bind\(\w+,["']mcZ1["']\)\)/g;
   for(const match of source.matchAll(marker)){
    const prefix=source.slice(Math.max(0,match.index-1500),match.index);
    const all=prefix.match(/Promise\.all\(\[([^\]]+)\]\)$/);
    const one=prefix.match(/\w+\.e\((\d+)\)$/);
    let ids;
    if(all){
     const body=all[1];
     if(body.replace(/\w+\.e\(\d+\)/g,'').replace(/[\s,]/g,'')!=='')continue;
     ids=[...body.matchAll(/\.e\((\d+)\)/g)].map(m=>Number(m[1]));
    }else if(one)ids=[Number(one[1])];
    if(ids?.length&&ids.length<=16)plans.set(JSON.stringify(ids),ids);
   }
   if(performance.now()-slice>=2){
    await new Promise(resolve=>{const c=new MessageChannel();c.port1.onmessage=()=>{c.port1.close();c.port2.close();resolve()};c.port2.postMessage(0)});
    slice=performance.now();
   }
  }
  if(plans.size!==1)throw Error('原 App 原生工具加载入口已变化，不能猜测模块编号');
  await Promise.all([...plans.values()][0].map(id=>r.e(id)));
  if(typeof r.m.mcZ1!=='function')throw Error('原 App 原生工具模块尚未就绪');
  return true;
 };
 const pending=load();globalThis.__crbNativeModuleLoad=pending;
 try{return await pending}finally{if(globalThis.__crbNativeModuleLoad===pending)delete globalThis.__crbNativeModuleLoad}
})()
