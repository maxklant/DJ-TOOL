# One-shot helper: print the Spotify OAuth authorize URL.
# Usage:  .\scripts\spotify-auth-url.ps1
#
# Open the printed URL in a browser, authorize, then copy the `code=...`
# value from the redirected URL and pass it to .\scripts\spotify-auth-exchange.ps1

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
docker compose run --rm spotify-worker python -m app.cli auth-url
