{
  flake.overlays.wasmtime = final: prev: {
    # Cargo 1.100 puts build-script output in <crate>/<hash>/out instead of
    # <crate>-<hash>/out. Keep the generated feature headers in the dev output.
    # Drop this override when the pinned nixpkgs recipe handles the new layout.
    wasmtime = prev.wasmtime.overrideAttrs (old: {
      postInstall =
        prev.lib.replaceStrings
          [ "wasmtime-c-api-impl-*/out/include" ]
          [
            "wasmtime-c-api-impl/*/out/include"
          ]
          old.postInstall;
    });
  };
}
