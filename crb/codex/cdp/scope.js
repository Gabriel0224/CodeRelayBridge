async function findScopeChain({force = false} = {}) {
  const cached = globalThis.__crbAccessScope?.chain ?? globalThis.__crbEvalScope;
  const own = (object, key) => Object.getOwnPropertyDescriptor(object, key)?.value;
  const scopeScore = value => {
    if (!(value instanceof Map)) return -1;
    let nodes;
    try {
      // A scope chain has a few scope nodes, never the contents of a chat.
      if (value.size > 256) return -1;
      nodes = [...Map.prototype.values.call(value)];
    } catch { return -1; }
    const signals = nodes.filter(node => node && typeof node === 'object' && own(node, 'familyBindings') && (own(node, 'store') || (own(node, 'graph') && own(node, 'signalBindings'))));
    if (!signals.length) return -1;
    return signals.length * 10 + value.size + (signals.some(node => own(node, 'queryClient')) ? 100 : 0);
  };
  if (!force && scopeScore(cached) >= 0) return cached;
  if (globalThis.__crbScopeSearch) return globalThis.__crbScopeSearch;
  const search = async () => {
    const started = performance.now();
    const stats = {fibers: 0, objects: 0, yields: 0, maxSliceMs: 0};
    globalThis.__crbScopeSearchStats = stats;
    let sliceStart = started, best = null, bestScore = -1;
    const yieldSlice = async () => {
      const elapsed = performance.now() - sliceStart;
      if (elapsed < 2) return;
      stats.maxSliceMs = Math.max(stats.maxSliceMs, elapsed);
      stats.yields++;
      await new Promise(resolve => {
        const channel = new MessageChannel();
        channel.port1.onmessage = () => { channel.port1.close(); channel.port2.close(); resolve(); };
        channel.port2.postMessage(0);
      });
      sliceStart = performance.now();
    };
    const fibers = [], seenFibers = new WeakSet(), seenObjects = new WeakMap();
    const root = globalThis.__codexRoot?._internalRoot?.current;
    if (root) { globalThis.__crbReactRoot = root; fibers.push(root); }
    else {
      // Recover the React root from a bounded DOM walk, not every DOM node.
      const walker = document.createTreeWalker(document.documentElement, 1);
      for (let node = walker.currentNode, count = 0; node && count < 200; node = walker.nextNode(), count++) {
        for (const key of Object.keys(node)) {
          if (!key.startsWith('__reactContainer$') && !key.startsWith('__reactFiber$')) continue;
          let fiber = own(node, key);
          const ancestors = new Set();
          while (fiber?.return && !ancestors.has(fiber) && ancestors.size < 100) { ancestors.add(fiber); fiber = fiber.return; }
          if (fiber) { globalThis.__crbReactRoot = fiber; fibers.push(fiber); }
        }
        if (fibers.length) break;
        await yieldSlice();
      }
    }
    const objects = [];
    while (fibers.length || objects.length) {
      if (stats.fibers > 20000 || stats.objects > 64000 || performance.now() - started > 1500) {
        throw new Error('Codex scope discovery budget exceeded');
      }
      if (objects.length) {
        const [value, depth] = objects.pop();
        if (!value || typeof value !== 'object' || depth > 3 || seenObjects.has(value) && seenObjects.get(value) <= depth) continue;
        seenObjects.set(value, depth); stats.objects++;
        const score = scopeScore(value);
        if (score > bestScore) { best = value; bestScore = score; }
        if (score >= 100) break;
        if (!(value instanceof Map)) {
          const keys = Array.isArray(value) ? Array.from({length: Math.min(value.length, 32)}, (_, i) => String(i)) : Object.keys(value).slice(0, 64);
          for (const key of keys) {
            if (['return', 'child', 'sibling', 'alternate', 'stateNode', '_owner'].includes(key)) continue;
            try { const descriptor = Object.getOwnPropertyDescriptor(value, key); if (descriptor && 'value' in descriptor) objects.push([descriptor.value, depth + 1]); } catch {}
          }
        }
      } else {
        const fiber = fibers.pop();
        if (!fiber || typeof fiber !== 'object' || seenFibers.has(fiber)) continue;
        seenFibers.add(fiber); stats.fibers++;
        for (const key of ['memoizedProps', 'pendingProps', 'memoizedState', 'dependencies']) objects.push([fiber[key], 0]);
        if (fiber.child) fibers.push(fiber.child);
        if (fiber.sibling) fibers.push(fiber.sibling);
        if (fiber.alternate) fibers.push(fiber.alternate);
      }
      await yieldSlice();
    }
    stats.maxSliceMs = Math.max(stats.maxSliceMs, performance.now() - sliceStart);
    stats.elapsedMs = performance.now() - started;
    if (!best) throw new Error('Could not locate the Codex app scope in the renderer');
    globalThis.__crbEvalScope = best;
    return best;
  };
  const pending = search();
  globalThis.__crbScopeSearch = pending;
  try { return await pending; }
  finally { if (globalThis.__crbScopeSearch === pending) delete globalThis.__crbScopeSearch; }
}
