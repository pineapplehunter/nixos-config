{
  flake.overlays.zig =
    final: prev:
    prev.lib.optionalAttrs (prev.stdenv.hostPlatform.system == "aarch64-darwin") {
      # Nixpkgs binds these in a local rec set. herdr uses the top-level alias.
      zigPackages = prev.zigPackages // {
        "0.16" = final.zig_0_16;
      };

      # Darwin's uintptr_t and uint64_t are distinct 64-bit types. Backport
      # upstream's output pointer casts for zig2, built with -fno-strict-aliasing.
      # https://codeberg.org/ziglang/zig/commit/31bc385a96b98858889837f8b8256b7e2bf7be4c
      # The bundled zig1.wasm generates zig2.c, so patching src/codegen/c.zig
      # would be too late. Drop when nixpkgs ships a fixed bootstrap or no
      # longer needs Zig 0.16.
      zig_0_16 = prev.zig_0_16.overrideAttrs (
        old:
        prev.lib.optionalAttrs (old.version == "0.16.0") {
          postPatch = old.postPatch + ''
            cat >> stage1/zig.h <<'EOF'
            #define zig_addo_u64(res, ...) zig_addo_u64((uint64_t *)(res), __VA_ARGS__)
            #define zig_subo_u64(res, ...) zig_subo_u64((uint64_t *)(res), __VA_ARGS__)
            #define zig_mulo_u64(res, ...) zig_mulo_u64((uint64_t *)(res), __VA_ARGS__)
            EOF
          '';
        }
      );
    };
}
