{
  fetchFromGitHub,
  stdenv,
}:

stdenv.mkDerivation {
  pname = "stl2pov";
  version = "2.5.1";

  # Track https://github.com/Spiritdude/stl2pov. Drop this package when nixpkgs
  # provides a compatible replacement: nautilus-thumbnailer-stl invokes
  # `stl2pov -n sample` and references the resulting `m_sample` mesh.
  # https://github.com/timschmidt/stl2pov emits a scene instead and lacks `-n`.
  src = fetchFromGitHub {
    owner = "Spiritdude";
    repo = "stl2pov";
    rev = "77f1bd380248aab87734cf68c3942827ec8b5bab";
    hash = "sha256-lgN0G8YQHLUnALr8DnpEwEdfA6tmsgIovhRT/fwgo0M=";
  };

  outputs = [
    "out"
    "man"
    "doc"
  ];

  makeFlags = [
    "BINDIR=${placeholder "out"}/bin"
    "MANDIR=${placeholder "man"}/share/man"
    "DOCSDIR=${placeholder "doc"}/share/doc/stl2pov"
  ];

  postPatch = ''
    substituteInPlace Makefile GNUmakefile \
      --replace-fail "id -u" "echo 0"
  '';

  meta.mainProgram = "stl2pov";
}
