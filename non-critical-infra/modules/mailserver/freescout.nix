{
  config,
  inputs,
  pkgs,
  ...
}:

{
  imports = [
    ../nginx.nix
    ../postgresql.nix
  ];

  services.freescout = {
    enable = true;
    package = inputs.nixpkgs-unstable.legacyPackages.${pkgs.stdenv.hostPlatform.system}.freescout;
    domain = "freescout.nixos.org";

    settings.APP_KEY._secret = config.sops.secrets.freescout-app-key.path;
    # Without doing this, setting up a new mailbox gives
    # > Domain or IP address is not allowed: 127.0.0.2. Whitelist it via APP_REMOTE_HOST_WHITE_LIST .env parameter.
    # I'm guessing this comes from freescout being hosted in the same provider network as the mail server,
    # which is reflected in the DNS lookup result
    settings.APP_REMOTE_HOST_WHITE_LIST = "umbriel.nixos.org,127.0.0.2";

    databaseSetup = {
      enable = true;
      kind = "pgsql";
    };
  };

  services.nginx.virtualHosts.${config.services.freescout.domain} = {
    forceSSL = true;
    enableACME = true;
  };

  services.postgresqlBackup = {
    enable = true;
    databases = [ "freescout" ];
  };

  services.backup.includes = [
    "/var/lib/freescout"
    config.services.postgresqlBackup.location
  ];

  # How to generate:
  #
  #   $ cd non-critical-infra
  #   $ SECRET_PATH=secrets/freescout-app-key.umbriel
  #   $ echo "base64:$(nix run nixpkgs#openssl -- rand -base64 32)" > "$SECRET_PATH"
  #   $ sops encrypt --in-place "$SECRET_PATH"
  sops.secrets.freescout-app-key = {
    format = "binary";
    owner = config.services.postsrsd.user;
    group = config.services.postsrsd.group;
    sopsFile = ../../secrets/freescout-app-key.umbriel;
    restartUnits = [ "postsrsd.service" ];
  };
}
