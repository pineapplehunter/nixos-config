{
  flake.overlays.python314-doc = _: prev: {
    # CPython 3.14.11 added a search scorer under Doc/. Sphinx resolves its
    # path against the working directory, not the directory containing conf.py.
    # Backport https://github.com/NixOS/nixpkgs/pull/607232 to the docs only.
    # Drop when nixpkgs includes that fix or https://github.com/sphinx-doc/sphinx/pull/15026.
    python314 = prev.python314.overrideAttrs (old: {
      passthru = old.passthru // {
        doc = old.passthru.doc.overrideAttrs {
          preBuildSphinx = ''
            cd Doc
          '';
          sphinxRoot = ".";
        };
      };
    });
  };
}
