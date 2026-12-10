{
  services.alloy = {
    enable = true;
    extraFlags = [ "--disable-reporting" ];
  };

  environment.etc."alloy/config.alloy".source = ./config.alloy;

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
