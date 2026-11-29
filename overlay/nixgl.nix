{
  flake.overlays.nixgl = final: prev: {
    # The pinned fix-system fork still uses PCRE1's pcregrep in wrapper checks:
    # https://github.com/pineapplehunter/nixGL/blob/d0cd6aab4e02279c8af82870921971855945fe29/nixGL.nix#L33
    # Supply PCRE2 only to nixGL so it also works on nixpkgs after PCRE1 removal:
    # https://github.com/NixOS/nixpkgs/pull/578893
    # Upstream switched to pcre2grep in https://github.com/nix-community/nixGL/pull/227.
    # Remove once the pinned fork includes that fix or uses another supported tool.
    nixgl = prev.nixgl.override {
      pcre = final.runCommand "nixgl-pcregrep-compat" { } ''
        mkdir -p "$out/bin"
        ln -s ${final.lib.getExe' final.pcre2 "pcre2grep"} "$out/bin/pcregrep"
      '';
    };
  };
}
