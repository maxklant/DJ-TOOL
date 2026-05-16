# One-shot helper: exchange a Spotify OAuth `code` for tokens.
# Usage:  .\scripts\spotify-auth-exchange.ps1 <code-from-redirect-url>
#
# Writes data/spotify_tokens.json (shared with the api container via volume).

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Code
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
docker compose run --rm spotify-worker python -m app.cli auth-exchange --code $Code
