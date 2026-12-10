{
  services.alloy = {
    enable = true;
    # Local root-only file containing ALLOY_POSTGRES_DSN.
    environmentFile = "/etc/alloy/postgres.env";
    extraFlags = [
      "--server.http.listen-addr=100.122.7.56:12345"
      "--disable-reporting"
    ];
  };

  environment.etc."alloy/config.alloy".source = ./alloy/config.alloy;

  systemd.services.alloy = {
    requires = [ "docker.socket" ];
    after = [
      "docker.socket"
      "tailscaled.service"
    ];
    serviceConfig.SupplementaryGroups = [ "docker" ];
  };

  networking.firewall.interfaces."tailscale0".allowedTCPPorts = [ 12345 ];
}
