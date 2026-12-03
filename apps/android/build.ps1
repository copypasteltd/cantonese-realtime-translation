$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Get-Command gradle -ErrorAction SilentlyContinue)) { Write-Error 'Gradle 8.11.1 and Android SDK 35 required. Nothing is installed automatically.'; exit 2 }
gradle --no-daemon :app:assembleDebug
exit $LASTEXITCODE
