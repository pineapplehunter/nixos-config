{
  flake.homeModules.pi-coding-agent =
    { lib, pkgs, ... }:
    let
      revoke = pkgs.writers.writePython3Bin "pi-reset-document-grants" {
        libraries = [ pkgs.python3Packages.dbus-next ];
      } (lib.readFile ./pineapplehunter/wrapper/reset_document_grants.py);
    in
    {
      config = lib.mkIf pkgs.stdenv.hostPlatform.isLinux {
        systemd.user.services.pi-reset-document-grants = {
          Unit = {
            Description = "Revoke previous-boot document portal access for Pi";
            # Home Manager's sd-switch skips manually unstartable units, even
            # when they are newly added to an already active default.target.
            RefuseManualStart = true;
            After = [ "dbus.socket" ];
            Requires = [ "dbus.socket" ];
          };
          Service = {
            Type = "oneshot";
            ExecStart = lib.getExe revoke;
            StateDirectory = "pi-document-portal";
            StateDirectoryMode = "0700";
            TimeoutStartSec = "30s";
          };
          Install.WantedBy = [ "default.target" ];
        };
      };
    };
}
