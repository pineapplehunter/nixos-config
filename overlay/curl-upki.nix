{
  flake.overlays.curl-upki = final: prev: {
    # Keep this opt-in: replacing curl would rebuild its many reverse dependencies.
    # Use the OpenSSL integration from the upstream discussion, rebased for curl 8.23.0.
    # https://github.com/curl/curl/discussions/21594
    # https://github.com/ctz/curl/commit/b145b271242e79aa7ae186f4a8a1c6b1c2bd495b
    # https://github.com/ctz/curl/tree/jbp-upki
    # Requires the cache populated by services.upki; no curlrc setting is needed.
    # Drop the patch when this integration is available in nixpkgs curl.
    # Also track https://github.com/NixOS/nixpkgs/pull/578400: any OpenSSL-based
    # replacement must stay opt-in and work without the host's /run/current-system/sw.
    curl-upki = prev.curlFull.overrideAttrs (old: {
      pname = "curl-upki";
      patches = (old.patches or [ ]) ++ [ ./patches/curl-upki.patch ];
      nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ [ final.autoreconfHook ];
      propagatedBuildInputs = (old.propagatedBuildInputs or [ ]) ++ [ final.upki ];
      configureFlags = (old.configureFlags or [ ]) ++ [ "--with-upki" ];
    });
  };
}
