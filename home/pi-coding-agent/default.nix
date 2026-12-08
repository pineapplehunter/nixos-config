{ ... }:
{
  imports = [
    ./sandbox.nix
    ./clipboard.nix
    ./git-signing.nix
    ./github-fetch.nix
    ./codex/codex-broker.nix
    ./mcp.nix
    ./nix-daemon.nix
    ./remote-ticket.nix
  ];
}
