param(
    [Parameter(Mandatory = $true)]
    [string] $SshHost,

    [Parameter(Mandatory = $true)]
    [string] $LinuxRepo,

    [Parameter(Mandatory = $true)]
    [string] $LinuxPlan,

    [string] $Config = "factory.yaml"
)

$ErrorActionPreference = "Stop"

# OpenSSH resolves $SshHost through ~/.ssh/config. The plan and config already
# exist on Linux; this script stores neither passwords nor private-key paths.
& aicf remote $SshHost --repo $LinuxRepo flow `
    --plan $LinuxPlan --config $Config

if ($LASTEXITCODE -ne 0) {
    throw "Remote AI Code Factory flow failed with exit code $LASTEXITCODE"
}
