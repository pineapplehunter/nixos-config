"""Manage host-loopback port forwards for the current Pi sandbox."""

import json
import socket
import sys
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

server = MCPServer("networking")
Port = Annotated[int, Field(strict=True, ge=1024, le=65535)]


def request(operation: str, port: int | None = None):
    command = operation if port is None else f"{operation} {port}"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
            client.settimeout(20)
            client.connect("/run/pi-preview.sock")
            client.sendall(command.encode("ascii"))
            reply = json.loads(client.recv(4096))
    except FileNotFoundError:
        raise ToolError("Start Pi with the sandbox wrapper.") from None
    except (OSError, ValueError):
        raise ToolError("Could not reach the Pi preview broker.") from None
    if "error" in reply:
        raise ToolError(reply["error"])
    return reply["result"]


@server.tool()
def open(port: Port) -> str:
    """Publish this sandbox's TCP port and return its host-local HTTP URL.

    Bind the server to 0.0.0.0 (not 127.0.0.1) inside Pi before publishing.
    The URL is only reachable on the host and expires when wrapped Pi exits.
    Only publish a port when the user wants to access the service.
    """
    return request("open", port)


@server.tool()
def close(port: Port) -> str:
    """Stop forwarding this port without stopping the sandbox server."""
    return request("close", port)


@server.tool()
def close_all() -> str:
    """Stop all port forwards belonging to this Pi instance."""
    return request("close_all")


@server.tool(annotations=ToolAnnotations(read_only_hint=True))
def status() -> dict[str, list[dict[str, int | str]]]:
    """List the forwarded ports and host URLs for this Pi instance."""
    return request("status")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        server.run(transport="stdio")
    else:
        # Local extensions use the same broker without an MCP connection.
        try:
            if sys.argv[1:] == ["status"]:
                print(json.dumps(status()))
            elif len(sys.argv) == 3 and sys.argv[1] in ("open", "close"):
                print(request(sys.argv[1], int(sys.argv[2])))
            else:
                sys.exit(
                    "Usage: pi-networking-mcp "
                    "[status | open PORT | close PORT]"
                )
        except (ToolError, ValueError) as error:
            sys.exit(str(error))
