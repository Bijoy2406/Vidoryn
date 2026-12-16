"""Per-job, authenticated SOCKS5 CONNECT relay for yt-dlp's socks5h transport."""

import asyncio
import secrets
import socket
from contextlib import asynccontextmanager

from policy import Failure, hostname, public_ip


async def resolve(host, port):
    if port not in (80, 443):
        raise Failure("invalid_url")
    try:
        records = await asyncio.get_running_loop().getaddrinfo(
            hostname(host), port, type=socket.SOCK_STREAM
        )
        # Fail closed on mixed DNS answers. Dial only these numeric addresses.
        return list(dict.fromkeys(public_ip(record[4][0]) for record in records))
    except (UnicodeError, ValueError):
        raise Failure("invalid_url") from None
    except OSError:
        raise Failure("network_error") from None


async def connect(host, port):
    for ip in await resolve(host, port):
        try:
            return await asyncio.wait_for(
                asyncio.open_connection(ip, port, flags=socket.AI_NUMERICHOST), 8
            )
        except OSError:
            continue
    raise Failure("network_error")


async def relay(reader, writer):
    while chunk := await reader.read(65536):
        writer.write(chunk)
        await writer.drain()
    writer.write_eof()


async def handshake(reader, writer, secret):
    read = reader.readexactly

    async def field():
        return await read((await read(1))[0])

    if await read(1) != b"\x05" or 2 not in await field():
        raise ValueError
    writer.write(b"\x05\x02")
    if (
        await read(1) != b"\x01"
        or await field() != b"flux"
        or not secrets.compare_digest(await field(), secret)
    ):
        raise ValueError
    writer.write(b"\x01\x00")
    if await read(3) != b"\x05\x01\x00":
        raise ValueError
    kind = (await read(1))[0]
    if kind == 3:
        host = (await field()).decode("ascii")
    elif kind in (1, 4):
        host = socket.inet_ntop(
            socket.AF_INET if kind == 1 else socket.AF_INET6, await read(4 if kind == 1 else 16)
        )
    else:
        raise ValueError
    port = int.from_bytes(await read(2), "big")
    return await connect(host, port)


@asynccontextmanager
async def gateway():
    secret = secrets.token_hex(24)
    active = set()
    failures = set()

    async def handle(reader, writer):
        task = asyncio.current_task()
        active.add(task)
        remote = None
        try:
            source, remote = await asyncio.wait_for(handshake(reader, writer, secret.encode()), 18)
            writer.write(b"\x05\x00\x00\x01" + bytes(6))
            async with asyncio.TaskGroup() as group:
                group.create_task(relay(reader, remote))
                group.create_task(relay(source, writer))
        except Failure as exc:
            failures.add(exc.code)
            writer.write(b"\x05\x02\x00\x01" + bytes(6))
        except (ValueError, OSError, asyncio.IncompleteReadError, ExceptionGroup):
            pass
        finally:
            writer.close()
            if remote:
                remote.close()
            active.discard(task)

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        yield f"socks5h://flux:{secret}@127.0.0.1:{port}", failures
    finally:
        server.close()
        for task in tuple(active):
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
        await server.wait_closed()
