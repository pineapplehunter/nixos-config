{
  flake.nixosModules.personal =
    { pkgs, ... }:
    let
      flatpak-chrome-alias = pkgs.writeShellScriptBin "flatpak-chrome-alias" "flatpak run com.google.Chrome $@";
    in
    {
      environment.systemPackages = [
        pkgs.nautilus-thumbnailer-stl
        flatpak-chrome-alias
      ];
    };
}
