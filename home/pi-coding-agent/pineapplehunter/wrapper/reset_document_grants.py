"""Revoke Pi's document portal grants once per Linux boot, on the host."""

import asyncio
import os
from pathlib import Path

from dbus_next import DBusError, Message, MessageType
from dbus_next.aio import MessageBus

APP_ID = "io.github.pineapplehunter.Pi"
PORTAL = "org.freedesktop.portal.Documents"
PORTAL_PATH = "/org/freedesktop/portal/documents"
PERMISSIONS = ["read", "write", "grant-permissions", "delete"]


async def reset(state_directory: Path, boot_id: str) -> None:
    stamp = state_directory / "boot-id"
    if stamp.exists() and stamp.read_text().strip() == boot_id:
        return

    bus = await MessageBus().connect()

    async def call(member, signature, body):
        reply = await bus.call(Message(
            destination=PORTAL,
            path=PORTAL_PATH,
            interface=PORTAL,
            member=member,
            signature=signature,
            body=body,
        ))
        if reply.message_type == MessageType.ERROR:
            raise DBusError._from_message(reply)
        return reply.body

    try:
        try:
            documents, = await call("List", "s", [APP_ID])
        except DBusError as error:
            if error.type == "org.freedesktop.DBus.Error.ServiceUnknown":
                # Headless sessions need not install the Documents portal.
                return
            raise
        for document_id in documents:
            await call("RevokePermissions", "ssas", [
                document_id, APP_ID, PERMISSIONS,
            ])
        stamp.write_text(boot_id + "\n")
        print(f"Revoked Pi access to {len(documents)} document portal entries")
    finally:
        bus.disconnect()
        await bus.wait_for_disconnect()


if __name__ == "__main__":
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    asyncio.run(reset(Path(os.environ["STATE_DIRECTORY"]), boot))
