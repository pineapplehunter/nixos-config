{
  imports = [ ../../alloy ];

  services.alloy = {
    # Local root-only file containing ALLOY_POSTGRES_DSN.
    environmentFile = "/etc/alloy/postgres.env";
    extraFlags = [ "--server.http.listen-addr=100.122.7.56:12345" ];
  };

  environment.etc."alloy/postgres.alloy".source = ./alloy/postgres.alloy;
}
