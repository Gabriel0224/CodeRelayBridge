"""Local Windows Store compatibility for the identified 26.1209.5187 release."""
from functools import lru_cache
import hashlib
from pathlib import Path
import sys
import psutil
PACKAGE = 'OpenAI.Codex_26.1209.5187.0_x64__2p2nqsd0c76g0'
ARCHIVE_HASH = '89bee22fac860b7a7787efc288bfec858d3caf77169564dd3026c7862768825d'
NATIVE_HASH = '6a732231385aa268b538dfbb2944224c9d666323a4c0af4f8660f9e07013aadf'

@lru_cache(maxsize=2)
def _verified(path, size, mtime):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest() == ARCHIVE_HASH

def select(c):
    if isinstance(getattr(c, 'state', None), dict):
        c.state.pop('store_1209', None)
    if sys.platform != 'win32' or not hasattr(c, 'process_identity'):
        return False
    pid, start = c.process_identity
    process = psutil.Process(pid)
    exe = Path(process.exe())
    if exe.parent.parent.name.casefold() != PACKAGE.casefold():
        return False
    archive = exe.parent / 'resources' / 'webview.asar'
    info = archive.stat()
    if process.create_time() != start or not _verified(archive, info.st_size, info.st_mtime_ns):
        raise RuntimeError('Codex Windows package does not match the reviewed build')
    c.state['store_1209'] = True
    return True

def bind(c):
    return c.eval('(async()=>{\n        const entry=\'app://-/assets/348410.16b721b2ab.js\';\n        if (![...document.scripts].some(s=>s.src===entry)) throw Error(\'Unexpected renderer entry\');\n        const r=(await import(entry)).__webpack_require__;\n        const anchor=r(\'l00C\').M4, chain=globalThis.__crbEvalScope;\n        const node=chain.get(anchor.scope.id);\n        if(!node||node.token!==anchor.scope||!node.graph) throw Error(\'Native scope mismatch\');\n        const scope=r(\'X2O5\').G(anchor.scope,chain,node);\n        const local=scope.get(anchor,\'local\');\n        if (local.status!==\'ready\'||!local.client?.rpc) throw Error(\'Local desktop is not ready\');\n        const manager=r(\'Dgwo\').V(scope,\'local\');\n        if (![\'sendRequest\',\'getConversation\',\'getCachedThreadSearchSnapshot\',\'startTurn\'].every(k=>typeof manager?.[k]===\'function\'))\n            throw Error(\'Native RPC shape mismatch\');\n        globalThis.__crbRequire=r;\n        globalThis.__crbAccessScope=scope;\n        globalThis.__crbManager=manager;\n        globalThis.__crbBridgeLayout="windows-store-26.1209";\n        return true;\n    })()')
