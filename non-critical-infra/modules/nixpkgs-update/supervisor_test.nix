{ pkgs, ... }:

pkgs.runCommand "nixpkgs-update-supervisor-test"
  {
    buildInputs = [
      (pkgs.python3.withPackages (ps: [ ps.asyncinotify ]))
      pkgs.socat
    ];
    files = pkgs.lib.fileset.toSource {
      root = ./.;
      fileset = pkgs.lib.fileset.unions [
        ./scheduler_replay.py
        ./supervisor.py
        ./supervisor_test.py
        ./worker.bash
        ./metrics.py
        ./metrics_test.py
      ];
    };
  }
  ''
    python3 $files/supervisor_test.py
    python3 $files/metrics_test.py
    touch $out
  ''
