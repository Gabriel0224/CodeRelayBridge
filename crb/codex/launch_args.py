"""Local-only Codex connection arguments shared by launch and account changes."""
CODEX_CONNECTION_ARGS = ('--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0')

def codex_launch_args(arguments=(), *, retain_port=False):
    """Keep App options, replace debug options, and respect the -- separator.

    A restart may retain the original App's local port so another local
    integration does not lose it. New launches use an OS-assigned port.
    """
    arguments = list(arguments)
    boundary = arguments.index('--') if '--' in arguments else len(arguments)
    options, positional = (arguments[:boundary], arguments[boundary:])
    kept, ports = ([], [])
    index = 0
    while index < len(options):
        value = options[index]
        name, separator, supplied = value.partition('=')
        if name in ('--remote-debugging-address', '--remote-debugging-port'):
            if not separator:
                supplied = options[index + 1] if index + 1 < len(options) else ''
                if supplied and (not supplied.startswith('--')):
                    index += 1
            if name == '--remote-debugging-port':
                try:
                    port = int(supplied)
                    if 0 <= port <= 65535:
                        ports.append(port)
                except ValueError:
                    pass
        else:
            kept.append(value)
        index += 1
    port = ports[0] if retain_port and len(set(ports)) == 1 else 0
    return [*kept, CODEX_CONNECTION_ARGS[0], f'--remote-debugging-port={port}', *positional]
