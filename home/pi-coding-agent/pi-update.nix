{ pkgs, lib }:
let
  updatePiResources = pkgs.writers.writePython3Bin "pi-update-resources" { } (
    lib.readFile ./pi-update.py
  );
in
pkgs.writeShellApplication {
  name = "pi-update";
  runtimeInputs = [
    pkgs.git
    pkgs.nodejs
  ];
  text = ''
    export PI_UPDATE_PI=${lib.getExe pkgs.pi-coding-agent}
    exec ${lib.getExe updatePiResources} "$@"
  '';
}
