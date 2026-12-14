{ config, ... }:
let
  mcpModule = config.flake.homeModules.mcp-dbus;
in
{
  flake.homeModules.zotero-agent =
    {
      config,
      pkgs,
      lib,
      ...
    }:
    let
      cfg = config.services.zotero-agent;
    in
    {
      imports = [ mcpModule ];

      options.services.zotero-agent = {
        enable = lib.mkEnableOption "host read-only Zotero Desktop MCP server";
        libraryId = lib.mkOption {
          type = lib.types.strMatching "0|[1-9][0-9]{0,19}";
          default = "0";
          description = ''
            Numeric Zotero user or group ID, as a string. Use 0 for the local
            personal library, regardless of Zotero sync settings.
          '';
          example = "123456";
        };
        libraryType = lib.mkOption {
          type = lib.types.enum [
            "user"
            "group"
          ];
          default = "user";
          description = "Type of the single Zotero library exposed by this backend.";
        };
        storageDirectory = lib.mkOption {
          type = lib.types.strMatching "/.+";
          default = "${config.home.homeDirectory}/Zotero/storage";
          defaultText = lib.literalExpression ''"\${config.home.homeDirectory}/Zotero/storage"'';
          description = "Absolute path to the host Zotero data directory's storage subdirectory for attachment exports.";
        };
      };

      config = lib.mkIf cfg.enable {
        assertions = [
          {
            assertion = pkgs.stdenv.hostPlatform.isLinux;
            message = "zotero-agent requires Linux and a session D-Bus.";
          }
          {
            assertion = cfg.libraryType != "group" || cfg.libraryId != "0";
            message = "zotero-agent requires a nonzero libraryId for a group library.";
          }
        ];
        services.mcp-dbus.servers.zotero-agent = {
          busName = "io.github.pineapplehunter.McpZotero1";
          command = [ (lib.getExe pkgs.zotero-agent) ];
          environment = {
            ZOTERO_LIBRARY_ID = cfg.libraryId;
            ZOTERO_LIBRARY_TYPE = cfg.libraryType;
            ZOTERO_STORAGE_DIRECTORY = cfg.storageDirectory;
          };
        };
      };
    };
}
