{
  flake.overlays.tuned = final: prev: {
    # Python's wrapper follows propagated development outputs into PATH, pulling
    # in GLib headers and GObject introspection build tools. Propagate Python
    # runtime outputs instead, with pycairo explicit because its dependency
    # metadata lives in pygobject3.dev. Keep the existing tool and GTK wrapping.
    # Track the dependency declarations in nixpkgs:
    # https://github.com/NixOS/nixpkgs/blob/nixos-unstable/pkgs/by-name/tu/tuned/package.nix
    # Remove this overlay when upstream avoids development-output propagation.
    tuned = prev.tuned.overrideAttrs (
      finalAttrs: old:
      {
        propagatedBuildInputs = map final.lib.getLib (old.propagatedBuildInputs or [ ]) ++ [
          final.python3Packages.pycairo.out
        ];
      }
      # Nixpkgs installs the deprecated spindown-disk profile affected by
      # CVE-2026-137974. Drop this source override once nixpkgs has the fix.
      # https://github.com/redhat-performance/tuned/releases/tag/v2.29.0
      // final.lib.optionalAttrs (final.lib.versionOlder old.version "2.29.0") {
        version = "2.29.0";
        src = final.fetchFromGitHub {
          owner = "redhat-performance";
          repo = "tuned";
          tag = "v${finalAttrs.version}";
          hash = "sha256-KS/nwEMAeoU3a8r5t3puj9ylHchO3yFgdKj26Z1kpDQ=";
        };
        # The inherited patch no longer applies after upstream added udev tests.
        patches = map (
          patch:
          if builtins.baseNameOf (toString patch) == "remove-tty-tests.patch" then
            ./patches/tuned-remove-tty-tests.patch
          else
            patch
        ) (old.patches or [ ]);
      }
    );
  };
}
