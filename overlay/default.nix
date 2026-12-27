{
  inputs,
  config,
  lib,
  ...
}:
let
  inherit (config.flake) overlays;
in
{
  imports = [
    ./btrfs-assistant.nix
    ./canon-cups-ufr2.nix
    ./curl-upki.nix
    ./errands.nix
    ./gitify.nix
    ./gnome-settings-daemon.nix
    ./niks3.nix
    ./nixgl.nix
    ./eza.nix
    ./python314-doc.nix
    ./rich.nix
    ./snapper-gui.nix
    ./super-productivity.nix
    ./tuned.nix
    ./wasmtime.nix
    ./zig.nix
  ];

  perSystem =
    { system, ... }:
    {
      _module.args.pkgs = import inputs.nixpkgs {
        inherit system;
        overlays = [
          inputs.nixgl.overlays.default
          overlays.default
        ];
      };
    };

  flake.overlays = {
    default = lib.composeManyExtensions [
      overlays.btrfs-assistant
      overlays.canon-cups-ufr2
      overlays.curl-upki
      overlays.errands
      overlays.gitify
      overlays.gnome-settings-daemon
      overlays.niks3
      overlays.nixgl
      overlays.eza
      overlays.python314-doc
      overlays.rich
      overlays.snapper-gui
      overlays.super-productivity
      overlays.tuned
      overlays.wasmtime
      overlays.zig
      overlays.custom-packages
    ];

    # Expose packages under ./packages through the default overlay so machine and
    # Home Manager modules can consume them. There is no linked upstream issue or PR.
    # Drop this only when this repository no longer contains custom packages.
    custom-packages =
      final: prev:
      prev.lib.packagesFromDirectoryRecursive {
        inherit (final) callPackage;
        directory = ./packages;
      };
  };
}
