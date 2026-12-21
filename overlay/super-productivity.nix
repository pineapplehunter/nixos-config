{
  flake.overlays.super-productivity = final: prev: {
    # Bundled dependency CLI shebangs retain build-time Node despite Electron's
    # embedded runtime. Scrub node_modules after the app build, before packaging
    # computes ASAR hashes. Invoke the builder with Node because its own shebang
    # is scrubbed too.
    # https://github.com/NixOS/nixpkgs/blob/nixos-unstable/pkgs/by-name/su/super-productivity/package.nix
    # Remove when upstream stops retaining Node through bundled CLIs.
    super-productivity = prev.super-productivity.overrideAttrs (
      old:
      {
        nativeBuildInputs = old.nativeBuildInputs ++ [ final.removeReferencesTo ];
        buildPhase =
          builtins.replaceStrings
            [ "npm exec electron-builder --" ]
            [
              ''
                find node_modules -type f -exec remove-references-to -t ${final.nodejs_24} {} +
                node node_modules/electron-builder/cli.js''
            ]
            old.buildPhase;
        disallowedReferences = (old.disallowedReferences or [ ]) ++ [ final.nodejs_24 ];
      }
      # Nixpkgs PR #594952 only bumps to 20.2.0. Track upstream releases
      # here until the locked nixpkgs package reaches 20.4.0 or later.
      # https://github.com/NixOS/nixpkgs/pull/594952
      # https://github.com/super-productivity/super-productivity/releases
      // final.lib.optionalAttrs (final.lib.versionOlder old.version "20.4.0") (rec {
        version = "20.4.0";
        src = final.fetchFromGitHub {
          owner = "super-productivity";
          repo = "super-productivity";
          tag = "v${version}";
          hash = "sha256-ogBzAPG5QmI6FJO9DkyHMulhEIGVhFYAGqcr+p2KQf0=";
        };
        npmDeps = old.npmDeps.overrideAttrs {
          inherit version src;
          outputHash = "sha256-2NVYDQemSy9TZ7Tz9a8IzD3CY8+OobILOYuP/pYF+l0=";
        };
        cargoDeps = final.rustPlatform.fetchCargoVendor {
          inherit (old) pname cargoRoot;
          inherit version src;
          hash = "sha256-u/GjzX8zykIqJlMR/611ADX2EcD1cb4Qr94EkI2sdlA=";
        };
      })
    );
  };
}
