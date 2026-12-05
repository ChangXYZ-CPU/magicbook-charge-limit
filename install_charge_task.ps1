# 以管理员身份运行本脚本，安装「充电上限守护」计划任务
# 触发：登录 / 开机 / 从睡眠唤醒(Kernel-Power 107) / 每30分钟兜底
# 以最高权限运行，无需管家前台
param(
    [int]$Low  = 40,
    [int]$High = 70
)
$ErrorActionPreference = 'Stop'

$TaskName = 'HuaweiChargeLimit'
$Py = 'D:\Program\Python\Python314\python.exe'
$Script = 'D:\Program\PC\charge_limit.py'
$User = "$env:USERDOMAIN\$env:USERNAME"

if (-not (Test-Path $Py)) { throw "找不到 Python: $Py" }
if (-not (Test-Path $Script)) { throw "找不到脚本: $Script" }
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw "请以管理员身份运行 PowerShell 后再执行本脚本" }

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue

$argStr = '\"' + $Script + '\" ' + $Low + ' ' + $High
$query = "<QueryList><Query Id='0' Path='System'><Select Path='System'>[System[Provider[@Name='Microsoft-Windows-Kernel-Power'] and EventID=107]]</Select></Query></QueryList>"
$xml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>华为笔记本充电上限守护 $Low/$High - 唤醒后及每30分钟重下EC阈值</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled></LogonTrigger>
    <BootTrigger><Enabled>true</Enabled></BootTrigger>
    <EventTrigger>
      <Enabled>true</Enabled>
      <Subscription>$query</Subscription>
    </EventTrigger>
    <TimeTrigger>
      <StartBoundary>$(Get-Date -Format 'yyyy-MM-ddTHH:mm:ss')</StartBoundary>
      <Enabled>true</Enabled>
      <Repetition><Interval>PT30M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>$User</UserId>
      <LogonType>InteractiveToken</LogonType>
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

Write-Host "已安装: $TaskName  (上限 $High% / 恢复 $Low%)"
Get-ScheduledTask -TaskName $TaskName | Select-Object TaskName,State
Get-ScheduledTaskInfo -TaskName $TaskName | Select-Object LastRunTime,NextRunTime
