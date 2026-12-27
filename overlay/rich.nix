{
  flake.overlays.rich =
    final: prev:
    let
      # The demo can finish writing before `head -1` closes the pipe. Backport
      # the test-only commit from https://github.com/Textualize/rich/pull/4127
      # to write more than the pipe can buffer. Drop once the pinned test is fixed.
      brokenPipeTest = final.fetchpatch2 {
        url = "https://github.com/Textualize/rich/commit/bae36143f0860859dde19874ebcb7a1ac6b51e86.patch";
        hash = "sha256-oxVBoumAtsO/mnIkp8jwVGFtggdhq9zME/8gtfZRrVQ=";
      };
    in
    prev.lib.optionalAttrs (prev.stdenv.hostPlatform.system == "aarch64-linux") {
      pythonPackagesExtensions = prev.pythonPackagesExtensions ++ [
        (
          _: pythonPrev:
          prev.lib.optionalAttrs pythonPrev.isPy314 {
            rich = pythonPrev.rich.overridePythonAttrs (
              old:
              prev.lib.optionalAttrs (old.version == "15.0.0") {
                patches = (old.patches or [ ]) ++ [ brokenPipeTest ];
              }
            );
          }
        )
      ];
    };
}
