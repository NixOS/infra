{
  config,
  lib,
  pkgs,
  inputs,
  ...
}:

let
  narCache = "/var/cache/hydra/nar-cache";
in

{
  imports = [
    inputs.hydra.nixosModules.hydra
  ];

  nix = {
    package = config.services.hydra-dev.package.nix;

    settings = {
      # gc outputs as well, since they are served from the cache
      keep-outputs = lib.mkForce false;

      # retry uploads (yes, uploads) harder; defaults to 5 otherwise
      download-attempts = 32;
    };

    gc = {
      automatic = true;
      options = ''--max-freed "$((400 * 1024**3 - 1024 * $(df -P -k /nix/store | tail -n 1 | ${pkgs.gawk}/bin/awk '{ print $4 }')))"'';
      dates = "03,09,15,21:15";
    };
  };

  # Create temporary directory for the NAR cache
  systemd.tmpfiles.settings."hydra" = {
    "/var/cache/hydra".d = {
      mode = "0755";
      user = "hydra";
      group = "hydra";
    };
    ${narCache}.d = {
      mode = "0775";
      user = "hydra";
      group = "hydra";
      age = "1d";
    };
  };

  systemd.services.hydra-prune-build-logs = {
    description = "Clean up old build logs";
    startAt = "weekly";
    serviceConfig = {
      User = "hydra-queue-runner";
      Group = "hydra";
      ExecStart = lib.concatStringsSep " " [
        (lib.getExe pkgs.findutils)
        "/var/lib/hydra/build-logs/"
        "-ignore_readdir_race"
        "-type"
        "f"
        "-mtime"
        "+213" # days (~7 months, roughly one release cycle)
        "-delete"
      ];
    };
  };

  # Don't rate-limit the journal.
  services.journald.settings.Journal.RateLimitBurst = 0;

  age.secrets.hydra-github-client-secret = {
    file = ./secrets/hydra-github-client-secret.age;
    owner = "hydra-www";
    group = "hydra";
  };

  services.hydra-dev = {
    enable = true;
    logo = ./hydra-logo.png;
    hydraURL = "https://hydra.nixos.org";
    notificationSender = "hydra@${config.networking.fqdn}";
    useSubstitutes = false;
    settings = {
      # Database
      max_db_connections = 350;

      # Web
      max_servers = lib.mkForce 30; # hydra presets in config section

      # Policy
      max_unsupported_time = 86400;

      # Binary cache
      store_uri = [
        "s3://nix-cache?${
          lib.concatStringsSep "&" [
            "secret-key=/var/lib/hydra/queue-runner/keys/cache.nixos.org-1/secret"
            "write-nar-listing=1"
            "compression=zstd"
            "compression-level=19"
            "ls-compression=zstd"
            "log-compression=zstd"
            "index-debug-info=true"
          ]
        }"
      ];
      server_store_uri = "https://cache.nixos.org?local-nar-cache=${narCache}";
      binary_cache_public_uri = "https://cache.nixos.org";

      # Queue Runner
      queue_runner_endpoint = "http://${config.services.hydra-queue-runner-dev.rest.address}:${toString config.services.hydra-queue-runner-dev.rest.port}";

      # Logging
      log_prefix = "https://cache.nixos.org/";
      upload_logs_to_binary_cache = true;
      compress_build_logs = false; # conflicts with upload_logs_to_binary_cache
      ws_endpoint = "wss://hydra.nixos.org/ws";

      # Plugins
      plugins.session.cache_size = "32m";

      # Login with GitHub App
      github_client_id = "Ov23liat892hkVARixsT";
      github_client_secret_file = config.age.secrets.hydra-github-client-secret.path;

    };
  };

  # https://github.com/NixOS/hydra/blob/master/nixos-modules/evaluator-module.nix
  services.hydra-evaluator-dev.settings = {
    # policy
    allow_import_from_derivation = false;
    allow_unrestricted_eval = false;

    # resources
    max_concurrent_evals = 1;
    evaluator_workers = 16;
    evaluator_max_memory_size = 4096;
  };

  # https://github.com/NixOS/hydra/blob/master/nixos-modules/ws-server-module.nix
  services.hydra-ws-dev = {
    enable = true;
    settings.maxDbConnections = 128;
  };

  # eats memory as if it was free
  services.hydra-notify-dev.enable = false;
}
