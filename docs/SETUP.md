# Setup

How to prepare a computer for working on Sesame, on macOS or Windows (11, or 10 version 1809 or later). Do it once per computer, top to bottom. You need a GitHub account with access to `EdoConfo/Sesame` and to the "Sesame" project board. Python does not need to be installed: uv installs the right version.

Windows commands run in PowerShell. Close and reopen the terminal after each install.

| # | What | macOS | Windows | Check | Expected |
| --- | --- | --- | --- | --- | --- |
| 1 | Homebrew (macOS only, installs Git too) | `/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"`, then on Apple Silicon `echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile` | — | `brew --version` | `Homebrew 4...` |
| 2 | Git | installed with Homebrew | `winget install --id Git.Git -e` | `git --version` | `git version 2...` |
| 3 | GitHub CLI | `brew install gh` | `winget install --id GitHub.cli -e` | `gh --version` | `gh version 2...` |
| 4 | uv | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` | `uv --version` | `uv 0...` |
| 5 | System libraries for PyTorch | — | `winget install --id Microsoft.VCRedist.2015+.x64 -e` | `winget list --id Microsoft.VCRedist.2015+.x64` | one installed package |
| 6 | GitHub sign-in | `gh auth login`, then `gh auth refresh -s project` | same | `gh auth status` | `Logged in to github.com account <you>`, with `project` and `repo` among the token scopes |
| 7 | Board access | accept the invitation from the GitHub notification | same | `gh project view 5 --owner EdoConfo` | the "Sesame" project |
| 8 | Commit identity | `git config --global user.name "Name Surname"` and `git config --global user.email "your-github-email"` | same | `git config --global user.name` and `git config --global user.email` | your name and the email of your GitHub account (or its `noreply` address) |
| 9 | Long paths in Git | — | `git config --global core.longpaths true` | `git config --global core.longpaths` | `true` |
| 10 | Long paths in Windows | — | as administrator: `New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name "LongPathsEnabled" -Value 1 -PropertyType DWORD -Force`, then restart | `(Get-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem).LongPathsEnabled` | `1` |
| 11 | Repository | `gh repo clone EdoConfo/Sesame` | from a short path such as `C:\dev`: `gh repo clone EdoConfo/Sesame` | `git -C Sesame status --short --branch` | `## main...origin/main` |
| 12 | Node.js LTS (frontend, later) | `brew install node` | `winget install --id OpenJS.NodeJS.LTS -e` | `node --version` | `v22...` or newer |
| 13 | LaTeX (report, later) | `brew install --cask mactex-no-gui` (about 5 GB) | `winget install --id MiKTeX.MiKTeX -e` | `latexmk -v` | `Latexmk, John Collins...` |
| 14 | Perl for `latexmk` (later) | included in macOS | `winget install --id StrawberryPerl.StrawberryPerl -e` | `perl -v` | `This is perl 5...` |
| 15 | MiKTeX missing packages (later) | — | `initexmf --set-config-value "[MPM]AutoInstall=1"` | `initexmf --show-config-value "[MPM]AutoInstall"` | `1` |

Notes:

- On Windows, if `winget` is missing, install **App Installer** from the Microsoft Store. The first time, `winget` asks you to accept the package agreements; `--accept-source-agreements --accept-package-agreements` accepts them in advance.
- On Windows, a program just installed is not found until the terminal is reopened. In an open PowerShell, reload the PATH with `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')`.
- On macOS, the Homebrew installer asks for your password; on Windows, some installers ask for permission in a separate window.
- On Intel Macs, install uv with the official installer as above: Homebrew would build it from source.
- Long paths matter because some libraries have paths over the 260 characters Windows allows by default.
