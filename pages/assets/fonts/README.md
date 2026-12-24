# Fonts

Self-hosted so the demo makes no third-party requests.

- `archivo-var.woff2`: Archivo variable (weight 400 to 800, width 87 to 115), SIL OFL 1.1
  (`Archivo-OFL.txt`). Subset to ASCII plus the punctuation and symbols the page uses;
  a few symbols fall back to the system font.
- `commit-mono-400.woff2`: Commit Mono 1.143 regular, SIL OFL 1.1
  (`CommitMono-OFL.txt`), used for code. Subset to Latin-1 plus the punctuation and symbols
  the page uses.

Built with fontTools (`pyftsubset`-equivalent API).
