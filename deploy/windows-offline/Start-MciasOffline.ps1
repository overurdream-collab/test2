# Extract only independently verified owner-only media. Requires preprovisioned WSL2.
param(
    [Parameter(Mandatory=$true)] [string]$Distro,
    [Parameter(Mandatory=$true)] [string]$User,
    [Parameter(Mandatory=$true)] [ValidatePattern('^[0-9a-f]{40}$')] [string]$Commit
)
$ErrorActionPreference = 'Stop'
if ($Distro -notmatch '^[A-Za-z0-9_.-]+$' -or $Distro.StartsWith('-') -or
    $User -cnotmatch '^[a-z_][a-z0-9_-]*$' -or $User -ceq 'root') {
    throw 'Specify a dedicated installed WSL2 distro and a non-root Linux account.'
}
$launcher = Join-Path $PSScriptRoot 'run-pilot.sh'
if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) { throw 'Bundle is incomplete.' }
& wsl.exe --distribution $Distro --user $User --cd $PSScriptRoot --exec /bin/bash ./run-pilot.sh $Commit
if ($LASTEXITCODE -ne 0) { throw "Offline pilot exited with code $LASTEXITCODE." }
