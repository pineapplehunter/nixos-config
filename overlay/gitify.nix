{
  flake.overlays.gitify = final: prev: {
    # Bundled dependency CLI shebangs retain build-time Node despite Electron's
    # embedded runtime. Scrub node_modules after the app build, before packaging
    # computes ASAR hashes. Invoke the builder with Node because its own shebang
    # is scrubbed too.
    # The pinned nixpkgs source uses Gitify 8.4.0 and nodejs-slim_26, but its
    # build still leaves Node references in bundled CLI shebangs.
    # https://github.com/NixOS/nixpkgs/blob/cdaea047fcab9e534ffff5011e32872ec500665d/pkgs/by-name/gi/gitify/package.nix
    # https://github.com/NixOS/nixpkgs/blob/nixos-unstable/pkgs/by-name/gi/gitify/package.nix
    # Remove when upstream stops retaining build-time Node through bundled CLIs.
    gitify = prev.gitify.overrideAttrs (old: {
      nativeBuildInputs = old.nativeBuildInputs ++ [ final.removeReferencesTo ];
      buildPhase =
        builtins.replaceStrings
          [ "pnpm exec electron-builder" ]
          [
            ''
              find node_modules -type f -exec remove-references-to -t ${final.nodejs-slim_26} {} +
              node node_modules/electron-builder/cli.js''
          ]
          old.buildPhase;
      disallowedReferences = (old.disallowedReferences or [ ]) ++ [ final.nodejs-slim_26 ];
    });
  };
}
