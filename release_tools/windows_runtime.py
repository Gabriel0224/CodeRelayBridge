"""Record required Microsoft runtime versions before removing app-local copies."""
import json
from pathlib import Path
from desktop_client.windows_runtime import is_runtime_library, validate_policy, version_tuple

def pe_version(path):
    import pefile
    binary = pefile.PE(str(path), fast_load=False)
    try:
        if binary.FILE_HEADER.Machine != 34404:
            raise ValueError('Microsoft runtime dependency is not x64')
        data = binary.VS_FIXEDFILEINFO[0]
        return (data.FileVersionMS >> 16, data.FileVersionMS & 65535, data.FileVersionLS >> 16, data.FileVersionLS & 65535)
    finally:
        binary.close()

def collect_policy(binaries, *, read_version=None, source=None):
    read_version = read_version or pe_version
    required, versions, kept = (set(), [], [])
    for row in binaries:
        name = Path(row[0]).name
        if is_runtime_library(name):
            required.add(name.lower())
            versions.append(version_tuple(list(read_version(Path(row[1])))))
        else:
            kept.append(row)
    if not required:
        raise ValueError('No Microsoft runtime dependencies found; native build must be reviewed')
    redist = source or json.loads(Path(__file__).with_name('windows-runtime-source.json').read_text(encoding='utf-8'))
    policy = {'schema': 1, 'deployment': 'microsoft-redist', 'architecture': 'x64', 'minimumVersion': list(max(versions)), 'libraries': sorted(required), 'redistributable': redist}
    return (kept, validate_policy(policy))

def inno_definitions(policy):
    policy = validate_policy(policy)
    a, b, c, d = policy['minimumVersion']
    redist = policy['redistributable']
    return ['/DVCNames=' + ';'.join(policy['libraries']), '/DVCVersionMS=' + str(a << 16 | b), '/DVCVersionLS=' + str(c << 16 | d), '/DVCVersion=' + '.'.join(map(str, policy['minimumVersion'])), '/DVCRedistURL=' + redist['url'], '/DVCRedistSHA=' + redist['sha256']]
