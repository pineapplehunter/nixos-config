"""Share one downloaded Zotero file with Pi through the Documents portal."""

import asyncio
import os
import re
import stat
from pathlib import Path
from urllib.parse import unquote, urlsplit

from dbus_next import Message, MessageType
from dbus_next.aio import MessageBus
from mcp.server.mcpserver.exceptions import ToolError

APP_ID = "io.github.pineapplehunter.Pi"
PORTAL = "org.freedesktop.portal.Documents"
PORTAL_PATH = "/org/freedesktop/portal/documents"
MAX_FILE_BYTES = 64 * 1024 * 1024


async def portal_add(fd: int) -> str:
    bus = await MessageBus(negotiate_unix_fd=True).connect()
    try:
        reply = await bus.call(
            Message(
                destination=PORTAL,
                path=PORTAL_PATH,
                interface=PORTAL,
                member="AddFull",
                signature="ahusas",
                # Don't reuse an existing document or persist this grant.
                body=[[0], 0, APP_ID, ["read"]],
                unix_fds=[fd],
            )
        )
        if (
            reply.message_type != MessageType.METHOD_RETURN
            or reply.signature != "asa{sv}"
        ):
            raise ToolError("The Documents portal could not export the attachment.")
        ids = reply.body[0]
        if len(ids) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]+", ids[0]):
            raise ToolError("The Documents portal returned an invalid export ID.")
        return ids[0]
    finally:
        bus.disconnect()
        await bus.wait_for_disconnect()


async def share(fd: int) -> str:
    try:
        return await asyncio.wait_for(portal_add(fd), timeout=5)
    except ToolError:
        raise
    except Exception:  # noqa: BLE001 - keep bus diagnostics off the MCP connection
        raise ToolError("The Documents portal is unavailable or timed out.") from None


def export_file(url: str, key: str) -> str:
    storage = Path(
        os.environ.get("ZOTERO_STORAGE_DIRECTORY", str(Path.home() / "Zotero/storage"))
    )
    parsed = urlsplit(url)
    if parsed.scheme != "file" or parsed.netloc or parsed.query or parsed.fragment:
        raise ToolError("Zotero did not return a local attachment file.")
    path = Path(unquote(parsed.path, errors="strict"))
    directory = storage / key
    if not storage.is_absolute() or path.parent != directory or path.name == "..":
        raise ToolError(
            "Attachment is outside the configured Zotero storage directory."
        )

    # Resolve only a basename inside the approved item directory. O_PATH lets
    # us reject symlinks and special files without opening them for I/O.
    flags = os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        parent_fd = os.open(directory, flags | os.O_DIRECTORY)
        try:
            fd = os.open(path.name, flags, dir_fd=parent_fd)
        finally:
            os.close(parent_fd)
    except FileNotFoundError:
        raise ToolError(
            "Attachment is not downloaded. Open it in Zotero first."
        ) from None
    except OSError:
        raise ToolError("Could not open the attachment in Zotero storage.") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ToolError("Only regular attachment files can be exported.")
        if info.st_size > MAX_FILE_BYTES:
            raise ToolError("The attachment exceeds the 64 MiB export limit.")
        # The portal rejects O_PATH descriptors opened with O_NOFOLLOW.
        # Reopen the checked inode, not the replaceable filesystem path.
        read_fd = os.open(f"/proc/self/fd/{fd}", os.O_RDONLY | os.O_CLOEXEC)
        try:
            document_id = asyncio.run(share(read_fd))
        finally:
            os.close(read_fd)
        return f"/run/flatpak/doc/{document_id}/{path.name}"
    finally:
        os.close(fd)
