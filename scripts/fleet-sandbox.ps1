<#
.SYNOPSIS
Run a fleet agent in the Docker sandbox from PowerShell.

.DESCRIPTION
Thin wrapper around fleet_sandbox.py so Windows and Linux share one tested
implementation (scoped secrets via --env-file, no network unless allowlisted,
per-agent workspace, read paths confined to PAIOS_ROOT).

.EXAMPLE
.\fleet-sandbox.ps1 -AgentName coach -Prompt "python run.py" -DryRun
#>
param(
    [Parameter(Mandatory = $true)][string]$AgentName,
    [Parameter(Mandatory = $true)][string]$Prompt,
    [string]$ConfigPath,
    [string]$WorkspaceRoot,
    [switch]$DryRun
)

$script = Join-Path $PSScriptRoot "fleet_sandbox.py"
$argsList = @($script, "--agent", $AgentName, "--prompt", $Prompt)
if ($ConfigPath)    { $argsList += @("--config", $ConfigPath) }
if ($WorkspaceRoot) { $argsList += @("--workspace", $WorkspaceRoot) }
if ($DryRun)        { $argsList += "--dry-run" }

& python @argsList
exit $LASTEXITCODE
