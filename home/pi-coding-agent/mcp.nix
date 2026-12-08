{ config, ... }:
let
  mcpModule = config.flake.homeModules.mcp-dbus;
in
{
  flake.homeModules.pi-coding-agent =
    {
      pkgs,
      lib,
      config,
      ...
    }:
    let
      servers = lib.filterAttrs (_: server: server.enable) config.services.mcp-dbus.servers;
      registrations = lib.mapAttrs (_: server: {
        command = lib.getExe pkgs.mcp-dbus-proxy;
        args = [
          "--service"
          server.busName
        ];
        exposure = "direct";
        timeout = 90;
      }) servers;
      updateSettings = pkgs.writers.writePython3Bin "update-pi-mcp" { } (lib.readFile ./update-mcp.py);
    in
    {
      imports = [ mcpModule ];

      options.programs.pi-coding-agent.sandbox.mcpBusNames = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        internal = true;
        readOnly = true;
        default = map (server: server.busName) (lib.attrValues servers);
        description = "Enabled host MCP bus names for the sandbox D-Bus proxy.";
      };

      config = lib.mkIf pkgs.stdenv.hostPlatform.isLinux {
        home.activation.piMcpServers = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
          ${lib.getExe updateSettings} \
            "$HOME/.pi/agent/mcp.json" \
            ${lib.escapeShellArg (builtins.toJSON registrations)}
        '';
      };
    };
}
