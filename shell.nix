# Environment for running HMU on NixOS: `nix-shell` (no flakes). Packages are in nix/pkgs.nix.
let
  hmu = import ./nix/pkgs.nix;
in
hmu.pkgs.mkShell {
  packages = hmu.runtimeInputs;
  # The updater skips pip when HMU_NIX is set: dependencies come from this file instead.
  HMU_NIX = "1";
  # The update button follows this branch (default dev-2.0). Switch it to "dev-2.0" when nixos/port is merged.
  HMU_UPDATE_BRANCH = "nixos/port";
  PYTHONIOENCODING = "utf-8";
}
