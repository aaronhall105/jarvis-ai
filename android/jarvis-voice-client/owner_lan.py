"""Optional home-network bridge. No TLS termination, HTTP parsing or Core bearer token."""

import asyncio
import hashlib
import hmac
import ipaddress
import json
import re
import sys
import time
from pathlib import Path

PORT = 18811


class HomeBridge:
    def __init__(self, config):
        self.home = ipaddress.IPv4Interface(config["home"])
        self.remote = ipaddress.IPv4Address(config["remote"])
        self.origin = config["origin"]
        self.key = bytes.fromhex(config["discovery"])
        if not (
            len(self.key) == 32
            and self.home.network.prefixlen in range(16, 31)
            and any(self.home.network.subnet_of(ipaddress.ip_network(cidr))
                    for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
            and self.remote in ipaddress.ip_network("100.64.0.0/10")
            and re.fullmatch(r"https://[a-z0-9-]+[.][a-z0-9.-]+[.]ts[.]net:18811", self.origin)
        ):
            raise ValueError("Invalid private route")
        self.leases = {}
        self.seen = {}
        self.active = 0

    def sign(self, value):
        return hmac.new(self.key, value, hashlib.sha256).hexdigest().encode("ascii")

    def answer(self, packet, peer):
        if ipaddress.IPv4Address(peer) not in self.home.network or not re.fullmatch(
            rb"J1 [0-9]{10} [0-9a-f]{32} [0-9a-f]{64}", packet
        ):
            return None
        body, signature = packet.rsplit(b" ", 1)
        if not hmac.compare_digest(signature, self.sign(body)):
            return None
        now = time.monotonic()
        self.seen = {n: t for n, t in self.seen.items() if t > now}
        if abs(time.time() - int(body.split()[1])) > 60 or body in self.seen or len(self.seen) >= 512:
            return None
        self.seen[body] = now + 125
        self.leases = {a: t for a, t in self.leases.items() if t > now}
        self.leases[peer] = now + 120
        reply = body + f" {self.origin} {self.home.ip} {self.remote}".encode("ascii")
        return reply + b" " + self.sign(reply)

    async def relay(self, reader, writer):
        peer = writer.get_extra_info("peername")[0]
        if self.leases.get(peer, 0) <= time.monotonic() or self.active >= 12:
            writer.close()
            return
        self.active += 1
        upstream = None
        try:
            # Always connect to the local machine's one private Owner listener.
            other, upstream = await asyncio.wait_for(
                asyncio.open_connection(str(self.remote), PORT), 3
            )

            async def pipe(source, destination):
                while data := await asyncio.wait_for(source.read(32768), 35):
                    destination.write(data)
                    await asyncio.wait_for(destination.drain(), 15)

            tasks = [asyncio.create_task(pipe(reader, upstream)),
                     asyncio.create_task(pipe(other, writer))]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED, timeout=120)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        except (OSError, TimeoutError):
            pass
        finally:
            if upstream is not None:
                upstream.close()
            writer.close()
            self.active -= 1

    async def run(self):
        bridge = self

        class Discovery(asyncio.DatagramProtocol):
            def connection_made(self, transport):
                self.transport = transport

            def datagram_received(self, packet, peer):
                response = bridge.answer(packet, peer[0])
                if response:
                    self.transport.sendto(response, peer)

        loop = asyncio.get_running_loop()
        # Separate unicast and directed broadcast bindings. No wildcard listeners.
        for address in (self.home.ip, self.home.network.broadcast_address):
            await loop.create_datagram_endpoint(Discovery, local_addr=(str(address), PORT))
        server = await asyncio.start_server(self.relay, str(self.home.ip), PORT, backlog=16)
        async with server:
            await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(HomeBridge(json.loads(Path(sys.argv[1]).read_bytes())).run())
