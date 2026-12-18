{ inputs, ... }:
{
  flake.darwinConfigurations =
    let
      lib = inputs.nixpkgs.legacyPackages.aarch64-darwin.lib;
      mkNixDarwin =
        hostname: entrypoint: args:
        inputs.darwin.lib.darwinSystem {
          system = args.system or "aarch64-darwin";

          specialArgs = {
            inherit inputs;
          };

          modules = [
            {
              networking = {
                # the name as it appears on the terminal and in the queue-runner
                # inherited by `localHostName` for the flake-ref
                hostName = hostname;
                # the name that propagates into the MDM
                computerName = hostname;
              };

              system.stateVersion = 5;
            }
            entrypoint
          ]
          ++ (args.extraModules or [ ]);
        };
    in
    {
      bootstrap = mkNixDarwin "bootstrap" ./profiles/bootstrap.nix { };

      # M1 8C, 16G, 256G (Hetzner)
      enormous-catfish = mkNixDarwin "enormous-catfish" ./profiles/m1.nix { };
      growing-jennet = mkNixDarwin "growing-jennet" ./profiles/m1.nix { };
      intense-heron = mkNixDarwin "intense-heron" ./profiles/m1.nix { };
      maximum-snail = mkNixDarwin "maximum-snail" ./profiles/m1.nix { };
      sweeping-filly = mkNixDarwin "sweeping-filly" ./profiles/m1.nix { };

      # M1 8C, 16G, 256G (Hosted by Flying-Circus)
      norwegian-blue = mkNixDarwin "norwegian-blue" ./profiles/m1.nix { };

      # M2 8C, 24G, 1TB (Oakhost)
      eager-heisenberg = mkNixDarwin "eager-heisenberg" ./profiles/m2.large.nix { };
      kind-lumiere = mkNixDarwin "kind-lumiere" ./profiles/m2.large.nix { };

      # M1 8C, 16G, 256M (Macstadium)
      nixos-foundation-macstadium-44911207 = mkNixDarwin "mac04.ofborg.org" ./profiles/ofborg-m1.nix {
        extraModules = [
          {
            networking.localHostName = "nixos-foundation-macstadium-44911207";
            ids.gids.nixbld = lib.mkForce 350;
          }
        ];
      };
      nixos-foundation-macstadium-44911104 = mkNixDarwin "mac05.ofborg.org" ./profiles/ofborg-m1.nix {
        extraModules = [
          {
            networking.localHostName = "nixos-foundation-macstadium-44911104";
            ids.gids.nixbld = lib.mkForce 350;
          }
        ];
      };

      # M5, 18C, 48G, 512G (Flying Circus)
      crunchy-frog = mkNixDarwin "crunchy-frog" ./profiles/m5.nix { };
      dead-parrot = mkNixDarwin "dead-parrot" ./profiles/m5.nix { };
      unladen-swallow = mkNixDarwin "unladen-swallow" ./profiles/m5.nix { };
      venezuelan-beaver = mkNixDarwin "venezuelan-beaver" ./profiles/m5.nix { };
    };
}
