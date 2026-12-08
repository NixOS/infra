{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:

{
  imports = [
    inputs.fast-nix-gc.nixosModules.default
  ];

  nix = {
    nrBuildUsers = config.nix.settings.max-jobs + 32;

    settings = {
      accept-flake-config = false;
      builders-use-substitutes = true;
      extra-experimental-features = [
        "nix-command"
        "flakes"
      ];
      trusted-users = [
        "build"
        "root"
      ];
      max-silent-time = 10800; # 3h
    };
  };

  # TODO: this is temporary workaround for chromium fetches
  # https://github.com/NixOS/nixpkgs/pull/576960#issuecomment-6355360111
  systemd.services.nix-daemon.serviceConfig.Environment = "NIX_CURL_FLAGS=--header=Cookie:gi=0";

  services.fast-nix-gc = {
    enable = true;
    automatic = true;
    dates = "hourly";
    ensureFree = "30%"; # some breathing room for zfs
    keepRecent = "24h";
  };

  systemd.services.prune-stale-nix-builds = {
    description = "Prune stale nix build roots";
    startAt = "hourly";
    unitConfig.Documentation = "https://github.com/NixOS/nix/issues/5207";
    serviceConfig = {
      ExecStart = lib.concatStringsSep " " [
        (lib.getExe pkgs.findutils)
        "/nix/var/nix/builds"
        "-mindepth 1"
        "-maxdepth 1"
        "-type d"
        "-mtime +1" # days
        "-exec rm -rf {} +"
      ];
    };
  };
}
