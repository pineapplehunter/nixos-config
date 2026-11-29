{
  flake.overlays.rpi5 = final: prev: {
    # Keep the Raspberry Pi fork: it carries Pi-specific pipelines, tuning data,
    # and sensor support not yet included in the upstream libcamera release.
    # nixos-raspberrypi pins 0.7.0+rpt20260205, which does not accept flags
    # inherited from nixpkgs' newer expression; track the latest Raspberry Pi
    # release until its package expression is compatible.
    # https://github.com/raspberrypi/libcamera/releases/tag/v0.8.0+rpt20261104
    # Drop this version override once nixos-raspberrypi supplies a compatible fork:
    # https://github.com/nvmd/nixos-raspberrypi/blob/develop/overlays/pkgs.nix
    libcamera_rpi = prev.libcamera_rpi.overrideAttrs (old: rec {
      version = "0.8.0+rpt20261104";
      src = final.fetchFromGitHub {
        owner = "raspberrypi";
        repo = "libcamera";
        rev = "v${version}";
        hash = "sha256-mw712B2f6nAOdoulJESYIf7+vbLGIafsMX4XXfOP4LI=";
      };
      meta = old.meta // {
        changelog = "https://github.com/raspberrypi/libcamera/releases/tag/v${version}";
      };
    });

    # Keep PipeWire camera support. nixpkgs patches PipeWire 1.6.11 to use
    # LocationFront/Back/External, matching the fork. PipeWire 1.6.12 selects
    # the enum names by libcamera version.
    # https://github.com/raspberrypi/libcamera/blob/v0.8.0+rpt20261104/src/libcamera/property_ids_core.yaml
    # https://github.com/NixOS/nixpkgs/blob/78cc855faf4382e44b781c23bf9f456b924ef0e2/pkgs/by-name/pi/pipewire/libcamera-0.8-compat.patch
    # https://gitlab.freedesktop.org/pipewire/pipewire/-/blob/1.6.12/spa/plugins/libcamera/libcamera-device.cpp

    # nixos-raspberrypi still pins the 8.0.1 RPi fork. Its latest 8.1.x branch
    # is 8.1.2 (nixpkgs ffmpeg_8 is 8.1.3); stay on major version 8 to match
    # ffmpeg_8-rpi and get the SVT-AV1 4.x fix without losing the RPi V4L2 changes.
    # Recheck available branches and revision here on the next update:
    # https://github.com/jc-kynesim/rpi-ffmpeg/branches/all
    # https://github.com/jc-kynesim/rpi-ffmpeg/tree/test/8.1.2/main
    # https://github.com/jc-kynesim/rpi-ffmpeg/commit/f60aae17021abae85b1ba9759e8b2da33f723902
    # Drop this source override once nixos-raspberrypi updates ffmpeg_8-rpi:
    # https://github.com/nvmd/nixos-raspberrypi/blob/develop/pkgs/ffmpeg_8-rpi.nix
    ffmpeg_8-headless = prev.ffmpeg_8-headless.overrideAttrs (old: rec {
      version = "8.1.2";
      src = final.fetchFromGitHub {
        owner = "jc-kynesim";
        repo = "rpi-ffmpeg";
        rev = "f60aae17021abae85b1ba9759e8b2da33f723902";
        hash = "sha256-mPcARTkZAAljvmsahC/HTe5eK+E1brbEGb2Q1X37egg=";
      };
      # The input appends this 8.0/8.0.1 fix unconditionally, but it is already
      # part of the 8.1.2 source and no longer applies.
      patches = builtins.filter (
        patch: !final.lib.hasInfix "unbreak-hardcoded-tables" (builtins.baseNameOf (toString patch))
      ) (old.patches or [ ]);
    });
  };
}
