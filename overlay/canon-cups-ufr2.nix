{
  flake.overlays.canon-cups-ufr2 = final: prev: {
    # Nixpkgs' 6.20 inner driver puts full GCC in three vendor library RPATHs.
    # Override the inner derivation, not the outer FHS wrapper. Keep the GCC
    # runtime libraries and the dlopen paths for libjpeg and libgcrypt.
    # https://github.com/NixOS/nixpkgs/blob/nixos-unstable/pkgs/by-name/ca/canon-cups-ufr2/package.nix
    # Drop this once upstream no longer references full GCC at runtime.
    canon-cups-ufr2 = prev.canon-cups-ufr2.override (
      { stdenv, ... }:
      {
        stdenv = stdenv // {
          mkDerivation =
            args:
            (stdenv.mkDerivation args).overrideAttrs (old: {
              installPhase =
                builtins.replaceStrings [ "$(cat $NIX_CC/nix-support/orig-cc)/lib:" ] [ "" ]
                  old.installPhase;
              disallowedReferences = (old.disallowedReferences or [ ]) ++ [ stdenv.cc.cc ];
            });
        };
      }
    );
  };
}
