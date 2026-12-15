# Install charge-limit guard scheduled tasks (run as Administrator)
# Triggers (comma-separated): logon, boot, timer, wake, ac
#   logon = user logon, boot = same as logon (see note below), timer = every 10 min
#   wake  = Kernel-Power 107 (resume from sleep/hibernate)
#   ac    = Kernel-Power 105 (power source change / plug-unplug)
param(
    [int]$Low  = 40,
    [int]$High = 70,
    [string]$Triggers = 'logon,boot,timer,wake,ac'
)
$ErrorActionPreference = 'Stop'

$TaskName = 'HuaweiChargeLimit'
$ResumeTaskName = 'HuaweiChargeLimitResume'
# Detect pythonw.exe: prefer pyw next to python, then PATH, then common user install
$Py = ''
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if ($pyCmd) {
    $pywLocal = Join-Path (Split-Path $pyCmd.Source -Parent) 'pythonw.exe'
    if (Test-Path $pywLocal) { $Py = $pywLocal }
}
if (-not $Py) {
    $found = Get-Command pythonw -ErrorAction SilentlyContinue
    if ($found) { $Py = $found.Source }
}
if (-not $Py) {
    $base = Join-Path $env:LOCALAPPDATA 'Programs\Python'
    if (Test-Path $base) {
        $cand = Get-ChildItem $base -Filter pythonw.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cand) { $Py = $cand.FullName }
    }
}
if (-not $Py) { throw "pythonw.exe not found; install Python or add it to PATH" }
$Script = Join-Path $PSScriptRoot 'charge_limit.py'
$User = "$env:USERDOMAIN\$env:USERNAME"
$enable = @($Triggers -split ',' | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ })

if (-not (Test-Path $Py)) { throw "Python not found: $Py" }
if (-not (Test-Path $Script)) { throw "Script not found: $Script" }
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw "Run PowerShell as Administrator" }

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $ResumeTaskName -Confirm:$false -ErrorAction SilentlyContinue

if ($enable.Count -eq 0) { "No triggers enabled, tasks removed"; exit 0 }

# Tasks read thresholds from charge_gui.ini at each run, so GUI changes are followed.
$argStr = '"' + $Script + '" --ensure-config'

# --- Task 1: logon / boot / timer ---
# Tasks run as SYSTEM, so BootTrigger fires at boot before any user logs on.
$trigXml = ''
if ($enable -contains 'logon') { $trigXml += "    <LogonTrigger><Enabled>true</Enabled></LogonTrigger>`n" }
if ($enable -contains 'boot')  { $trigXml += "    <BootTrigger><Enabled>true</Enabled></BootTrigger>`n" }
if ($enable -contains 'timer') {
    $trigXml += @"
    <TimeTrigger>
      <StartBoundary>$(Get-Date -Format 'yyyy-MM-ddTHH:mm:ss')</StartBoundary>
      <Enabled>true</Enabled>
      <Repetition><Interval>PT10M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
    </TimeTrigger>
"@
    $trigXml += "`n"
}
if ($trigXml -ne '') {
$xml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Charge limit guard $Low/$High - periodic</Description>
  </RegistrationInfo>
  <Triggers>
$trigXml  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <Hidden>false</Hidden>
    <ExecutionTimeLimit>PT2M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>$Py</Command>
      <Arguments>$argStr</Arguments>
    </Exec>
  </Actions>
</Task>
"@
Register-ScheduledTask -TaskName $TaskName -Xml $xml -Force | Out-Null
"Registered: $TaskName"
} else {
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
  "$TaskName : no triggers, skipped"
}

# --- Task 2: wake (107) / AC change (105) ---
$evIds = @()
if ($enable -contains 'wake') { $evIds += 107 }
if ($enable -contains 'ac')   { $evIds += 105 }
if ($evIds.Count -gt 0) {
    $or = ($evIds | ForEach-Object { "EventID=$_" }) -join ' or '
    $query = "<QueryList><Query Id='0' Path='System'><Select Path='System'>*[System[Provider[@Name='Microsoft-Windows-Kernel-Power'] and ($or)]]</Select></Query></QueryList>"
    $queryXml = [System.Security.SecurityElement]::Escape($query)
    $resumeArg = '"' + $Script + '" --ensure-config 6 3 4'
$xml2 = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Charge limit guard wake $Low/$High - 6s delay + 3 checks</Description>
  </RegistrationInfo>
  <Triggers>
    <EventTrigger>
      <Enabled>true</Enabled>
      <Subscription>$queryXml</Subscription>
      <Delay>PT6S</Delay>
    </EventTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <Hidden>false</Hidden>
    <ExecutionTimeLimit>PT2M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>$Py</Command>
      <Arguments>$resumeArg</Arguments>
    </Exec>
  </Actions>
</Task>
"@
Register-ScheduledTask -TaskName $ResumeTaskName -Xml $xml2 -Force | Out-Null
"Registered: $ResumeTaskName (events: $or)"
} else {
  Unregister-ScheduledTask -TaskName $ResumeTaskName -Confirm:$false -ErrorAction SilentlyContinue
  "$ResumeTaskName : no triggers, skipped"
}

"Done. Triggers: $($enable -join ',')"
