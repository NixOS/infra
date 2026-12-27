{
  imports = [
    ../production.nix
  ];

  # 18 Cores (12P+6S), 48 GB RAM, 512 TB Disk
  # split into 4 jobs with 3P/12G
  nix.settings = {
    cores = 3;
    max-jobs = 4;
    system-features = [ "big-parallel" ];
  };

  services.hydra-queue-builder-dev.settings.load1Threshold = 18.0;

  services.fast-nix-gc.ensureFree = "200G"; # per hour
}
