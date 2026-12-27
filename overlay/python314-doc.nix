{
  flake.overlays.python314-doc = _: prev: {
    # CPython 3.14.11 added a search scorer under Doc/. Sphinx resolves its
    # path against the working directory, not the directory containing conf.py.
    # Backport https://github.com/NixOS/nixpkgs/pull/607275 to the docs only.
    # Drop when the effective nixpkgs input includes that fix, or the pinned
    # Sphinx includes https://github.com/sphinx-doc/sphinx/pull/15026.
    python314 = prev.python314.overrideAttrs (old: {
      passthru = old.passthru // {
        doc = old.passthru.doc.overrideAttrs {
          preBuildSphinx = ''
            ln -s Doc/tools tools
          '';
        };
      };
    });
  };
}
