{ config, pkgs, ... }:

{
  imports = [
    ./nginx.nix
    ./postgresql.nix
  ];

  fileSystems."/var/lib/matrix-synapse" = {
    device = "zroot/root/matrix-synapse";
    fsType = "zfs";
    options = [ "zfsutil" ];
  };

  services.postgresql = {
    ensureUsers = [
      {
        name = "matrix-synapse";
        ensureDBOwnership = true;
      }
    ];
    # Insufficient to create the database with the correct collation
    # https://github.com/element-hq/synapse/blob/develop/docs/postgres.md#set-up-database
    ensureDatabases = [ "matrix-synapse" ];
  };

  services.postgresqlBackup.databases = [ "matrix-synapse" ];

  services.redis.servers.matrix-synapse = {
    enable = true;
  };

  environment.systemPackages = with pkgs; [ synadm ];

  services.backup.includesZfsDatasets = [ "/var/lib/matrix-synapse" ];

  sops.secrets.matrix-synapse-signing-key = {
    sopsFile = ../secrets/matrix-synapse-signing-key.caliban;
    format = "binary";
    path = "/var/lib/matrix-synapse/nixos.org.signing.key";
    mode = "0600";
    owner = "matrix-synapse";
    group = "matrix-synapse";
  };

  sops.secrets.matrix-synapse-secrets = {
    sopsFile = ../secrets/matrix-synapse-secrets.caliban;
    format = "binary";
    path = "/var/keys/matrix-synapse-secrets.conf";
    mode = "0600";
    owner = "matrix-synapse";
    group = "matrix-synapse";
  };

  systemd.services.matrix-synapse.serviceConfig.SupplementaryGroups = [ "redis-matrix-synapse" ];

  services.matrix-synapse = {
    enable = true;
    enableRegistrationScript = false; # not compatible with unix sockets
    withJemalloc = true;

    extraConfigFiles = [ config.sops.secrets.matrix-synapse-secrets.path ];

    configureRedisLocally = true;

    workers =
      let
        mkClientWorker = idx: {
          worker_app = "synapse.app.generic_worker";
          worker_listeners = [
            {
              path = "/run/matrix-synapse/client${toString idx}.sock";
              type = "http";
              x_forwarded = true;
              resources = [
                {
                  compress = true;
                  names = [
                    "client"
                    "metrics"
                  ];
                }
              ];
            }
          ];
        };

        mkFederationSender = idx: {
          worker_app = "synapse.app.generic_worker";
          worker_listeners = [
            {
              path = "/run/matrix-synapse/federation_sender${toString idx}.sock";
              type = "http";
              x_forwarded = true;
              resources = [
                {
                  names = [
                    "federation"
                    "metrics"
                  ];
                }
              ];
            }
          ];
        };

        mkFederationReceiver = idx: {
          worker_app = "synapse.app.generic_worker";
          worker_listeners = [
            {
              path = "/run/matrix-synapse/federation_receiver${toString idx}.sock";
              type = "http";
              x_forwarded = true;
              resources = [
                {
                  names = [
                    "federation"
                    "metrics"
                  ];
                }
              ];
            }
          ];
        };

        mkStreamWriter = idx: {
          worker_app = "synapse.app.generic_worker";
          worker_listeners = [
            {
              path = "/run/matrix-synapse/stream_writer${toString idx}.sock";
              type = "http";
              x_forwarded = true;
              resources = [
                {
                  names = [
                    "replication"
                    "metrics"
                  ];
                }
              ];
            }
          ];
        };

      in
      {
        client1 = mkClientWorker 1;
        client2 = mkClientWorker 2;
        client3 = mkClientWorker 3;
        client4 = mkClientWorker 4;
        federation_sender1 = mkFederationSender 1;
        federation_sender2 = mkFederationSender 2;
        federation_receiver1 = mkFederationReceiver 1;
        federation_receiver2 = mkFederationReceiver 2;
        stream_writer1 = mkStreamWriter 1;
      };

    # https://github.com/element-hq/synapse/blob/master/docs/usage/configuration/config_documentation.md
    settings = {
      enable_metrics = true;

      server_name = "nixos.org";
      signing_key_path = config.sops.secrets.matrix-synapse-signing-key.path;
      public_baseurl = "https://matrix.nixos.org";
      admin_contact = "infra@nixos.org";
      web_client_location = "https://matrix.to/#/#community:nixos.org";

      allow_public_rooms_over_federation = true;
      allow_public_rooms_without_auth = true;

      max_upload_size = "50M";

      media_retention = {
        local_media_lifetime = "90d";
        remote_media_lifetime = "14d";
      };

      database = {
        name = "psycopg2";
        args = {
          host = "/run/postgresql";
        };
      };

      redis = {
        enabled = true;
        path = config.services.redis.servers.matrix-synapse.unixSocket;
      };

      send_federation = false;
      federation_sender_instances = [
        "federation_sender1"
        "federation_sender2"
      ];

      stream_writers = {
        events = [
          "stream_writer1"
        ];
      };

      instance_map = {
        main = {
          path = "/run/matrix-synapse/replication.sock";
        };
        federation_sender1 = {
          path = "/run/matrix-synapse/federation_sender1.sock";
        };
        federation_sender2 = {
          path = "/run/matrix-synapse/federation_sender2.sock";
        };
        stream_writer1 = {
          path = "/run/matrix-synapse/stream_writer1.sock";
        };
      };

      listeners = [
        {
          type = "http";
          path = "/run/matrix-synapse/main.sock";
          mode = "0660";
          resources = [
            {
              compress = true;
              names = [
                "client"
                "metrics"
              ];
            }
            {
              compress = false;
              names = [ "federation" ];
            }
          ];
        }
        {
          path = "/run/matrix-synapse/replication.sock";
          type = "http";
          resources = [
            { names = [ "replication" ]; }
          ];
        }
      ];
    };
  };

  systemd.services.nginx.serviceConfig.SupplementaryGroups = [ "matrix-synapse" ];

  services.nginx = {
    clientMaxBodySize = config.services.matrix-synapse.settings.max_upload_size;
    appendConfig = ''
      worker_processes auto;
    '';
    eventsConfig = ''
      worker_connections 4096;
    '';
    upstreams = {
      synapse_main.servers = {
        "unix:/run/matrix-synapse/main.sock" = { };
      };
      synapse_client = {
        servers = {
          "unix:/run/matrix-synapse/client1.sock" = { };
          "unix:/run/matrix-synapse/client2.sock" = { };
          "unix:/run/matrix-synapse/client3.sock" = { };
          "unix:/run/matrix-synapse/client4.sock" = { };
        };
      };
      synapse_client1.servers = {
        "unix:/run/matrix-synapse/client1.sock" = { };
      };
      synapse_client2.servers = {
        "unix:/run/matrix-synapse/client2.sock" = { };
      };
      synapse_client3.servers = {
        "unix:/run/matrix-synapse/client1.sock" = { };
      };
      synapse_client4.servers = {
        "unix:/run/matrix-synapse/client2.sock" = { };
      };
      synapse_federation_receivers = {
        servers = {
          "unix:/run/matrix-synapse/federation_receiver1.sock" = { };
          "unix:/run/matrix-synapse/federation_receiver2.sock" = { };
        };
        extraConfig = ''
          ip_hash;
        '';
      };
      synapse_federation_receiver1.servers = {
        "unix:/run/matrix-synapse/federation_receiver1.sock" = { };
      };
      synapse_federation_receiver2.servers = {
        "unix:/run/matrix-synapse/federation_receiver2.sock" = { };
      };
      synapse_federation_sender1.servers = {
        "unix:/run/matrix-synapse/federation_sender1.sock" = { };
      };
      synapse_federation_sender2.servers = {
        "unix:/run/matrix-synapse/federation_sender2.sock" = { };
      };
      synapse_stream_writer1.servers = {
        "unix:/run/matrix-synapse/stream_writer1.sock" = { };
      };
    };
    appendHttpConfig = ''
      # Updated for 1.159.0
      # https://github.com/element-hq/synapse/blob/develop/docs/workers.md
      map $request_uri $matrix_backend {
        default synapse_main;

        # Event sending requests
        ~^/_matrix/client/(api/v1|r0|v3|unstable)/rooms/.*/redact synapse_client;
        ~^/_matrix/client/(api/v1|r0|v3|unstable)/rooms/.*/send synapse_client;
        ~^/_matrix/client/(api/v1|r0|v3|unstable)/rooms/.*/state/ synapse_client;
        ~^/_matrix/client/(api/v1|r0|v3|unstable)/rooms/.*/(join|invite|leave|ban|unban|kick)$ synapse_client;
        ~^/_matrix/client/(api/v1|r0|v3|unstable)/join/ synapse_client;
        ~^/_matrix/client/(api/v1|r0|v3|unstable)/knock/ synapse_client;
        ~^/_matrix/client/(api/v1|r0|v3|unstable)/profile/ synapse_client;

        # Federation requests
        ~^/_matrix/federation/v1/version$ synapse_federation_receivers;
        ~^/_matrix/federation/v1/event/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/state/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/state_ids/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/backfill/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/get_missing_events/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/publicRooms synapse_federation_receivers;
        ~^/_matrix/federation/v1/query/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/make_join/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/make_leave/ synapse_federation_receivers;
        ~^/_matrix/federation/(v1|v2)/send_join/ synapse_federation_receivers;
        ~^/_matrix/federation/(v1|v2)/send_leave/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/make_knock/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/send_knock/ synapse_federation_receivers;
        ~^/_matrix/federation/(v1|v2)/invite/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/event_auth/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/timestamp_to_event/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/exchange_third_party_invite/ synapse_federation_receivers;
        ~^/_matrix/federation/v1/user/devices/ synapse_federation_receivers;
        ~^/_matrix/key/v2/query synapse_federation_receivers;
        ~^/_matrix/federation/v1/hierarchy/ synapse_federation_receivers;

        # Inbound federation transaction request
        ~^/_matrix/federation/v1/send/ synapse_federation_receivers;

      }

      map $uri $metrics_backend {
        default "";
        /metrics/main synapse_main;
        /metrics/client1 synapse_client1;
        /metrics/client2 synapse_client2;
        /metrics/client3 synapse_client3;
        /metrics/client4 synapse_client4;
        /metrics/federation_sender1 synapse_federation_sender1;
        /metrics/federation_sender2 synapse_federation_sender2;
        /metrics/federation_receiver1 synapse_federation_receiver1;
        /metrics/federation_receiver2 synapse_federation_receiver2;
        /metrics/stream_writer1 synapse_stream_writer1;
      }
    '';
    virtualHosts."matrix.nixos.org" = {
      forceSSL = true;
      enableACME = true;

      locations."~* ^/_matrix" = {
        proxyPass = "http://$matrix_backend";
      };
      locations."~* ^/_synapse" = {
        proxyPass = "http://synapse_main";
      };
      locations."~ ^/metrics/[^/]+$" = {
        proxyPass = "http://$metrics_backend/_synapse/metrics";
      };
      locations."= /" = {
        return = "301 https://matrix.to/#/#community:nixos.org";
      };
    };
  };
}
