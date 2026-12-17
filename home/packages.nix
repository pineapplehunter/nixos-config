{
  flake.homeModules.packages =
    {
      pkgs,
      lib,
      config,
      ...
    }:
    let
      # multilib for bintools
      multi-bintools = pkgs.wrapBintoolsWith { bintools = pkgs.binutils-unwrapped-all-targets; };
      niks3-wrapped = pkgs.symlinkJoin {
        name = "niks3-wrapper";
        paths = [ pkgs.niks3 ];
        nativeBuildInputs = [ pkgs.makeWrapper ];
        postBuild = ''
          wrapProgram "$out/bin/niks3" \
            --set-default NIKS3_SERVER_URL "https://niks3.s.ihavenojob.work" \
            --set-default NIKS3_AUTH_TOKEN_FILE "${config.sops.secrets.niks3-token.path}"
        '';
      };
    in
    {
      config.home.packages =
        with pkgs;
        [
          age
          age-plugin-yubikey
          dig
          dust
          fuc
          fzf
          git-extras
          niks3-wrapped
          nix-update
          nixfmt
          nixr
          project-init
          sops
          tokei
          tree
          xh
          zellij
        ]
        ++ [
          multi-bintools
        ]
        ++ lib.optionals (pkgs.stdenv.hostPlatform.system == "x86_64-linux") [
          tpm2-tools
        ]
        ++ lib.optionals pkgs.stdenv.hostPlatform.isLinux [
          wayscriber
        ];
    };
}
