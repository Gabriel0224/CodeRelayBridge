(async()=>{
 if(typeof globalThis.__crbRequire==='function'&&__crbRequire.e&&__crbRequire.m)return {cached:true};
 const seen=new WeakSet(),fibers=new WeakSet(),found=[],objects=[];
 let count=0,fiberCount=0,functions=0,slice=performance.now();const started=slice;
 const stack=[(globalThis.__codexRoot?._internalRoot?.current||globalThis.__crbReactRoot)];
 const yieldSlice=async()=>{if(performance.now()-slice<2)return;await new Promise(resolve=>{const c=new MessageChannel();c.port1.onmessage=()=>{c.port1.close();c.port2.close();resolve()};c.port2.postMessage(0)});slice=performance.now()};
 while(stack.length||objects.length){
  if(count>60000||fiberCount>8000||performance.now()-started>1500){if(found.length)break;throw Error('Codex loader discovery budget exceeded');}
  if(objects.length){
   const [v,d]=objects.pop();
   if(!v||(typeof v!=='object'&&typeof v!=='function')||seen.has(v)||d>5||v instanceof Node||v===window)continue;
   seen.add(v);count++;
   if(typeof v==='function'){functions++;const source=Function.prototype.toString.call(v);if(/\b\w+\.e\(/.test(source)&&source.includes('.bind('))found.push({fn:v,source:source.slice(0,800)})}
   else if(v instanceof Map||v instanceof Set){let i=0;for(const value of v.values()){if(i++>=100)break;objects.push([value,d+1])}}
   else{const keys=Array.isArray(v)?Array.from({length:Math.min(v.length,30)},(_,i)=>String(i)):Object.keys(v).slice(0,100);for(const k of keys){if(['return','child','sibling','alternate','stateNode','_owner'].includes(k))continue;const p=Object.getOwnPropertyDescriptor(v,k);if(p&&'value'in p)objects.push([p.value,d+1])}}
  }else{
   const f=stack.pop();if(!f||fibers.has(f))continue;fibers.add(f);fiberCount++;
   for(const k of ['type','elementType','memoizedProps','memoizedState','dependencies'])objects.push([f[k],0]);for(const k of ['child','sibling'])if(f[k])stack.push(f[k]);
  }
  await yieldSlice();
 }
 globalThis.__crbLoaderCandidates=found;return {functions,seen:count,candidates:found.length};
})()
