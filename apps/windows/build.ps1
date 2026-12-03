$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
dotnet build ./CantoneseCaption.Windows.csproj -c Release
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
# Optional explicit distribution: dotnet publish ./CantoneseCaption.Windows.csproj -c Release -r win-x64 --self-contained false -o ./dist
