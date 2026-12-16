{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.services.maubot;
in

{
  imports = [
    ./nginx.nix
    ./postgresql.nix
  ];

  services.postgresql = {
    ensureDatabases = [ "maubot" ];
    ensureUsers = [
      {
        name = "maubot";
        ensureDBOwnership = true;
      }
    ];
  };

  services.postgresqlBackup.databases = [ "maubot" ];

  sops.secrets."maubot-config" = {
    sopsFile = ../secrets/maubot-config.caliban;
    owner = "maubot";
    format = "binary";
  };

  services.maubot = {
    enable = true;
    package = pkgs.maubot.override { encryptionSupport = false; };
    extraConfigFile = config.sops.secrets."maubot-config".path;
    plugins = with config.services.maubot.package.plugins; [
      webhook
    ];
    settings = {
      database = "postgresql://maubot@/maubot?host=/run/postgresql";
      server = {
        public_url = "https://maubot.matrix.nixos.org";
        hostname = "::";
        port = 29316;
      };
      homeservers."nixos.org" = {
        url = "https://matrix.nixos.org";
      };
    };
  };

  services.nginx = {
    upstreams."maubot".servers."[${cfg.settings.server.hostname}]:${toString cfg.settings.server.port}" =
      { };
    virtualHosts."${lib.removePrefix "https://" config.services.maubot.settings.server.public_url}" = {
      forceSSL = true;
      enableACME = true;

      locations."/".return = "301 /_matrix/maubot";

      locations."${cfg.settings.server.ui_base_path}/v1/logs" = {
        proxyPass = "http://maubot";
        proxyWebsockets = true;
      };

      locations.${cfg.settings.server.ui_base_path} = {
        proxyPass = "http://maubot";
      };
    };
  };
}
