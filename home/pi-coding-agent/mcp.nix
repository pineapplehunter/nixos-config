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
      networking = pkgs.writers.writePython3Bin "pi-networking-mcp" {
        libraries = [ pkgs.python3Packages.mcp ];
      } (lib.readFile ./networking-mcp.py);
      hostRegistrations = lib.mapAttrs (
        name: server:
        let
          enabled = lib.elem name config.programs.pi-coding-agent.mcp.defaultServers;
        in
        {
          command = lib.getExe pkgs.mcp-dbus-proxy;
          args = [
            "--service"
            server.busName
          ];
          inherit enabled;
          exposure = if enabled then "direct" else "deferred";
          timeout = 90;
        }
      ) servers;
      registrations = hostRegistrations // {
        networking = {
          command = lib.getExe networking;
          enabled = true;
          exposure = "deferred";
          description = "Open, inspect, and close host-loopback port forwards for this Pi sandbox.";
        };
      };
      updateSettings = pkgs.writers.writePython3Bin "update-pi-mcp" { } (lib.readFile ./update-mcp.py);
    in
    {
      imports = [ mcpModule ];

      options.programs.pi-coding-agent.mcp.defaultServers = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ "notifications" ];
        description = ''
          Host MCP servers Pi connects to at startup with direct tool exposure.
          Other installed host servers are registered disabled with deferred exposure.
          This does not change the sandbox D-Bus allowlist.
        '';
      };

      options.programs.pi-coding-agent.sandbox.networkingClient = lib.mkOption {
        type = lib.types.package;
        internal = true;
        readOnly = true;
        default = networking;
        description = "Client for the per-instance networking broker.";
      };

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
