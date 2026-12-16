"""Local Windows diagnostic transport shared by both stdio entry points."""
import asyncio
import json
import os

PREFIX = 'DDMonitorCE-diagnostics-'


class UnsupportedAction(ValueError):
    """This host did not recognize the requested protocol fields."""


async def request(pid, action, **args):
    response = await pipe_request(pid, dict(protocol=1, mode='host-mcp', action=action, **args))
    return response['result']


async def pipe_request(pid, payload, timeout=15):
    if type(pid) is not int or pid <= 0:
        raise ValueError('Invalid host PID')
    reader = asyncio.StreamReader(limit=1024 * 1024)
    protocol = asyncio.StreamReaderProtocol(reader)
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(timeout):
            transport, _ = await loop.create_pipe_connection(lambda: protocol, rf'\\.\pipe\{PREFIX}{pid}')
            try:
                transport.write(json.dumps(payload).encode('utf-8') + b'\n')
                line = await reader.readline()
                if line and json.loads(line).get('status') == 'armed':
                    line = await reader.readline()
            finally:
                transport.close()
    except TimeoutError as error:
        raise ValueError('Host timed out. Read state before retrying an action.') from error
    except PermissionError as error:
        raise ValueError('Windows denied access to the host pipe. Check the host and client user contexts.') from error
    except OSError as error:
        raise ValueError('Host pipe unavailable. Refresh list_instances.') from error
    if not line:
        raise ValueError('Host disconnected before replying')
    response = json.loads(line)
    if response.get('status') != 'complete':
        reason = response.get('reason', 'unknown-error')
        if reason == 'invalid-request':
            raise UnsupportedAction('Host rejected the request. Restart an updated host for MCP support.')
        raise ValueError(reason)
    return response


def instances():
    return {'pids': sorted(int(name[len(PREFIX):]) for name in os.listdir('//./pipe/')
                           if name.startswith(PREFIX) and name[len(PREFIX):].isdigit())}
