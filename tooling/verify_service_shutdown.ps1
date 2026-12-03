# Read-only process/listener inventory. Never stops or starts a content service.
$ErrorActionPreference = 'Stop'
$project = (Split-Path -Parent $PSScriptRoot).ToLowerInvariant()
$projectParent = (Split-Path -Parent $project).ToLowerInvariant()
$ports = @(18780,18830,18831,18832,18833,18834,18930,18931,18932)
$coverage = [ordered]@{ processes=$false; tcp_listeners=$false; memory=$false }
$issues = @()
$related = @()
$listeners = @()
try {
  $all = @(Get-CimInstance -ClassName Win32_Process)
  $coverage.processes = $true
  foreach ($p in $all) {
    $name = ([string]$p.Name).ToLowerInvariant()
    $cmd = ([string]$p.CommandLine).ToLowerInvariant()
    $projectCommand = $cmd.Contains($projectParent)
    $runtimeName = @('python.exe','pythonw.exe','node.exe','powershell.exe','pwsh.exe') -contains $name
    $modelOrTunnel = @('llama-server.exe','cloudflared.exe') -contains $name
    $serviceCommand = $cmd.Contains('services.api') -or $cmd.Contains('inference_worker') -or $cmd.Contains('run_local.py') -or $cmd.Contains('cloudflare_public_proxy')
    if ($modelOrTunnel -or ($runtimeName -and ($projectCommand -or $serviceCommand))) {
      $isCheck = $cmd.Contains('verify_service_shutdown.')
      $related += [ordered]@{pid=$p.ProcessId;ppid=$p.ParentProcessId;name=$p.Name;project_command=$projectCommand;is_this_check=$isCheck;service_candidate=($modelOrTunnel -or $serviceCommand);rss_mb=[math]::Round(([double]$p.WorkingSetSize / 1MB),1)}
    }
  }
} catch { $issues += 'process_inventory_unavailable' }
try {
  $tcp = @(Get-NetTCPConnection -State Listen)
  $coverage.tcp_listeners = $true
  foreach ($c in $tcp) {
    if ($ports -contains [int]$c.LocalPort) { $listeners += [ordered]@{address=$c.LocalAddress;port=$c.LocalPort;pid=$c.OwningProcess} }
  }
} catch { $issues += 'tcp_inventory_unavailable' }
$availableMemory = $null
try {
  $os = Get-CimInstance -ClassName Win32_OperatingSystem
  $availableMemory = [math]::Round(([double]$os.FreePhysicalMemory * 1KB / 1GB),2)
  $coverage.memory = $true
} catch { $issues += 'memory_inventory_unavailable' }
$blocking = @($related | Where-Object { $_.service_candidate -and -not $_.is_this_check })
[ordered]@{checked_at=(Get-Date).ToUniversalTime().ToString('o');mode='read_only';coverage=$coverage;related_processes=$related;tracked_listeners=$listeners;service_candidates=$blocking;available_memory_gib=$availableMemory;issues=$issues;scope='project paths, named model/tunnel candidates and tracked subtitle ports only; unrelated applications are untouched'} | ConvertTo-Json -Depth 6
