"""Validate export containment and pass a real Unix FD on a private bus."""

import asyncio
import fcntl
import os
import pwd
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from dbus_next import Message, MessageType
from dbus_next.aio import MessageBus
from mcp.server.mcpserver.exceptions import ToolError
from zotero_agent import attachments

KEY = "ATTACH23"


@pytest.mark.parametrize(
    "kind",
    ["outside", "symlink", "symlink-dir", "directory", "missing", "oversize", "remote"],
)
def test_unsafe_or_unavailable_file_never_reaches_portal(kind, tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    directory = storage / KEY
    directory.mkdir(parents=True)
    path = directory / "attachment.pdf"
    url = path.as_uri()
    if kind == "outside":
        url = (tmp_path / ".ssh/id_ed25519").as_uri()
    elif kind == "symlink":
        target = tmp_path / "outside.pdf"
        target.write_bytes(b"not an attachment")
        path.symlink_to(target)
    elif kind == "symlink-dir":
        directory.rmdir()
        directory.symlink_to(tmp_path, target_is_directory=True)
        (tmp_path / path.name).write_bytes(b"not an attachment")
    elif kind == "directory":
        path.mkdir()
    elif kind == "oversize":
        with path.open("wb") as file:
            file.truncate(attachments.MAX_FILE_BYTES + 1)
    elif kind == "remote":
        url = "file://elsewhere.example/outside.pdf"
    monkeypatch.setenv("ZOTERO_STORAGE_DIRECTORY", str(storage))
    add = AsyncMock()
    monkeypatch.setattr(attachments, "portal_add", add)
    with pytest.raises(ToolError) as error:
        attachments.export_file(url, KEY)
    assert str(tmp_path) not in str(error.value)
    add.assert_not_awaited()


def test_documents_portal_fd_roundtrip(tmp_path):
    env = dict(os.environ)
    command = ["dbus-run-session"]
    if config := env.get("ZOTERO_TEST_DBUS_CONFIG"):
        command.append(f"--config-file={config}")
    try:
        pwd.getpwuid(os.getuid())
    except KeyError:
        passwd, group = tmp_path / "passwd", tmp_path / "group"
        passwd.write_text(f"test:x:{os.getuid()}:{os.getgid()}:test:/tmp:/bin/sh\n")
        group.write_text(f"test:x:{os.getgid()}:\n")
        env.update(NSS_WRAPPER_PASSWD=str(passwd), NSS_WRAPPER_GROUP=str(group))
        env["LD_PRELOAD"] = env["ZOTERO_TEST_NSS_WRAPPER"]
    subprocess.run(
        [*command, "--", sys.executable, __file__, str(tmp_path)],
        env=env,
        check=True,
        timeout=15,
    )


async def roundtrip(storage, path):
    bus = await MessageBus(negotiate_unix_fd=True).connect()
    seen = []

    def receive(message):
        if message.message_type != MessageType.METHOD_CALL:
            return None
        assert (message.path, message.interface, message.member) == (
            attachments.PORTAL_PATH,
            attachments.PORTAL,
            "AddFull",
        )
        assert message.signature == "ahusas"
        assert message.body == [[0], 0, attachments.APP_ID, ["read"]]
        (fd,) = message.unix_fds
        try:
            assert (
                fcntl.fcntl(fd, fcntl.F_GETFL) & (os.O_PATH | os.O_ACCMODE)
                == os.O_RDONLY
            )
            assert os.read(fd, 128) == b"attachment fixture"
        finally:
            os.close(fd)
        seen.append(message.member)
        return Message.new_method_return(message, "asa{sv}", [["grant-2"], {}])

    bus.add_message_handler(receive)
    await bus.request_name(attachments.PORTAL)
    try:
        os.environ["ZOTERO_STORAGE_DIRECTORY"] = str(storage)
        exported = await asyncio.to_thread(attachments.export_file, path.as_uri(), KEY)
        assert exported == "/run/flatpak/doc/grant-2/fixture.pdf"
        assert seen == ["AddFull"]
    finally:
        bus.disconnect()
        await bus.wait_for_disconnect()


if __name__ == "__main__":
    storage = Path(sys.argv[1])
    path = storage / KEY / "fixture.pdf"
    path.parent.mkdir()
    path.write_bytes(b"attachment fixture")
    asyncio.run(roundtrip(storage, path))
