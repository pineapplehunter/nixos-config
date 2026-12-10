# Edit this configuration file to define what should be installed on
# your system.  Help is available in the configuration.nix(5) man page
# and in the NixOS manual (accessible by running ‘nixos-help’).

{ config, ... }:
let
  home-mods = config.flake.homeModules;
  os-mods = config.flake.nixosModules;
in
{
  flake.nixosModules.beast =
    {
      pkgs,
      lib,
      config,
      ...
    }:
    {
      imports = [
        # Include the results of the hardware scan.
        os-mods.common
        os-mods.personal
        os-mods.beast-garage
        os-mods.beast-hardware
        os-mods.beast-immich-related
        os-mods.ssh-authorized-keys
        ./alloy.nix
        ./firewall/nextcloud.nix
        ./firewall/switchbot-exporter.nix
      ];

      my.prometheus-smartctl.enable = true;

      nix = {
        distributedBuilds = true;
        buildMachines = [
          {
            system = "x86_64-linux";
            maxJobs = 16;
            protocol = "ssh-ng";
            supportedFeatures = [
              "big-parallel"
              "kvm"
              "benchmark"
              "nixos-test"
            ];
            sshUser = "shogo";
            hostName = "daniel-njlab-pc";
            speedFactor = 1;
          }
        ];
      };

      environment.systemPackages = [
        pkgs.podman-compose
        pkgs.smartmontools
        pkgs.rocmPackages.rocm-smi
      ];

      # Use the systemd-boot EFI boot loader.
      boot = {
        kernelPackages = pkgs.linuxPackages_latest;
        kernelParams = [
          "nvme_core.default_ps_max_latency_us=0"
        ];
        loader.systemd-boot = {
          enable = true;
          consoleMode = "0";
          configurationLimit = 30;
        };
        #boot.loader.efi.canTouchEfiVariables = true;
        binfmt.emulatedSystems = [
          "aarch64-linux"
          "riscv64-linux"
          "riscv32-linux"
        ];
      };

      systemd.services = {
        btrfs-reclaim = {
          description = "Initial setup for btrfs reclaim";
          wantedBy = [ "default.target" ];
          path = [ pkgs.util-linux ];
          script = ''
            UUID=$(findmnt / -no UUID)
            echo 1 > /sys/fs/btrfs/"$UUID"/allocation/data/dynamic_reclaim
            echo 1 > /sys/fs/btrfs/"$UUID"/allocation/data/periodic_reclaim
          '';
          serviceConfig = {
            Type = "oneshot";
          };
        };

        # disable display manager on boot
        display-manager.enable = false;
      };

      systemd.tmpfiles.settings.setup-btrfs-reclaim =
        let
          disk = "/sys/fs/btrfs/20f60216-a9ad-46c7-bbc5-fd6cc4a17a39/allocation";
        in
        {
          "${disk}/data/dynamic_reclaim".w.argument = "1";
          "${disk}/data/periodic_reclaim".w.argument = "1";
        };

      services = {
        logind.settings.Login.HandlePowerKey = "poweroff";

        tailscale = {
          enable = true;
          useRoutingFeatures = "both";
        };
        btrfs.autoScrub = {
          enable = true;
          fileSystems = [
            "/"
            "/nix"
          ];
        };
        snapper.configs = {
          immich = {
            SUBVOLUME = "/immich";
            ALLOW_USERS = [ "shogo" ];
            TIMELINE_CREATE = true;
            TIMELINE_CLEANUP = true;
            TIMELINE_LIMIT_HOURLY = 3;
            TIMELINE_LIMIT_DAILY = 2;
            TIMELINE_LIMIT_WEEKLY = 0;
            TIMELINE_LIMIT_MONTHLY = 3;
            TIMELINE_LIMIT_YEARLY = 0;
          };

          home = {
            SUBVOLUME = "/home";
            ALLOW_USERS = [ "shogo" ];
            TIMELINE_CREATE = true;
            TIMELINE_CLEANUP = true;
            TIMELINE_LIMIT_HOURLY = 0;
            TIMELINE_LIMIT_DAILY = 7;
            TIMELINE_LIMIT_WEEKLY = 2;
            TIMELINE_LIMIT_MONTHLY = 6;
            TIMELINE_LIMIT_YEARLY = 2;
          };
        };
        fwupd.enable = true;

        smartd.enable = true;

        tlp.enable = false;
        tuned.enable = true;

        flatpak.enable = lib.mkForce false;

        # explicitly set to disable warnings
        xremap.enable = false;
      };

      networking = {
        hostName = "beast"; # Define your hostname.
        networkmanager.enable = true;
      };

      virtualisation = {
        docker = {
          enable = true;
          storageDriver = "btrfs";
          daemon.settings = {
            fixed-cidr-v6 = "fd00::/80";
            ipv6 = true;
            log-driver = "local";
          };
        };
        podman.enable = true;
        libvirtd.enable = true;
        windows.enable = true;
      };

      services.openssh.settings.PasswordAuthentication = false;

      programs = {
        virt-manager.enable = true;
      };

      # Define a user account. Don't forget to set a password with ‘passwd’.
      specialisation = {
        gui.configuration = {
          services = {
            displayManager.gdm = {
              enable = true;
              autoSuspend = false;
            };
            desktopManager.gnome.enable = true;
            flatpak.enable = true;
          };
          xdg.portal.enable = true;
        };
      };

      users.users.shogo = {
        isNormalUser = true;
        linger = true;
        extraGroups = [
          "garage"
          "nix"
          "wheel" # Enable ‘sudo’ for the user.
        ];
        openssh.authorizedKeys.keys = config.my.sshAuthorizedKeys;
      };

      home-manager.users = {
        shogo = {
          # D-Bus-activated Pi brokers do not source the login shell's SSH_AUTH_SOCK.
          systemd.user.sessionVariables.SSH_AUTH_SOCK = "$XDG_RUNTIME_DIR/gnupg/S.gpg-agent.ssh";

          imports = [
            home-mods.nixos-common
            home-mods.shogo
            home-mods.soict-watch
          ];
        };
      };
    };
}
