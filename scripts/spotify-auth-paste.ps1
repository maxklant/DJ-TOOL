# Reads the Spotify auth code from your clipboard and runs the exchange.
# Usage:
#   1. Copy the `code=...` value from the browser's redirected URL.
#   2. Run .\scripts\spotify-auth-paste.ps1
# No code argument needed — the script pulls from Get-Clipboard so terminal
# paste-line-wrap issues are bypassed entirely.

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$raw = (Get-Clipboard -Raw)

if ([string]::IsNullOrWhiteSpace($raw)) {
    Write-Error "Clipboard is empty. Copy the Spotify auth code first, then re-run."
    exit 1
}

# Strip ALL whitespace (newlines, tabs, spaces) — terminal/browser wrapping
# sometimes inserts these into the clipboard contents.
$code = $raw -replace '\s', ''

# If the user copied the whole redirect URL, extract the code.
if ($code -match 'code=([^&]+)') {
    $code = $matches[1]
    Write-Host "Detected URL on clipboard; extracted code." -ForegroundColor Yellow
}

if ($code.Length -lt 50) {
    Write-Error "Clipboard content is too short to be a Spotify auth code (got $($code.Length) chars). Re-copy the code and try again."
    exit 1
}

Write-Host ("Exchanging code ({0} chars)..." -f $code.Length) -ForegroundColor Cyan
docker compose run --rm spotify-worker python -m app.cli auth-exchange --code $code
