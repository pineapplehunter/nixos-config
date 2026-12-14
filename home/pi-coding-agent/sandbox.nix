{
  flake.homeModules.pi-coding-agent =
    {
      pkgs,
      lib,
      config,
      ...
    }:
    let
      inherit (config.programs.pi-coding-agent) sandbox;

      sandboxPackageOption =
        description:
        lib.mkOption {
          inherit description;
          type = lib.types.package;
          internal = true;
        };

      skillPython = pkgs.python3.withPackages (pythonPackages: [ pythonPackages.pyyaml ]);
      piUpdate = import ./pi-update.nix { inherit pkgs lib; };

      rawWrapper =
        pkgs.writers.writePython3Bin "bubble-wrapper"
          {
            libraries = [ pkgs.python3Packages.dbus-next ];
          }
          (
            builtins.replaceStrings
              [ "MCP_BUS_NAMES = ()  # configured by Home Manager" ]
              [
                (
                  "MCP_BUS_NAMES = [\n"
                  + lib.concatMapStrings (name: "    ${builtins.toJSON name},\n") sandbox.mcpBusNames
                  + "]"
                )
              ]
              (lib.readFile ./pineapplehunter/wrapper/wrapping.py)
          );

      githubFetchEnabled = config.programs.pi-coding-agent.githubFetch.enable;
      codexHostEnabled = config.programs.pi-coding-agent.codexHost.enable;

      portalClient = pkgs.writers.writePython3Bin "pi-portal-client" {
        libraries = [ pkgs.python3Packages.dbus-next ];
      } (lib.readFile ./pineapplehunter/wrapper/portal_client.py);

      portalClients = pkgs.runCommand "pi-portal-clients" { } ''
        mkdir -p "$out/bin" "$out/libexec"
        ln -s ${lib.getExe' portalClient "pi-portal-client"} "$out/libexec/pi-portal-client"
        ln -s ../libexec/pi-portal-client "$out/bin/pi-choose-file"
      '';

      sandboxTools = pkgs.buildEnv {
        name = "pi-sandbox-tools";
        paths = [
          piUpdate
          pkgs.bash
          pkgs.bubblewrap
          pkgs.coreutils
          pkgs.curl-upki
          pkgs.diffutils
          pkgs.fd
          pkgs.file
          pkgs.findutils
          pkgs.gawk
          pkgs.git
          pkgs.gnugrep
          pkgs.gnused
          pkgs.gnutar
          pkgs.helix
          pkgs.jq
          pkgs.mcp-dbus-proxy
          pkgs.nix
          pkgs.nix-search-cli
          pkgs.nodejs
          pkgs.openssh
          pkgs.patch
          pkgs.pi-coding-agent
          pkgs.pueue
          pkgs.ripgrep
          portalClients
          sandbox.clipboardClient
          sandbox.gitSigningClient
          sandbox.remoteTicketClient
          skillPython
          subagent
          subagentRunner
        ]
        ++ lib.optional githubFetchEnabled sandbox.githubFetchClient;
        pathsToLink = [ "/bin" ];
      };

      subagentRunner =
        pkgs.writers.writePython3Bin "pi-subagent-runner" { }
          ./pineapplehunter/tools/subagents/runner.py;

      subagent = pkgs.writers.writePython3Bin "pi-subagent" { } (
        builtins.replaceStrings [ "@SUBAGENT_RUNNER@" ] [ (toString subagentRunner) ] (
          lib.readFile ./pineapplehunter/tools/subagents/launcher.py
        )
      );

      wrapper = pkgs.symlinkJoin {
        name = "bubble-wrapper";
        paths = [ rawWrapper ];
        nativeBuildInputs = [ pkgs.makeWrapper ];
        postBuild = ''
          wrapProgram "$out/bin/bubble-wrapper" \
            --prefix PATH : ${
              lib.makeBinPath [
                pkgs.bubblewrap
                pkgs.iproute2
                pkgs.nftables
                pkgs.slirp4netns
                pkgs.util-linux
                pkgs.xdg-dbus-proxy
                # Also available when Pi is launched with BUBBLEUNWRAP.
                sandbox.remoteTicketClient
              ]
            } \
            --set PI_SANDBOX_PATH ${lib.escapeShellArg "${sandboxTools}/bin"} \
            --set PI_GITHUB_FETCH_ENABLED ${if githubFetchEnabled then "1" else "0"} \
            --set PI_CODEX_HOST_ENABLED ${if codexHostEnabled then "1" else "0"} \
            --set PI_GIT_CONFIG ${sandbox.gitConfig}
        '';
      };

      piCodingAgentWrapped = pkgs.symlinkJoin {
        name = "pi-coding-agent-wrapped";
        paths = [ pkgs.pi-coding-agent ];
        nativeBuildInputs = [ pkgs.makeWrapper ];
        postBuild = ''
          rm -rf "$out/bin"
          mkdir "$out/bin"
          makeWrapper "${lib.getExe' wrapper "bubble-wrapper"}" "$out/bin/pi" \
            --set EXECUTABLE "${lib.getExe pkgs.pi-coding-agent}"
        '';
      };
    in
    {
      options.programs.pi-coding-agent.sandbox = {
        clipboardClient = sandboxPackageOption "Clipboard client for the Pi sandbox.";
        gitSigningClient = sandboxPackageOption "Git signing client for the Pi sandbox.";
        gitConfig = sandboxPackageOption "Generated Git configuration for the Pi sandbox.";
        githubFetchClient = sandboxPackageOption "GitHub CLI shim for the Pi sandbox.";
      };

      config = lib.mkIf pkgs.stdenv.hostPlatform.isLinux {
        programs.pi-coding-agent.package = piCodingAgentWrapped;

        home = {
          packages = [
            piCodingAgentWrapped
            piUpdate
            subagent
            skillPython
            portalClients
          ];

          file.".local/share/applications/io.github.pineapplehunter.Pi.desktop".text = ''
            [Desktop Entry]
            Type=Application
            Name=Pi Coding Agent
            Exec=pi %u
            NoDisplay=true
            X-Flatpak=io.github.pineapplehunter.Pi
          '';
        };
      };
    };
}
