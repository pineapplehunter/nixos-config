{
  flake.overlays.man-db-fast = final: prev: {
    # Let mandb read gzipped pages in-process instead of forking gzip for each lookup.
    # Track https://github.com/NixOS/nixpkgs/pull/599501.
    # Drop this variant once nixpkgs enables zlib and includes the fix below.
    man-db-fast = prev.man-db.overrideAttrs (old: {
      pname = "man-db-fast";
      buildInputs = old.buildInputs ++ [ final.zlib ];
      patches = old.patches ++ [
        # Preserve unterminated final lines in the zlib reader:
        # https://gitlab.com/man-db/man-db/-/merge_requests/25
        (final.fetchpatch {
          url = "https://gitlab.com/man-db/man-db/-/commit/81b381d0aff8fb3e033e4200ea52ac856d513351.patch";
          hash = "sha256-GmB/juLLEq9Dox4nytnp4yuev1EPcX3v28vHI9qZsTk=";
        })
      ];
    });
  };
}
