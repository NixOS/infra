{ pkgs, ... }:

{
  imports = [
    ../../modules/common.nix
    ../../modules/nftables.nix
    ../../modules/prometheus
  ];

  boot.zfs.forceImportRoot = false;

  time.timeZone = "UTC";

  systemd.services.openssh.enable = true;
  users.users.root.openssh.authorizedKeys.keys = (import ../../keys.nix).ssh.groups.infra;

  environment.systemPackages = with pkgs; [ neovim ];

  security.acme.acceptTerms = true;
  security.acme.defaults.email = "infra@nixos.org";
}
