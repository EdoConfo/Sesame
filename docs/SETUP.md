# Setup

How to prepare a computer for working on Sesame, on macOS or Windows. Do it once per computer.

## 1. Requirements

- macOS (Apple Silicon or Intel), or Windows 11 / Windows 10 version 1809 or later.
- A GitHub account with access to `EdoConfo/Sesame` and to the "Sesame" project board.
- Python does not need to be installed: uv installs the right version.

## 2. Install the tools

| Tool | Used for | Check |
| --- | --- | --- |
| Git | everything | `git --version` |
| GitHub CLI `gh` | issues, board, pull requests | `gh --version` |
| uv | Python 3.11 and dependencies | `uv --version` |
| Node.js LTS | frontend (later) | `node --version` |
| LaTeX | report and slides (later) | `latexmk -v` |

Install only what is missing. Close and reopen the terminal after installing.

Notes:

- Node.js and LaTeX are needed only for the frontend and the report: they can wait.
- On Windows, a program just installed is not found until the terminal is reopened. In an open PowerShell, reload the PATH with `$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')`.
- The first time, `winget` asks you to accept the package agreements; `--accept-source-agreements --accept-package-agreements` accepts them in advance.
- On macOS, the Homebrew installer asks for your password; on Windows, some installers ask for permission in a separate window.

### macOS

Homebrew (it also installs Git; it asks for your password):

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

On Apple Silicon, add Homebrew to the PATH:

```bash
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
```

```bash
eval "$(/opt/homebrew/bin/brew shellenv)"
```

GitHub CLI and uv (use the official uv installer: on Intel Macs Homebrew builds it from source):

```bash
brew install gh
```

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Later, for the frontend and for the report:

```bash
brew install node
```

```bash
brew install --cask mactex-no-gui
```

### Windows (PowerShell)

If `winget` is missing, install **App Installer** from the Microsoft Store. Then:

```powershell
winget install --id Git.Git -e
```

```powershell
winget install --id GitHub.cli -e
```

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

System libraries needed by PyTorch (they can be missing on a new Windows):

```powershell
winget install --id Microsoft.VCRedist.2015+.x64 -e
```

Later, for the frontend:

```powershell
winget install --id OpenJS.NodeJS.LTS -e
```

Later, for the report: MiKTeX, plus Perl, which `latexmk` needs and MiKTeX does not include. Then, in a new terminal, let MiKTeX install missing packages without asking:

```powershell
winget install --id MiKTeX.MiKTeX -e
```

```powershell
winget install --id StrawberryPerl.StrawberryPerl -e
```

```powershell
initexmf --set-config-value "[MPM]AutoInstall=1"
```

## 3. Sign in and identity

```bash
gh auth login
```

```bash
gh auth refresh -s project
```

Commits must carry your name and the email of your GitHub account (or the `noreply` address GitHub gives you):

```bash
git config --global user.name "Name Surname"
```

```bash
git config --global user.email "your-github-email"
```

## 4. Windows only: long paths

Some libraries have very long paths, and Windows stops at 260 characters by default.

1. Clone the repository in a short path, for example `C:\dev\Sesame`.
2. Enable long paths in Git:

   ```powershell
   git config --global core.longpaths true
   ```

3. Enable long paths in Windows, from PowerShell **as administrator**, then restart:

   ```powershell
   New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name "LongPathsEnabled" -Value 1 -PropertyType DWORD -Force
   ```

## 5. Clone

From the folder that will contain the repository (`C:\dev` on Windows):

```bash
gh repo clone EdoConfo/Sesame
```

## 6. Check

From the `Sesame` folder:

| What | Command | Expected |
| --- | --- | --- |
| Tools | `git --version`, `gh --version`, `uv --version` | a version number for each |
| GitHub sign-in | `gh auth status` | your account, with `project` and `repo` among the token scopes |
| Board | `gh project view 5 --owner EdoConfo` | the "Sesame" project; an error means the invitation was not accepted |
| Identity | `git config --global user.name`, `git config --global user.email` | your name and your GitHub email |
| Long paths, Windows only | `git config --global core.longpaths`, `(Get-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem).LongPathsEnabled` | `true` and `1` |
| Repository | `git status --short --branch` | only `## main...origin/main` |
