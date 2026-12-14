"""Exercise the MCP tools with offline Zotero Local API fixtures."""

import asyncio
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError
from zotero_agent import attachments, server

ATTACHMENT = "ATTACH23"
PREFIX = "/api/users/0"
ATTACHMENT_RECORD = {
    "data": {"key": ATTACHMENT, "itemType": "attachment", "linkMode": "imported_file"}
}


def call(name, **args):
    return asyncio.run(server.mcp.call_tool(name, args)).structured_content


@pytest.fixture
def local(monkeypatch):
    monkeypatch.delenv("ZOTERO_LIBRARY_ID", raising=False)
    monkeypatch.delenv("ZOTERO_LIBRARY_TYPE", raising=False)
    seen = []
    respond = Mock()

    def handle(request):
        assert request.method == "GET"
        assert (request.url.scheme, request.url.host, request.url.port) == (
            "http",
            "127.0.0.1",
            23119,
        )
        assert request.headers["Zotero-API-Version"] == "3"
        assert (
            "Zotero-API-Key" not in request.headers
            and "Authorization" not in request.headers
        )
        seen.append(request.url)
        return respond(request)

    client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: client(transport=httpx.MockTransport(handle), **kw),
    )
    server.library.cache_clear()
    yield seen, respond
    if server.library.cache_info().currsize:
        server.library().close()
    server.library.cache_clear()


def test_query_returns_raw_json_and_next_link(local):
    seen, respond = local
    data = [ATTACHMENT_RECORD, {"data": {"itemType": "note", "note": "Example note"}}]
    next_url = f"{server.ORIGIN}{PREFIX}/items?limit=2&start=2"
    respond.side_effect = [
        httpx.Response(200, json=data, headers={"Link": f'<{next_url}>; rel="next"'}),
        httpx.Response(200, json=[]),
    ]
    result = call("query", url="items?limit=2&q=two%20words")
    assert result == {"data": data, "next": "items?limit=2&start=2"}
    assert seen[0].path == f"{PREFIX}/items"
    assert dict(seen[0].params) == {"limit": "2", "q": "two words"}
    assert call("query", url=result["next"]) == {"data": []}
    assert str(seen[1]) == next_url


def test_query_returns_text(local):
    seen, respond = local
    respond.return_value = httpx.Response(200, text="@article{test}")
    assert call("query", url="items?format=bibtex") == {"data": "@article{test}"}
    assert seen[0].path == f"{PREFIX}/items"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/api/users/0/items",
        "//example.org/api/users/0/items",
        f"{server.ORIGIN}{PREFIX}/items",
        f"{PREFIX}/items",
        "../1/items",
        "%2e%2e/1/items",
    ],
)
def test_query_rejects_urls_outside_library(local, url):
    with pytest.raises(
        ToolError, match="relative Zotero URL|configured Zotero library"
    ):
        call("query", url=url)
    assert not local[0]


def test_group_requires_explicit_library_id(local, monkeypatch):
    seen, respond = local
    monkeypatch.setenv("ZOTERO_LIBRARY_TYPE", "group")
    with pytest.raises(ToolError, match="library configuration"):
        call("query", url="collections")
    assert not seen
    monkeypatch.setenv("ZOTERO_LIBRARY_ID", "42")
    respond.return_value = httpx.Response(200, json=[])
    assert call("query", url="collections") == {"data": []}
    assert seen[-1].path == "/api/groups/42/collections"


@pytest.mark.parametrize(
    ("status", "text"),
    [
        (403, "Local API is enabled"),
        (404, "endpoint not found"),
        (302, "request failed"),
    ],
)
def test_api_errors_safe_and_redirects_never_followed(local, status, text):
    seen, respond = local
    respond.return_value = httpx.Response(
        status,
        text="private error text",
        headers={"Location": "https://never-follow.example/"},
    )
    with pytest.raises(ToolError, match=text) as error:
        call("query", url="items/top")
    assert "private error text" not in str(error.value) and len(seen) == 1


def test_query_limits_responses(local, monkeypatch):
    _, respond = local
    respond.return_value = httpx.Response(
        200, content=b"binary", headers={"Content-Type": "application/pdf"}
    )
    with pytest.raises(ToolError, match="Use export_attachment"):
        call("query", url="items/ATTACH23/file")
    monkeypatch.setattr(server, "MAX_BODY_BYTES", 8)
    respond.return_value = httpx.Response(200, text="a long response")
    with pytest.raises(ToolError, match="smaller limit"):
        call("query", url="items")


def test_export_returns_only_portal_path(local, monkeypatch, tmp_path):
    seen, respond = local
    monkeypatch.setenv("ZOTERO_STORAGE_DIRECTORY", str(tmp_path))
    file = tmp_path / ATTACHMENT / "Figure 1.png"
    file.parent.mkdir()
    file.write_bytes(b"fixture")
    share = AsyncMock(return_value="grant-1")
    monkeypatch.setattr(attachments, "share", share)
    respond.side_effect = [
        httpx.Response(200, json=ATTACHMENT_RECORD),
        httpx.Response(200, text=file.as_uri()),
    ]
    assert call("export_attachment", attachment_key=ATTACHMENT) == {
        "attachment_key": ATTACHMENT,
        "path": "/run/flatpak/doc/grant-1/Figure 1.png",
    }
    assert seen[-1].path == f"{PREFIX}/items/{ATTACHMENT}/file/view/url"
    share.assert_awaited_once()


def test_export_rejects_linked_file_before_resolving_path(local):
    seen, respond = local
    respond.return_value = httpx.Response(
        200, json={"data": ATTACHMENT_RECORD["data"] | {"linkMode": "linked_file"}}
    )
    with pytest.raises(ToolError, match="Only Zotero-stored attachments"):
        call("export_attachment", attachment_key=ATTACHMENT)
    assert len(seen) == 1


def test_only_two_tools_are_registered(local):
    tools = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}
    assert set(tools) == {"query", "export_attachment"}
    assert tools["query"].annotations.read_only_hint is True
    assert tools["export_attachment"].annotations.destructive_hint is False
    with pytest.raises(ToolError):
        call("export_attachment", attachment_key="../private.txt")
    assert not local[0]
