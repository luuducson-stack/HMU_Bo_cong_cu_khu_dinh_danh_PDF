# Pinned nixpkgs and the Python environment HMU needs on NixOS.
# Shared by shell.nix and (later) the NixOS VM test, so both run exactly the same packages.
# Not a function: `import ./nix/pkgs.nix` gives the attribute set directly.
let
  # Head of the nixos-26.11 channel branch on 2026-12-20. Channel branches only advance after
  # Hydra built them, so every package below is in the binary cache.
  nixpkgs = fetchTarball {
    url = "https://github.com/NixOS/nixpkgs/archive/1fbe61b5b2777efca71359c92e61e1a638760997.tar.gz";
    sha256 = "0vv3cwqzms32d2qhqdjp9dk935w166qyd1fs3hi7y74p761654dw";
  };

  pkgs = import nixpkgs {
    system = "x86_64-linux"; # only x86_64-linux is supported
    config = { }; # ignore ~/.config/nixpkgs so every machine evaluates the same
    overlays = [ ];
  };

  python = pkgs.python312;

  # PyMuPDF and pypdf are installed from the official PyPI wheels, not taken from nixpkgs:
  # nixpkgs has other versions (pymupdf 1.28.x, pypdf 7.x), and requirements.txt pins
  # pymupdf==1.26.6 and pypdf==6.10.0 for Windows. The PyMuPDF manylinux wheel bundles the same
  # MuPDF build as the Windows wheel, so a page rasterised on NixOS should match Windows pixel
  # for pixel. nixpkgs' own pymupdf builds MuPDF from source with system libraries and would not.
  # The two versions below must match requirements.txt (tests/nixos/test_nix_files.py checks it).
  pymupdf = python.pkgs.buildPythonPackage {
    pname = "pymupdf";
    version = "1.26.6";
    format = "wheel";
    src = pkgs.fetchurl {
      url = "https://files.pythonhosted.org/packages/4f/bf/6e02e3d84b32c137c71a0a3dcdba8f2f6e9950619a3bc272245c7c06a051/pymupdf-1.26.6-cp310-abi3-manylinux_2_28_x86_64.whl";
      hash = "sha256-d3fQtxJMLryUhJU2tqH7hdFY3zudhzk15jA2VZORU0w=";
    };
    # The wheel bundles libmupdf; it only needs libstdc++ and libgcc_s from the system.
    nativeBuildInputs = [ pkgs.autoPatchelfHook ];
    buildInputs = [ pkgs.stdenv.cc.cc.lib ];
    pythonImportsCheck = [
      "pymupdf"
      "fitz"
    ];
  };

  pypdf = python.pkgs.buildPythonPackage {
    pname = "pypdf";
    version = "6.10.0";
    format = "wheel";
    src = pkgs.fetchurl {
      url = "https://files.pythonhosted.org/packages/55/f2/7ebe366f633f30a6ad105f650f44f24f98cb1335c4157d21ae47138b3482/pypdf-6.10.0-py3-none-any.whl";
      hash = "sha256-kABelZ4VlsbmyEyLCtODKFs+FwEXUc7dF/LOj838ht4=";
    };
    pythonImportsCheck = [ "pypdf" ];
  };

  pythonEnv = python.withPackages (ps: [
    pymupdf
    pypdf
    ps.tkinter
  ]);

  # Tesseract 5 with the Vietnamese and English models (what the OCR step calls as `vie+eng`).
  tesseract = pkgs.tesseract.override {
    enableLanguages = [
      "eng"
      "vie"
    ];
  };
in
{
  inherit pkgs tesseract;
  python = pythonEnv;
  # Everything the app starts as a program: python itself, tesseract for OCR, zenity for the
  # folder picker, xdg-user-dir for the Desktop path, xdg-open for "open folder".
  runtimeInputs = [
    pythonEnv
    tesseract
    pkgs.zenity
    pkgs.xdg-user-dirs
    pkgs.xdg-utils
  ];
}
