function findScopeChain() {
  const roots = [];
  const domNodes = [
    document.getElementById("root"),
    document.body,
    document.documentElement,
    ...Array.from(document.querySelectorAll("*")).slice(0, 10000),
  ].filter(Boolean);
  for (const node of domNodes) {
    for (const key of Object.keys(node)) {
      if (key.startsWith("__reactContainer$") || key.startsWith("__reactFiber$")) {
        const fiber = node[key];
        if (fiber) roots.push(fiber);
      }
    }
  }
  if (globalThis.__codexRoot?._internalRoot?.current) {
    roots.push(globalThis.__codexRoot._internalRoot.current);
  }

  const stack = roots;
  const seenFibers = new Set();
  let best = null;
  let bestScore = -1;

  function consider(value) {
    if (!(value instanceof Map)) return;
    const nodes = Array.from(value.values());
    const signalNodeCount = nodes.filter((node) => node?.familyBindings && node?.store).length;
    if (signalNodeCount === 0) return;
    const hasQueryClient = nodes.some((node) => node?.queryClient);
    const score = signalNodeCount * 10 + value.size + (hasQueryClient ? 100 : 0);
    if (score > bestScore) {
      best = value;
      bestScore = score;
    }
  }

  function scanObject(value, depth, seenObjects) {
    if (!value || typeof value !== "object" || depth > 3 || seenObjects.has(value)) return;
    seenObjects.add(value);
    consider(value);
    if (value instanceof Map) return;
    for (const key of Object.keys(value).slice(0, 80)) {
      if (key === "return" || key === "child" || key === "sibling" || key === "alternate" || key === "stateNode") {
        continue;
      }
      try {
        scanObject(value[key], depth + 1, seenObjects);
      } catch {
        // Ignore getters from React internals.
      }
    }
  }

  while (stack.length > 0) {
    const fiber = stack.pop();
    if (!fiber || seenFibers.has(fiber)) continue;
    seenFibers.add(fiber);
    scanObject(fiber.memoizedProps, 0, new Set());
    scanObject(fiber.pendingProps, 0, new Set());
    scanObject(fiber.memoizedState, 0, new Set());
    scanObject(fiber.dependencies, 0, new Set());

    if (fiber.child) stack.push(fiber.child);
    if (fiber.sibling) stack.push(fiber.sibling);
    if (fiber.alternate) stack.push(fiber.alternate);
  }

  if (!best) {
    throw new Error("Could not locate the Codex app scope in the renderer");
  }
  return best;
}

function makeScope(appScopeModule) {
  const chain = findScopeChain();
  const fallbackNode = Array.from(chain.values()).find((node) => node?.store) || Array.from(chain.values())[0];
  const rootScopeId = appScopeModule?.t?.id;
  const rootNode = (rootScopeId && chain.get(rootScopeId)) || fallbackNode;

  function nodeFor(signal) {
    return chain.get(signal?.scope?.id) || rootNode || fallbackNode;
  }

  return {
    get queryClient() {
      return rootNode?.queryClient || fallbackNode?.queryClient || null;
    },
    get(signal, key) {
      const node = nodeFor(signal);
      if (arguments.length >= 2) {
        if (typeof signal?.read === "function") {
          return signal.read(node, chain, key);
        }
        if (typeof signal?.resolve === "function") {
          const binding = signal.resolve(node, chain, key);
          return node.store.get(binding);
        }
      }
      if (typeof signal?.get === "function") {
        return signal.get();
      }
      if (typeof signal?.resolve === "function") {
        const binding = signal.resolve(node, chain);
        return node.store.get(binding);
      }
      throw new Error("Unsupported Codex signal read");
    },
    set(signal, ...args) {
      const node = nodeFor(signal);
      if (typeof signal?.resolve !== "function") {
        throw new Error("Unsupported Codex signal write");
      }
      const binding = args.length > 1 ? signal.resolve(node, chain, args[0]) : signal.resolve(node, chain);
      const values = args.length > 1 ? args.slice(1) : args;
      return node.store.set(binding, ...values);
    },
    read(signal, key) {
      return this.get(signal, key);
    },
  };
}

