{
  dbus,
  lib,
  nss_wrapper,
  python3Packages,
}:

python3Packages.buildPythonApplication {
  pname = "zotero-agent";
  version = "0.1.0";
  pyproject = true;
  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./pyproject.toml
      ./src
      ./tests
    ];
  };

  build-system = [ python3Packages.hatchling ];
  dependencies = with python3Packages; [
    dbus-next
    httpx
    mcp
    pydantic
  ];
  nativeCheckInputs = [
    dbus
    python3Packages.pytestCheckHook
  ];
  env.ZOTERO_TEST_DBUS_CONFIG = "${dbus}/share/dbus-1/session.conf";
  env.ZOTERO_TEST_NSS_WRAPPER = "${nss_wrapper}/lib/libnss_wrapper.so";
  pythonImportsCheck = [ "zotero_agent.server" ];

  meta = {
    description = "Read-only Zotero Desktop MCP server with attachment sharing";
    license = lib.licenses.gpl3Only;
    platforms = lib.platforms.linux;
    mainProgram = "zotero-agent-mcp";
  };
}
