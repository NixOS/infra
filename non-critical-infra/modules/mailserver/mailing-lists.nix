{
  imports = [ ./mailing-lists-options.nix ];

  # If you wish to hide your email address, you can encrypt it with SOPS. Just
  # run `nix run .#encrypt-email address -- --help` and follow the instructions.
  #
  # If you wish to set up a login account for sending/storing email, you must generate
  # an encrypted password. Run `nix run .#encrypt-email login -- --help` and
  # follow the instructions.
  mailing-lists = {
    # nixcon.org
    "hostmaster@nixcon.org" = {
      forwardTo = [
        "infra@nixos.org"
      ];
    };

    "orgateam@nixcon.org" = {
      forwardTo = [
        "nixcon@nixos.org"
      ];
    };

    # nixos.org
    "abuse@nixos.org" = {
      forwardTo = [
        "infra@nixos.org"
      ];
    };

    "docuseal-noreply@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/docuseal-noreply-email-login.umbriel;
        storeEmail = false;
      };
    };

    "dmarc@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/dmarc-email-login.umbriel;
        storeEmail = true;
      };
    };

    "finance@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/finance-email-login.umbriel;
        storeEmail = true;
      };
    };

    "hardware@nixos.org" = {
      forwardTo = [
        "joerg.hardware@thalheim.io"
        ../../secrets/0x4A6F-hardware-email-address.umbriel # https://github.com/0x4A6F
        ../../secrets/ra33it0-email-address.umbriel # https://github.com/Ra33it0
        ../../secrets/rosscomputerguy-email-address.umbriel # https://github.com/rosscomputerguy
      ];
      loginAccount = {
        encryptedHashedPassword = ../../secrets/hardware-email-login.umbriel;
        storeEmail = true;
      };
    };

    "foundation@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/foundation-email-login.umbriel;
        storeEmail = true;
      };
    };

    "christina@nixos.org" = {
      forwardTo = [
        ../../secrets/cafkafk-email-address.umbriel # https://github.com/cafkafk
      ];
    };

    "infinisil@nixos.org" = {
      forwardTo = [
        "nixos@infinisil.com"
      ];
    };

    "john_ericson@nixos.org" = {
      forwardTo = [
        ../../secrets/Ericson2314-email-address.umbriel # https://github.com/Ericson2314
      ];
    };

    "lassulus@nixos.org" = {
      forwardTo = [
        "nixos@lassul.us"
      ];
    };

    "philip@nixos.org" = {
      forwardTo = [
        "philip.taron+nixos@gmail.com"
      ];
    };

    "luj@nixos.org" = {
      forwardTo = [
        "nixos@malka.sh"
      ];
    };

    "raf@nixos.org" = {
      forwardTo = [
        ../../secrets/6o1H5fNKheyV1WzhUc1P5AJZDxm4cSRO-email-address.umbriel # https://github.com/notashelf
      ];
    };

    "tomberek@nixos.org" = {
      forwardTo = [
        "tomberek+nixos@gmail.com"
      ];
    };

    "fundraising@nixos.org" = {
      forwardTo = [
        "foundation@nixos.org"
      ];
    };

    "hexa@nixos.org" = {
      forwardTo = [
        ../../secrets/mweinelt-email-address.umbriel # https://github.com/mweinelt
      ];
      loginAccount = {
        encryptedHashedPassword = ../../secrets/hexa-email-login.umbriel;
        storeEmail = false;
      };
    };

    "hostmaster@nixos.org" = {
      forwardTo = [
        "infra@nixos.org"
      ];
    };

    "infra@nixos.org" = {
      forwardTo = [
        ../../secrets/mweinelt-email-address.umbriel # https://github.com/mweinelt
        ../../secrets/vcunat-email-address.umbriel # https://github.com/vcunat
        ../../secrets/Mic92-email-address.umbriel # https://github.com/Mic92
      ];
    };

    "marketing@nixos.org" = {
      forwardTo = [
        ../../secrets/idabzo-email-address.umbriel # https://github.com/idabzo
        ../../secrets/avocadoom-email-address.umbriel # https://discourse.nixos.org/u/avocadoom
        ../../secrets/djacu-email-address.umbriel # https://discourse.nixos.org/u/djacu
        ../../secrets/flyfloh-email-address.umbriel # https://discourse.nixos.org/u/flyfloh
      ];
    };

    "moderation@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/moderation-email-login.umbriel;
        storeEmail = true;
      };
    };

    "elections@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/elections-email-login.umbriel;
        storeEmail = true;
      };
    };

    "k900@nixos.org" = {
      forwardTo = [
        "nixos@0upti.me"
      ];
    };

    "niklaskorz@nixos.org" = {
      forwardTo = [
        "nixos@niklaskorz.de"
      ];
    };

    "ngi@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/ngi-nixos-org-email-login.umbriel;
        storeEmail = true;
      };
    };

    "nixpkgs-core@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/nixpkgs-core-email-login.umbriel;
        storeEmail = true;
      };
    };

    "nixcon@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/nixcon-email-login.umbriel;
        storeEmail = true;
      };
    };

    "cfp@nixcon.org" = {
      forwardTo = [
        "nixcon@nixos.org"
      ];
    };

    "partnerships@nixos.org" = {
      forwardTo = [
        "foundation@nixos.org"
      ];
    };

    "postmaster@nixos.org" = {
      forwardTo = [
        "infra@nixos.org"
      ];
    };

    "rob@nixos.org" = {
      forwardTo = [
        ../../secrets/rbvermaa-email-address.umbriel # https://github.com/rbvermaa
      ];
    };

    "robert@nixos.org" = {
      forwardTo = [
        ../../secrets/roberth-email-address.umbriel # https://github.com/roberth
      ];
    };

    "ron@nixos.org" = {
      forwardTo = [
        ../../secrets/refroni-email-address.umbriel # https://github.com/refroni
      ];
    };

    "security@nixos.org" = {
      forwardTo = [
        ../../secrets/mweinelt-email-address.umbriel # https://github.com/mweinelt
        ../../secrets/LeSuisse-email-address.umbriel # https://github.com/LeSuisse
        ../../secrets/leona-ya-email-address.umbriel # https://github.com/leona-ya
      ];
    };

    "noreply-securitytracker@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/securitytracker-noreply-email-login.umbriel;
        storeEmail = false;
      };
    };

    "sponsor@nixos.org" = {
      forwardTo = [
        "steering@nixos.org"
        "foundation@nixos.org"
      ];
    };

    "steering@nixos.org" = {
      loginAccount = {
        encryptedHashedPassword = ../../secrets/steering-email-login.umbriel;
        storeEmail = true;
      };
    };

    "summer@nixos.org" = {
      forwardTo = [
        ../../secrets/edolstra-summer-email-address.umbriel # https://github.com/edolstra
        ../../secrets/MMesch-email-address.umbriel # https://github.com/MMesch
        ../../secrets/bryanhonof-email-address.umbriel # https://github.com/bryanhonof
        ../../secrets/tomberek-email-address.umbriel # https://github.com/tomberek
        ../../secrets/gytis-ivaskevicius-email-address.umbriel # https://github.com/gytis-ivaskevicius
        ../../secrets/ysndr-email-address.umbriel # https://github.com/ysndr
        ../../secrets/DieracDelta-email-address.umbriel # https://github.com/DieracDelta
      ];
    };

    "sysadmin@nixos.org" = {
      forwardTo = [
        ../../secrets/edolstra-admin-email-address.umbriel # https://github.com/edolstra
        ../../secrets/zimbatm-admin-email-address.umbriel # https://github.com/zimbatm
      ];
    };

    "webmaster@nixos.org" = {
      forwardTo = [
        "infra@nixos.org"
      ];
    };

    "wiki@nixos.org" = {
      forwardTo = [
        ../../secrets/lassulus-wiki-email-address.umbriel # https://github.com/lassulus
        ../../secrets/Mic92-wiki-email-address.umbriel # https://github.com/Mic92
      ];
    };

    "winter@nixos.org" = {
      forwardTo = [
        ../../secrets/winterqt-email-address.umbriel # https://github.com/winterqt
      ];
    };

    "xsa@nixos.org" = {
      forwardTo = [
        ../../secrets/lach-xsa-email-address.umbriel # https://github.com/CertainLach
        ../../secrets/hehongbo-xsa-email-address.umbriel # https://github.com/hehongbo
        ../../secrets/sigmasquadron-xsa-email-address.umbriel # https://github.com/SigmaSquadron
      ];
    };

    # Primary point of contact for https://github.com/google/oss-fuzz reports
    # for https://github.com/NixOS/nix. Subset of https://nixos.org/community/teams/nix.
    "nix.oss-fuzz@nixos.org" = {
      forwardTo = [
        ../../secrets/xokdvium-email-address.umbriel # https://github.com/xokdvium
        # TODO: Include other interested nix team members.
      ];
    };
  };
}
