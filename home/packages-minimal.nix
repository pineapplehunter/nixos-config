{
  flake.homeModules.packages-minimal =
    { pkgs, lib, ... }:
    let
      inherit (pkgs.stdenv.hostPlatform) isDarwin isLinux;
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
          htop
          jq
          nix-output-monitor
          nix-search-cli
          nix-tree
          nixpkgs-review
          npins
          ripgrep
        ]
        ++ lib.optionals isDarwin [ pkgs.iterm2 ]
        # Temporarily avoid building Zig on memory-limited Darwin CI runners.
        ++ lib.optionals isLinux [
          herdr
          ncdu
        ];
    };
}
