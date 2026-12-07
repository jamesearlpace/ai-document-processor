Param (
  [Parameter(Mandatory = $true)]
  [string]
  $azureTenantID,

  [string]
  $azureSubscriptionID,

  [string]
  $AzureResourceGroupName,

  [string]
  $AzdEnvName,

  [Parameter(Mandatory = $true)]
  [ValidatePattern('^[0-9a-fA-F-]{36}$')]
  [string] $ManagedIdentityClientId,

  [Parameter(Mandatory = $true)]
  [ValidatePattern('^[0-9a-fA-F-]{36}$')]
  [string] $ManagedIdentityPrincipalId,

  [Parameter(Mandatory = $true)]
  [ValidatePattern('^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')]
  [string] $SourceRepository,

  [Parameter(Mandatory = $true)]
  [ValidatePattern('^[0-9a-f]{40}$')]
  [string] $SourceCommit
)

$ErrorActionPreference = 'Stop'
# This installer belongs only on its intended Azure VM, never a developer laptop.
$compute = Invoke-RestMethod -Uri 'http://169.254.169.254/metadata/instance/compute?api-version=2021-02-01' -Headers @{ Metadata = 'true' } -TimeoutSec 10
if ($compute.subscriptionId -ne $azureSubscriptionID -or $compute.resourceGroupName -ne $AzureResourceGroupName) {
  throw 'VM metadata differs from the intended subscription/resource group'
}
$installDeadline = [DateTime]::UtcNow.AddMinutes(55)

function Invoke-BoundedNative {
  param([string]$Executable, [string[]]$Arguments)
  $remaining = [int]($installDeadline - [DateTime]::UtcNow).TotalSeconds
  if ($remaining -le 0) { throw 'VM bootstrap deadline elapsed' }
  $commandPath = (Get-Command $Executable -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
  $quoted = foreach ($argument in $Arguments) {
    if ($argument -match '["\r\n]' -or $argument.EndsWith('\')) { throw 'Unsupported native argument quoting' }
    '"' + $argument + '"'
  }
  $logPrefix = 'C:\WindowsAzure\Logs\adp-bootstrap-' + [Guid]::NewGuid().ToString('N')
  $process = Start-Process -FilePath $commandPath -ArgumentList ($quoted -join ' ') -PassThru -WindowStyle Hidden -RedirectStandardOutput "$logPrefix.out" -RedirectStandardError "$logPrefix.err"
  $null = $process.Handle
  if (-not $process.WaitForExit([Math]::Min($remaining, 900) * 1000)) {
    & taskkill.exe /PID $process.Id /T /F
    throw "VM bootstrap command timed out: $Executable"
  }
  $process.WaitForExit()
  $process.Refresh()
  $stdout = Get-Content -Raw -LiteralPath "$logPrefix.out" -ErrorAction SilentlyContinue
  $stderr = Get-Content -Raw -LiteralPath "$logPrefix.err" -ErrorAction SilentlyContinue
  if ($stderr) { Write-Host $stderr }
  if ($process.ExitCode -ne 0) {
    if ($stdout) { Write-Host $stdout }
    throw "VM bootstrap command failed: $Executable, exit $($process.ExitCode)"
  }
  return $stdout
}

Start-Transcript -Path C:\WindowsAzure\Logs\CMFAI_CustomScriptExtension.txt -Append

[Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12

if (-not (Get-Command choco -ErrorAction SilentlyContinue)) {
  $chocolateyInstaller = 'C:\WindowsAzure\Logs\install-chocolatey.ps1'
  Invoke-WebRequest -UseBasicParsing -Uri 'https://community.chocolatey.org/install.ps1' -OutFile $chocolateyInstaller -TimeoutSec 60
  Invoke-BoundedNative powershell.exe @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', $chocolateyInstaller)
}
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')

write-host "Installing Visual Studio Code";
Invoke-BoundedNative choco @('upgrade', 'vscode', '-y', '--ignoredetectedreboot')

write-host "Installing Azure CLI";
Invoke-BoundedNative choco @('upgrade', 'azure-cli', '-y', '--ignoredetectedreboot')

write-host "Installing GIT";
Invoke-BoundedNative choco @('upgrade', 'git', '-y', '--ignoredetectedreboot')

write-host "Installing NODEJS";
Invoke-BoundedNative choco @('upgrade', 'nodejs', '-y', '--ignoredetectedreboot')

write-host "Installing Python311";
Invoke-BoundedNative choco @('install', 'python311', '-y', '--ignoredetectedreboot')
#choco install visualstudio2022enterprise -y --ignoredetectedreboot --force
write-host "Installing AZD";
Invoke-BoundedNative choco @('install', 'azd', '-y', '--ignoredetectedreboot', '--version', '1.14.100')

write-host "Installing Powershell Core";
Invoke-BoundedNative choco @('install', 'powershell-core', '-y', '--ignoredetectedreboot')

write-host "Installing Chrome";
#choco install googlechrome -y --ignoredetectedreboot --force

write-host "Installing Notepad++";
Invoke-BoundedNative choco @('install', 'notepadplusplus', '-y', '--ignoredetectedreboot')

write-host "Installing Github Desktop";
Invoke-BoundedNative choco @('install', 'github-desktop', '-y', '--ignoredetectedreboot')

$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')

#install extenstions
Invoke-BoundedNative 'C:\Program Files\Microsoft VS Code\bin\code.cmd' @('--install-extension', 'ms-azuretools.vscode-bicep', '--force')
Invoke-BoundedNative 'C:\Program Files\Microsoft VS Code\bin\code.cmd' @('--install-extension', 'ms-azuretools.vscode-azurefunctions', '--force')
Invoke-BoundedNative 'C:\Program Files\Microsoft VS Code\bin\code.cmd' @('--install-extension', 'ms-python.python', '--force')

write-host "Updating WSL";
Invoke-BoundedNative wsl.exe @('--update')

write-host "Downloading repository";
mkdir C:\github -ea SilentlyContinue
cd C:\github
$newCheckout = -not (Test-Path -LiteralPath 'ai-document-processor')
if ($newCheckout) {
  Invoke-BoundedNative git @('clone', '--no-checkout', "https://github.com/$SourceRepository.git", 'ai-document-processor')
}
#git checkout cjg-zta
cd ai-document-processor

Invoke-BoundedNative git @('config', '--global', '--add', 'safe.directory', 'C:/github/ai-document-processor')
$repository = (Invoke-BoundedNative git @('remote', 'get-url', 'origin')).Trim()
if ($repository -ne "https://github.com/$SourceRepository.git") { throw 'Existing checkout has another origin' }
if (-not $newCheckout -and (Invoke-BoundedNative git @('status', '--porcelain', '--untracked-files=no'))) { throw 'Existing checkout has source changes' }
Invoke-BoundedNative git @('fetch', 'origin', $SourceCommit)
Invoke-BoundedNative git @('checkout', '--detach', $SourceCommit)
if ((Invoke-BoundedNative git @('rev-parse', 'HEAD')).Trim() -ne $SourceCommit) { throw 'Checkout commit differs' }

#add azd to path
$env:Path += ";C:\Program Files\Azure Dev CLI"

write-host "Logging into Azure CLI and AZD";
$identityToken = Invoke-RestMethod -Uri "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2019-08-01&resource=https%3A%2F%2Fmanagement.azure.com%2F&client_id=$ManagedIdentityClientId" -Headers @{ Metadata = 'true' } -TimeoutSec 30
$claimBytes = $identityToken.access_token.Split('.')[1].Replace('-', '+').Replace('_', '/')
$claimBytes += '=' * ((4 - $claimBytes.Length % 4) % 4)
$claims = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($claimBytes)) | ConvertFrom-Json
if ($claims.tid -ne $azureTenantID -or $claims.appid -ne $ManagedIdentityClientId -or $claims.oid -ne $ManagedIdentityPrincipalId) { throw 'VM managed identity differs from the pinned tenant/client/principal' }
$identityToken = $null
Invoke-BoundedNative az @('login', '--identity', '--client-id', $ManagedIdentityClientId, '--output', 'none')
Invoke-BoundedNative az @('account', 'set', '--subscription', $azureSubscriptionID)
$account = Invoke-BoundedNative az @('account', 'show', '--query', '{tenant:tenantId,id:id}', '--output', 'json') | ConvertFrom-Json
if ($account.tenant -ne $azureTenantID -or $account.id -ne $azureSubscriptionID) { throw 'VM CLI identity scope differs' }
Invoke-BoundedNative azd @('auth', 'login', '--managed-identity', '--client-id', $ManagedIdentityClientId, '--tenant-id', $azureTenantID, '--no-prompt')

write-host "Installing NPM packages";
Invoke-BoundedNative npm @('install', '-g', '@azure/static-web-apps-cli')
Invoke-BoundedNative npm @('install', '-g', 'typescript')

write-host "Initializing AZD";
Invoke-BoundedNative azd @('init', '-e', $AzdEnvName, '--no-prompt')

write-host "Installing the pinned deployment tools";
Invoke-BoundedNative python @('-m', 'venv', '.venv')
Invoke-BoundedNative '.\.venv\Scripts\python.exe' @('-m', 'pip', 'install', '-r', 'pipeline/requirements-dev.txt')
write-host "Seeding private App Configuration from the deployed template";
Invoke-BoundedNative '.\.venv\Scripts\python.exe' @('scripts/seedAppConfig.py', '--tenant', $azureTenantID, '--subscription', $azureSubscriptionID, '--resource-group', $AzureResourceGroupName, '--timeout-seconds', '600')

write-host "Bootstrap finished; any required VM restart is a separate operator action.";

Stop-Transcript
