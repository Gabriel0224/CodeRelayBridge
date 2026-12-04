(async()=>{
 if(typeof globalThis.__crbNativeNavigator?.push==='function')return {found:true,cached:true};
 const q=[(globalThis.__codexRoot?._internalRoot?.current||globalThis.__crbReactRoot)],seen=new WeakSet();let count=0,slice=performance.now();
 while(q.length&&count<3000){
  const n=q.pop();if(!n||seen.has(n))continue;seen.add(n);count++;
  const v=n.memoizedProps?.value;if(v?.navigator&&typeof v.navigator.push==='function'){globalThis.__crbNativeNavigator=v.navigator;return {found:true}}
  if(n.child)q.push(n.child);if(n.sibling)q.push(n.sibling);
  if(performance.now()-slice>=2){await new Promise(resolve=>{const c=new MessageChannel();c.port1.onmessage=()=>{c.port1.close();c.port2.close();resolve()};c.port2.postMessage(0)});slice=performance.now()}
 }
 return {found:false};
})()
