{
  flake.overlays.eza = final: prev: {
    # Add capability support (security.capability xattr display).
    # Track https://github.com/eza-community/eza/pull/1624. Use the version
    # from the pinned PR source so nixpkgs' version check works independently
    # of the base package version. Drop once nixpkgs includes the feature.
    eza = prev.eza.overrideAttrs (old: rec {
      version = "0.23.5";
      src = final.fetchFromGitHub {
        owner = "pineapplehunter";
        repo = "eza";
        rev = "a5b4beaf75ca2707cd5bfd0daa52a40819d956e2";
        hash = "sha256-xygdTXbWB8rmurZR6r+peJOvaGlzgx9tgFwCWwXH7DU=";
      };
      cargoDeps = final.rustPlatform.fetchCargoVendor {
        inherit (old) pname;
        inherit src version;
        hash = "sha256-RBHeP73ivtbEFl0Q1tXdSLmkteiaaYOiNSD6M+4ZUdA=";
      };
    });
  };
}
