// Keep the original App's native queue read subscription alive for a short lease.
// Background chats have no mounted composer to subscribe on CRB's behalf.
(()=>{
 const r=__crbRequire,s=__crbAccessScope,id=THREAD_ID,identity=JSON.stringify(s.get(r("SPnB").chatGptAuthenticatedAccountId$));
 const watches=globalThis.__crbQueueReads??=new Map();
 if(globalThis.__crbQueueReadIdentity!==identity){
  for(const item of watches.values()){clearTimeout(item.timer);item.dispose();}
  watches.clear();globalThis.__crbQueueReadIdentity=identity;
 }
 let item=watches.get(id);
 if(!item){
  const key={hostId:"local",threadId:id};
  item={dispose:s.watch(({get})=>get(r("MYVk").Ax,key)),timer:null};watches.set(id,item);
 }
 clearTimeout(item.timer);
 item.timer=setTimeout(()=>{if(watches.get(id)===item){item.dispose();watches.delete(id);}},12000);
 const value=s.get(r("MYVk").vu,{hostId:"local",threadId:id});
 return {ready:value.isCurrent===true,messages:value.messages??[]};
})()
