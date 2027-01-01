{
  flake.homeModules.packages-minimal =
    { pkgs, lib, ... }:
    let
      inherit (pkgs.stdenv.hostPlatform) isDarwin;
    in
    {
      config.home.packages =
        with pkgs;
        [
          eza
          fd
          ffmpegthumbnailer
          file
          helix
          herdr
          htop
          jq
          ncdu
          nix-output-monitor
          nix-search-cli
          nix-tree
          nixpkgs-review
          npins
          ripgrep
        ]
        ++ lib.optionals isDarwin [ pkgs.iterm2 ];
    };
}
