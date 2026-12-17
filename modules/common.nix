{ config, inputs, ... }:
let
  flake-config = config;
in
{
  flake.nixosModules.common =
    {
      pkgs,
      config,
      lib,
      ...
    }:
    {
      imports =
        let
          mods = flake-config.flake.nixosModules;
        in
        [
          inputs.sops-nix.nixosModules.sops
          inputs.home-manager.nixosModules.home-manager
          inputs.xremap-flake.nixosModules.default
          inputs.disko.nixosModules.disko
          inputs.tpm-passkey.nixosModules.default
          mods.captive
          mods.fonts
          mods.gstreamer
          mods.hibernate
          mods.ima
          mods.japanese
          mods.kde-connect
          mods.man-pages
          mods.nixos-artwork
          mods.packages
          mods.pam
          mods.power-targets
          mods.prometheus-smartctl
          mods.secureboot
          mods.tpm2
          mods.windows-vm
        ];

      pineapplehunter.japanese.enable = true;
      nixos-artwork.enable = lib.mkDefault true;

      my.man-pages.packages = [
        pkgs.man-pages
        pkgs.man-pages-posix
        pkgs.linux-manual
        pkgs.liburing
      ];

      nixpkgs = {
        overlays = [
          inputs.nixgl.overlays.default
          flake-config.flake.overlays.default
        ];
        config.allowUnfreePredicate =
          pkg:
          lib.elem (pkgs.lib.getName pkg) [
            "libfprint-2-tod1-goodix"
            "tss2"
            # printer drivers
            "brgenml1lpr"
            "cnijfilter2"
            "samsung-unified-linux-driver"
            "canon-cups-ufr2"
          ];
      };

      nix = {
        package = pkgs.nixVersions.latest;
        settings = {
          allow-import-from-derivation = false;
          allowed-users = [ "@nix" ];
          auto-allocate-uids = true;
          builders-use-substitutes = true;
          experimental-features = [
            "auto-allocate-uids"
            "cgroups"
            "flakes"
            "nix-command"
          ];
          sandbox = true;
          sandbox-fallback = false;
          secret-key-files = [ config.sops.secrets.nix-signing-key.path ];
          substituters = [
            "https://cache.nixos.org"
            "https://niks3.s.ihavenojob.work"
            "https://nixos-raspberrypi.cachix.org"
          ];
          trusted-public-keys = [
            "niks3-cache:RW+9UW/AgeDvEawJndPbzNVYQcDPjXA4J23srAi5+sE="
            "nixos-raspberrypi.cachix.org-1:4iMO9LXa8BqhU+Rpg6LQKiGa2lsNh/j2oiYLNOQ5sPI="
            "nixos-config:Jt5a0d6g6bQnsYOOA9NQ6CuOOySP58PysEpzHiP0CcA="
            "kpro-njlab:jSnc44g1Qheplwi33yiU/cTe2ZJxaV8HSHhwUcFfJJE="
            "daniel-njlab-pc:V0eZq7oeUT3/Kb1xDROQ/RdD9kkExII7P8KZFqnENqU="
          ];
          trusted-substituters = [
            "https://niks3.s.ihavenojob.work"
            "https://nixos-raspberrypi.cachix.org"
          ];
          trusted-users = [ "@wheel" ];
          use-cgroups = true;
          warn-dirty = false;
        };
        gc = {
          automatic = true;
          dates = "monthly";
          options = "--delete-older-than 30d";
          randomizedDelaySec = "1h";
        };
        optimise = {
          automatic = true;
          dates = "monthly";
          randomizedDelaySec = "1h";
        };
        extraOptions = ''
          !include ${config.sops.templates."nix-access-tokens".path}
          !include /etc/nix/local-trusted-caches.conf
        '';
      };

      users.groups.nix = { };

      boot.tmp.cleanOnBoot = lib.mkDefault true;
      boot.extraModprobeConfig = "install algif_aead /bin/false";

      sops = {
        age.sshKeyFile = "/etc/ssh/ssh_host_ed25519_key";
        secrets.access-tokens = {
          sopsFile = flake-config.sopsFile.common;
          key = "github-access-token";
          mode = "0400";
        };
        secrets.nix-signing-key = {
          sopsFile = flake-config.sopsFile.common;
          key = "nix-signing-key";
          mode = "0400";
          group = "nix";
        };
        templates."nix-access-tokens" = {
          content = ''
            access-tokens = github.com=${config.sops.placeholder.access-tokens}
          '';
          group = "nix";
          mode = "0440";
        };
      };

      programs = {
        # Some programs need SUID wrappers, can be configured further or are
        # started in user sessions.
        # programs.mtr.enable = true;
        gnupg.agent = {
          enable = true;
          enableSSHSupport = true;
        };
        starship = {
          enable = true;
        };
        zsh = {
          enable = true;
          shellAliases = {
            ls = "${pkgs.eza}/bin/eza --icons --git --time-style '+%y/%m/%d %H:%M'";
            la = "${pkgs.eza}/bin/eza --icons --git --time-style '+%y/%m/%d %H:%M' --all";
            ll = "${pkgs.eza}/bin/eza --icons --git --time-style '+%y/%m/%d %H:%M' --all --long --header";
            ip = "ip --color=auto";
          };
        };

        bandwhich.enable = true;
      };

      i18n.inputMethod = {
        enable = true;
        type = "ibus";
        # GNOME Shell provides the IBus frontend on Wayland. Avoid forcing the
        # toolkit IBus modules, which can create competing input contexts.
        # https://github.com/NixOS/nixpkgs/issues/300597
        ibus.waylandFrontend = true;
      };

      i18n.supportedLocales = [ "all" ];

      services = {
        upki.enable = true;

        # Enable the OpenSSH daemon.
        openssh = {
          enable = true;
          startWhenNeeded = true;
          # PasswordAuthentication alone does not disable PAM authentication.
          settings.KbdInteractiveAuthentication = false;
        };

        # Enable CUPS to print documents.
        # https://wiki.nixos.org/wiki/Printing
        printing = {
          enable = true;
          openFirewall = true;
          drivers = [
            pkgs.brgenml1lpr
            pkgs.brlaser
            pkgs.canon-capt
            # Disabled while the upstream FHS wrapper adds full GCC to the closure.
            # pkgs.canon-cups-ufr2
            pkgs.carps-cups
            pkgs.cnijfilter2
            pkgs.cups-bjnp
            pkgs.cups-browsed
            pkgs.cups-filters
            pkgs.epson-escpr
            pkgs.epson-escpr2
            pkgs.gutenprint
            pkgs.gutenprint-bin
            pkgs.hplip
            pkgs.postscript-lexmark
            pkgs.samsung-unified-linux-driver
            pkgs.splix
          ];
        };

        # Enable flatpak
        flatpak.enable = true;

        pipewire = {
          enable = true;
          alsa.enable = true;
          pulse.enable = true;
          # If you want to use JACK applications, uncomment this
          #jack.enable = true;

          # use the example session manager (no others are packaged yet so this is enabled by default,
          # no need to redefine it in your config for now)
          #media-session.enable = true;
        };

        avahi = {
          enable = lib.mkDefault true;
          nssmdns4 = true;
          openFirewall = true;
        };
      };

      users.defaultUserShell = pkgs.zsh;

      # Enable sound with pipewire.
      security.rtkit.enable = true;

      environment = {
        variables = {
          EDITOR = "hx";
        };
      };

      xdg.portal.xdgOpenUsePortal = true;

      home-manager = {
        useGlobalPkgs = true;
        useUserPackages = true;
        backupFileExtension = "hm-backup";
      };

      security.sudo-rs = {
        enable = true;
      };

      networking.nftables.enable = true;

      # prevent libvirt starting vms on boot
      virtualisation.libvirtd.onBoot = "ignore";

      documentation = {
        dev.enable = true;
        man = {
          cache = {
            enable = true;
            generateAtRuntime = true;
          };
          # Let mandb read gzipped pages in-process instead of forking gzip for each lookup.
          # Drop this override once nixpkgs enables zlib and includes the fix below.
          man-db.package = pkgs.man-db.overrideAttrs (old: {
            buildInputs = old.buildInputs ++ [ pkgs.zlib ];
            patches = old.patches ++ [
              # Preserve unterminated final lines in the zlib reader:
              # https://gitlab.com/man-db/man-db/-/merge_requests/25
              ../overlay/patches/man-db-unterminated-line.patch
            ];
          });
        };
      };

      # Fix for howdy
      # https://github.com/NixOS/nixpkgs/issues/483867
      systemd.services."polkit-agent-helper@".serviceConfig = lib.mkIf config.services.howdy.enable {
        DeviceAllow = "char-video4linux rw";
        PrivateDevices = false;
      };

      system.stateVersion = "27.05";
    };
}
