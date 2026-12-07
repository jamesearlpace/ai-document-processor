import json
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize('scenario,attempts,sleeps,error', [
    ('recover', 2, 1, None),
    ('zero-exit-503', 2, 1, None),
    ('unavailable', 3, 2, 'three attempts'),
    ('other-error', 1, 0, 'exit 1'),
    ('timeout', 1, 0, 'timed out'),
    ('deadline', 0, 0, 'deadline elapsed'),
])
def test_bootstrap_retries_only_bounded_feed_failures(tmp_path, scenario, attempts, sleeps, error):
    powershell = shutil.which('pwsh')
    if not powershell:
        pytest.skip('PowerShell is required to execute the installer helper')
    # Load only the function AST, never the VM-only installer body. All process,
    # log and sleep operations are replaced; no packages or network are touched.
    probe = tmp_path / 'probe.ps1'
    probe.write_text(r'''
$ErrorActionPreference = 'Stop'
$source = [IO.File]::ReadAllText($args[0])
$scenario = $args[1]
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseInput($source, [ref]$tokens, [ref]$errors)
if ($errors) { throw 'Installer syntax error' }
$definition = $ast.Find({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Invoke-BoundedNative' }, $true)
Invoke-Expression $definition.Extent.Text
$installDeadline = [DateTime]::UtcNow.AddMinutes(2)
if ($scenario -eq 'deadline') { $installDeadline = [DateTime]::UtcNow.AddSeconds(-1) }
$script:attempts = 0; $script:sleeps = 0
function Get-Command { [pscustomobject]@{ Source = 'synthetic' } }
function Start-Sleep { param($Seconds) $script:sleeps++; if ($Seconds -ne 10) { throw 'Unexpected delay' } }
function taskkill.exe { }
function Start-Process {
  $script:attempts++
  $exitCode = if ($scenario -eq 'other-error' -or ($scenario -eq 'recover' -and $script:attempts -eq 1)) { 1 } else { 0 }
  $process = [pscustomobject]@{ Handle = 1; Id = 1; ExitCode = $exitCode }
  $process | Add-Member ScriptMethod WaitForExit { if ($args.Count) { return $scenario -ne 'timeout' } }
  $process | Add-Member ScriptMethod Refresh { }
  return $process
}
function Get-Content {
  param($LiteralPath, [switch]$Raw)
  if ($LiteralPath.EndsWith('.err')) { return '' }
  if ($scenario -eq 'unavailable' -or ($scenario -in @('recover', 'zero-exit-503') -and $script:attempts -eq 1)) {
    return 'Response status code does not indicate success: 503 (Service Unavailable).'
  }
  return 'ready'
}
$failure = $null; $result = $null
try { $result = Invoke-BoundedNative choco @('install', 'synthetic', '-y') }
catch { $failure = $_.Exception.Message }
@{ attempts = $script:attempts; sleeps = $script:sleeps; error = $failure; result = $result } | ConvertTo-Json -Compress
''')
    installer = Path(__file__).resolve().parents[2] / 'infra/install.ps1'
    completed = subprocess.run([powershell, '-NoProfile', '-NonInteractive', '-File', str(probe), str(installer), scenario],
                               check=True, capture_output=True, text=True, timeout=30)
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result['attempts'] == attempts
    assert result['sleeps'] == sleeps
    if error:
        assert error in result['error']
    else:
        assert result['error'] is None
        assert result['result'] == 'ready'


@pytest.mark.parametrize('resume', [False, True])
def test_scoped_package_resume_skips_present_and_optional_tools(tmp_path, resume):
    powershell = shutil.which('pwsh')
    if not powershell:
        pytest.skip('PowerShell is required to execute installer conditions')
    probe = tmp_path / 'resume.ps1'
    probe.write_text(r'''
$ErrorActionPreference = 'Stop'
$source = [IO.File]::ReadAllText($args[0])
$ResumeAfterPackageFailure = $args[1] -eq 'true'
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseInput($source, [ref]$tokens, [ref]$errors)
if ($errors) { throw 'Installer syntax error' }
$script:commands = @()
function Get-Command { param($Name) if ($Name -in @('az', 'node')) { return 'present' } }
function Invoke-BoundedNative { param($Executable, $Arguments) $script:commands += ($Executable + ' ' + ($Arguments -join ' ')) }
foreach ($statement in $ast.EndBlock.Statements) {
  if ($statement -is [System.Management.Automation.Language.IfStatementAst] -and $statement.Extent.Text.Contains('$ResumeAfterPackageFailure')) {
    Invoke-Expression $statement.Extent.Text
  }
}
ConvertTo-Json -InputObject $script:commands -Compress
''')
    installer = Path(__file__).resolve().parents[2] / 'infra/install.ps1'
    completed = subprocess.run([powershell, '-NoProfile', '-NonInteractive', '-File', str(probe), str(installer), str(resume).lower()],
                               check=True, capture_output=True, text=True, timeout=30)
    commands = json.loads(completed.stdout.strip().splitlines()[-1])
    packages = [command.split()[2] for command in commands]
    if resume:
        assert packages == ['git', 'python311', 'azd', 'powershell-core']
    else:
        assert packages == ['vscode', 'azure-cli', 'git', 'nodejs', 'python311', 'azd', 'powershell-core', 'notepadplusplus', '-g', '-g']
    assert 'choco install azd -y --ignoredetectedreboot --version 1.14.100' in commands
