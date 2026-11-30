(()=>{
 const seen=new Set(),fibers=new Set(),found=[];let functions=0;
 function f(v,d=0){if(!v||(typeof v!=='object'&&typeof v!=='function')||seen.has(v)||d>5||seen.size>60000||v instanceof Node||v===window)return;seen.add(v);
 if(typeof v==='function'){functions++;const s=Function.prototype.toString.call(v);if(/\b\w+\.e\(/.test(s)&&s.includes('.bind('))found.push({fn:v,source:s.slice(0,800)});return;}
 if(v instanceof Map||v instanceof Set){for(const x of [...v.values()].slice(0,100))f(x,d+1);return;}
 for(const [k,p]of Object.entries(Object.getOwnPropertyDescriptors(v)).slice(0,100))if('value'in p&&!['return','child','sibling','alternate','stateNode','_owner'].includes(k))f(p.value,d+1);
 }
 let stack=[__codexRoot._internalRoot.current];while(stack.length&&fibers.size<8000){const x=stack.pop();if(!x||fibers.has(x))continue;fibers.add(x);for(const k of ['type','elementType','memoizedProps','memoizedState','dependencies'])f(x[k]);for(const k of ['child','sibling'])if(x[k])stack.push(x[k]);}
 globalThis.__crbLoaderCandidates=found;return{functions,seen:seen.size,found:found.map(x=>x.source).slice(0,8)};
})()
