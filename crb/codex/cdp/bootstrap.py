from pathlib import Path
ROOT = Path(__file__).resolve().parent
import json, uuid

def initialize(c):
    from . import store_1209
    current = store_1209.select(c)
    ready = c.eval("(()=>{const m=globalThis.__crbManager,s=globalThis.__crbAccessScope,r=globalThis.__crbRequire;return typeof r==='function'&&!!r.e&&!!r.m&&typeof s?.get==='function'&&typeof s?.set==='function'&&['sendRequest','getConversation','getCachedThreadSearchSnapshot'].every(k=>typeof m?.[k]==='function')})()")
    if ready and (not current or c.eval('globalThis.__crbBridgeLayout==="windows-store-26.1209"') is True):
        return True

    def props(oid):
        return c.call('Runtime.getProperties', {'objectId': oid, 'ownProperties': True})

    def closure(expr, name, test, assign):
        group = 'crb-bootstrap-' + uuid.uuid4().hex
        try:
            fn = c.call('Runtime.evaluate', {'expression': expr, 'objectGroup': group})['result']['objectId']
            scopes = next((x['value']['objectId'] for x in props(fn)['internalProperties'] if x['name'] == '[[Scopes]]'))
            for scope in props(scopes)['result']:
                val = scope.get('value', {})
                if not val.get('objectId') or 'Global' in val.get('description', ''):
                    continue
                for item in props(val['objectId'])['result']:
                    if item['name'] != name or not item.get('value', {}).get('objectId'):
                        continue
                    res = c.call('Runtime.callFunctionOn', {'objectId': item['value']['objectId'], 'functionDeclaration': 'function(){if(' + test + '){globalThis.' + assign + '=this;return true}return false}', 'returnByValue': True})
                    if res.get('result', {}).get('value'):
                        return
        finally:
            try:
                c.call('Runtime.releaseObjectGroup', {'objectGroup': group})
            except (OSError, RuntimeError):
                pass
        raise RuntimeError('Cannot locate verified closure ' + name)
    c.eval('(async()=>{' + (ROOT / 'scope.js').read_text(encoding='utf-8') + ';globalThis.__crbEvalScope=await findScopeChain();return true})()')
    if current:
        store_1209.bind(c)
        closure('__crbRequire("X6Vn").Oo', 's', 'this.resolve', '__crbModalSignal')
        c.eval((ROOT / 'navigate_probe.js').read_text(encoding='utf-8'))
        return True
    c.eval((ROOT / 'find_loader.js').read_text(encoding='utf-8'))
    if not c.eval('typeof globalThis.__crbRequire==="function"&&!!__crbRequire.e&&!!__crbRequire.m'):
        count = c.eval('__crbLoaderCandidates.length')
        for i in range(count):
            try:
                closure(f'__crbLoaderCandidates[{i}].fn', 'n', 'this.e&&this.m', '__crbRequire')
                break
            except RuntimeError:
                continue
        else:
            raise RuntimeError('No original module loader')
    c.eval("(()=>{const found=[],seen=new Set();function f(v,d=0){if(!v||typeof v!=='object'||seen.has(v)||d>4)return;seen.add(v);if(typeof v.sendRequest==='function'&&typeof v.getThreadAccess==='function')found.push(v);if(v.atom&&typeof v.get==='function'){try{f(v.get(),d+1)}catch{}}if(v instanceof Map||v instanceof Set){for(const a of [...v.values()].slice(0,40))f(a,d+1)}else if(Array.isArray(v)){v.slice(0,30).forEach(a=>f(a,d+1))}else for(const k of ['current','value','manager','registry','appServerRegistry'])if(Object.prototype.hasOwnProperty.call(v,k))f(v[k],d+1)}for(const n of [...__crbEvalScope.values()]){f(n.value);for(const m of [...n.familyBindings.values()])for(const e of [...m.values()])f(e.value)}globalThis.__crbRequestClients=[...new Set(found)];return found.length})()")
    for i in range(c.eval('__crbRequestClients.length')):
        try:
            closure(f'__crbRequestClients[{i}].getThreadAccess', 't', 'this.chain&&this.get&&this.set', '__crbAccessScope')
            break
        except RuntimeError:
            continue
    else:
        raise RuntimeError('No real renderer scope')
    c.eval('globalThis.__crbManager=__crbRequire("Dgwo").V(__crbAccessScope,"local");true')
    closure('__crbRequire("X6Vn").Oo', 's', 'this.resolve', '__crbModalSignal')
    c.eval((ROOT / 'navigate_probe.js').read_text(encoding='utf-8'))
    return True
