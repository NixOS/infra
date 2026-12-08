{
  config,
  inputs,
  lib,
  pkgs,
  ...
}:

{
  imports = [
    inputs.fast-nix-gc.darwinModules.default
  ];

  environment.systemPackages = [
    config.nix.package
  ];

  system.activationScripts.preActivation.text = lib.mkIf pkgs.stdenv.hostPlatform.isAarch64 (
    lib.mkBefore ''
      if [ ! -e /Library/Apple/usr/libexec/oah/libRosettaRuntime ]; then
        echo "Installing Rosetta and accepting its license."
        /usr/sbin/softwareupdate --install-rosetta --agree-to-license
      fi
    ''
  );

  nix = {
    settings = {
      extra-experimental-features = [
        "nix-command"
        "flakes"
      ];
      max-silent-time = 7200; # 2h
      timeout = 43200; # 12h
    };
  };

  services.fast-nix-gc = {
    enable = true;
    automatic = true;
    deleteOlderThan = "30d";
    startCalendarInterval = [
      {
        Minute = 15;
      }
    ];
  };

}
