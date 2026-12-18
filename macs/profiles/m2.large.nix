{
  imports = [
    ../production.nix
  ];

  # 8 Cores, 24 GB RAM, 1 TB Disk
  # split into 2 jobs with 4C/12G
  nix.settings = {
    cores = 2;
    max-jobs = 4;
  };

  services.fast-nix-gc.ensureFree = "200G"; # per hour
}
