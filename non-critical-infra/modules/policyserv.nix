{
  config,
  ...
}:

{
  imports = [
    ./nginx.nix
  ];

  sops.secrets."policyserv-env" = {
    sopsFile = ../secrets/policyserv-env.caliban;
    format = "binary";
    restartUnits = [ "policyserv.service" ];
  };

  services.policyserv = {
    enable = true;
    environmentFiles = [
      # contains credentials and policy
      config.sops.secrets."policyserv-env".path
    ];
    settings = {
      PS_ALLOWED_WEBHOOK_DOMAINS = "maubot.matrix.nixos.org";
      PS_EVENT_FETCH_SERVERS = "nixos.org";
      PS_HOMESERVER_ALLOWED_NETWORKS = "0.0.0.0/0,::/0";
      PS_HOMESERVER_MEDIA_CLIENT_URL = "https://matrix.nixos.org";
      PS_HOMESERVER_NAME = "msc4284.matrix.nixos.org";
      PS_HTTP_BIND = "[::]:8900";
      PS_HTTP_METRICS_BIND = "[::]:8901";
      PS_JOIN_LOCALPAT = "policyserv";
      PS_JOIN_SERVER = "nixos.org";
      # https://matrix.nixos.org/_matrix/key/v2/server
      PS_KEY_QUERY_SERVER = "nixos.org,ed25519:j8tsLm,ysJrOC8kica9QA/fOCQT/lHJvcyCDnr1lCvXN0wsxwA";
      PS_SUPPORT_ADMIN_CONTACTS = "infra+msc4284@nixos.org";
      PS_SUPPORT_SECURITY_CONTACTS = "security+msc4284@nixos.org";
      PS_TRUSTED_ORIGINS = "nixos.org,lossy.network";
    };
  };

  services.nginx.virtualHosts.${config.services.policyserv.settings.PS_HOMESERVER_NAME} = {
    enableACME = true;
    locations."/metrics" = {
      proxyPass = "http://${config.services.policyserv.settings.PS_HTTP_METRICS_BIND}";
      extraConfig = ''
        allow 37.27.99.100;
        allow 2a01:4f9:3070:15e0::1;
        deny all;
      '';
    };
  };

  sops.secrets."policyserv-setup-bot-env" = {
    sopsFile = ../secrets/policyserv-setup-bot-env.caliban;
    format = "binary";
    restartUnits = [ "policyserv-setup-bot.service" ];
  };

  services.policyserv-setup-bot = {
    enable = true;
    environmentFiles = [
      # contains credentials and policy
      config.sops.secrets."policyserv-setup-bot-env".path
    ];
    settings = {
      APPEAL_DIRECTIONS = "To appeal this decision, please contact moderation@nixos.org";
      HEALTHZ_BIND = "127.0.0.1:8902";
      HOMESERVER_URL = "https://matrix.nixos.org";
      POLICYSERV_BASE_URL = "https://msc4284.matrix.nixos.org";
      POLICYSERV_EVENT_SIGNING_KEY = "pnBcJAVyvvhU/p2RFfSE684MVVTvI85f/3aSdtKd4Yc";
      POLICYSERV_SERVER_NAME = "msc4282.matrix.nixos.org";
      SAFETY_TEAM_ROOM_ID = "!FVYzzQlBqfkRoAkFXT:nixos.org";
    };
  };
}
