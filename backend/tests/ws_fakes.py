"""Fake WebSocket and recording bus for the realtime fan-out tests."""

from __future__ import annotations
import json


class FakeWS:
    def __init__(self):
        self.text: list[str] = []
        self.bytes: list[bytes] = []

    async def send_text(self, m):
        self.text.append(m)

    async def send_bytes(self, b):
        self.bytes.append(b)


class RecordingBus:
    """Stands in for the Redis bus: records publishes, serves presence."""
    active = True

    def __init__(self, presence=None):
        self.published = []
        self.presence = presence

    async def publish(self, kind, payload):
        self.published.append((kind, json.loads(json.dumps(payload))))

    async def presence_add(self, *a):
        pass

    async def presence_remove(self, *a):
        pass

    async def presence_list(self, *a):
        return self.presence

    async def claim(self, *a):
        return True
