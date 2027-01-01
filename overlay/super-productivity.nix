{
  flake.overlays.super-productivity = final: prev: {
    # Follow upstream stable releases even when pinned nixpkgs lags; add a
    # source override whenever the pinned package falls behind.
    # https://github.com/super-productivity/super-productivity/releases
    # Bundled dependency CLI shebangs retain build-time Node despite Electron's
    # embedded runtime. Scrub node_modules after the app build, before packaging
    # computes ASAR hashes. Invoke the builder with Node because its own shebang
    # is scrubbed too. Remove this workaround when the upstream Nixpkgs package
    # stops retaining build-time Node through bundled CLI shebangs.
    # https://github.com/NixOS/nixpkgs/blob/nixos-unstable/pkgs/by-name/su/super-productivity/package.nix
    super-productivity =
      let
        inherit (final) lib;
        inherit (final.buildPackages) nodejs;
        version = "21.0.0";
      in
      prev.super-productivity.overrideAttrs (
        old:
        {
          nativeBuildInputs = old.nativeBuildInputs ++ [ final.removeReferencesTo ];
          buildPhase =
            lib.replaceStrings
              [ "npm exec electron-builder --" ]
              [
                ''
                  find node_modules -type f -exec remove-references-to -t ${nodejs} {} +
                  node node_modules/electron-builder/cli.js''
              ]
              old.buildPhase;
          disallowedReferences = (old.disallowedReferences or [ ]) ++ [ nodejs ];
        }
        # Drop this release override once the nixpkgs pin includes this update.
        # https://github.com/NixOS/nixpkgs/pull/609757
        // lib.optionalAttrs (lib.versionOlder old.version version) {
          inherit version;
          src = old.src.overrideAttrs (_: {
            outputHash = "sha256-EYhn2gVZMyPAkrWV9UOkxl3L8QnsApI7/+kCF/mhD3o=";
          });
          npmDeps = old.npmDeps.overrideAttrs (_: {
            outputHash = "sha256-asRlAadJ3yB0BBQDttnOVdmL41A591KqB3OSAGUXlPQ=";
          });
        }
      );
  };
}
