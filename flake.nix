{
  description = "NEXORA SYSTEMS v2.1 — development environment";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
    in
    {
      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [
          python313
          git
          uv
        ];

        LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [ pkgs.stdenv.cc.cc.lib pkgs.zlib ];
        shellHook = ''
          echo ""
          echo "NEXORA SYSTEMS v2.1"
          echo "Development environment loaded."
          echo "Python: $(python --version)"
          echo ""
        '';
      };
    };
}