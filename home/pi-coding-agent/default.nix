{ ... }:
{
  imports = [
    ./sandbox.nix
    ./clipboard.nix
    ./documents.nix
    ./git-signing.nix
    ./github-fetch.nix
    ./codex/codex-broker.nix
    ./mcp.nix
    ./nix-daemon.nix
    ./remote-ticket.nix
  ];
}
