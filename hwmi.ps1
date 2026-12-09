# HWMI WMI bridge - low-level Huawei/Honor EC commands
# Requires Administrator. Outputs a single JSON object to stdout.
# Usage:
#   hwmi.ps1 -Action get-thresholds
#   hwmi.ps1 -Action set-thresholds -Start 40 -End 70
#   hwmi.ps1 -Action get-mode
#   hwmi.ps1 -Action set-mode -Mode 1 -Unknown 0 -Start 40 -End 70
#   hwmi.ps1 -Action get-param
#   hwmi.ps1 -Action set-param -Value 0
#   hwmi.ps1 -Action resume-full        (0,0 -> sleep 1s -> 0,100)

param(
    [Parameter(Mandatory=$true)][string]$Action,
    [int]$Start = -1,
    [int]$End = -1,
    [int]$Mode = -1,
    [int]$Unknown = 0,
    [int]$Value = -1
)

$ErrorActionPreference = 'Stop'
function Out-Json($ok, $data, $err) {
    $obj = @{ ok = $ok; data = $data; error = $err }
    $obj | ConvertTo-Json -Compress -Depth 6
}

try {
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $admin) { Out-Json $false $null 'Administrator privileges required'; exit 0 }

    $scope = New-Object System.Management.ManagementScope('\\.\root\wmi')
    $scope.Options.EnablePrivileges = $true
    $scope.Connect()
    $query = New-Object System.Management.ObjectQuery('SELECT * FROM OemWMIMethod')
    $searcher = New-Object System.Management.ManagementObjectSearcher($scope, $query)
    $target = $null
    foreach ($i in $searcher.Get()) {
        if ([string]$i['InstanceName'] -like '*HWMI_0') { $target = $i; break }
    }
    if ($null -eq $target) { Out-Json $false $null 'OemWMIMethod HWMI_0 not found'; exit 0 }

    function Invoke-Hwmi([uint64]$command) {
        $p = $target.GetMethodParameters('OemWMIfun')
        $buf = New-Object 'System.Byte[]' 64
        $cb = [BitConverter]::GetBytes($command)
        [Array]::Copy($cb, $buf, $cb.Length)
        $p.Properties['u8Input'].Value = $buf
        $r = $target.InvokeMethod('OemWMIfun', $p, $null)
        $v = $r.Properties['u8Output'].Value
        return ,([byte[]]$v)
    }

    # Commands (from huawei-wmi.c / Honor-PC-Helper / AceDroidX):
    # 0x1103 get thresholds, 0x1003 set thresholds
    # 0x1603 get mode,       0x1503 set mode
    # 0x1303 get param,      0x1203 set param
    switch ($Action) {
        'get-thresholds' {
            $b = Invoke-Hwmi 0x1103
            Out-Json $true @{ start = [int]$b[1]; end = [int]$b[2]; raw = [BitConverter]::ToString($b[0..7]) } $null
        }
        'set-thresholds' {
            if ($Start -lt 0 -or $End -lt 0) { Out-Json $false $null '-Start and -End required'; exit 0 }
            # 0x1003 alone writes thresholds but leaves mode untouched.
            # If EC is in smart mode (4), its own 72h logic ignores our thresholds
            # and keeps charging. So force mode=1 (home) with the same thresholds.
            $cur = Invoke-Hwmi 0x1603
            if ([int]$cur[1] -ne 1) {
                $modeCmd = [uint64]0x1503 -bor ([uint64]1 -shl 16) -bor ([uint64]72 -shl 24) -bor ([uint64]$Start -shl 32) -bor ([uint64]$End -shl 40)
                $null = Invoke-Hwmi $modeCmd
                Start-Sleep -Milliseconds 300
            }
            $cmd = [uint64]0x1003 -bor ([uint64]$Start -shl 16) -bor ([uint64]$End -shl 24)
            $b = Invoke-Hwmi $cmd
            Start-Sleep -Milliseconds 300
            $r = Invoke-Hwmi 0x1103
            $m = Invoke-Hwmi 0x1603
            Out-Json $true @{ requested = "$Start/$End"; actual_start = [int]$r[1]; actual_end = [int]$r[2]; actual_mode = [int]$m[1]; raw = [BitConverter]::ToString($b[0..7]) } $null
        }
        'get-mode' {
            $b = Invoke-Hwmi 0x1603
            Out-Json $true @{ mode = [int]$b[1]; unknown = [int]$b[2]; start = [int]$b[3]; end = [int]$b[4]; raw = [BitConverter]::ToString($b[0..7]) } $null
        }
        'set-mode' {
            if ($Mode -lt 0) { Out-Json $false $null '-Mode required'; exit 0 }
            $cmd = [uint64]0x1503 -bor ([uint64]$Mode -shl 16) -bor ([uint64]$Unknown -shl 24) -bor ([uint64]$Start -shl 32) -bor ([uint64]$End -shl 40)
            $b = Invoke-Hwmi $cmd
            Start-Sleep -Milliseconds 300
            $r = Invoke-Hwmi 0x1603
            Out-Json $true @{ requested_mode = $Mode; actual_mode = [int]$r[1]; actual_start = [int]$r[3]; actual_end = [int]$r[4]; raw = [BitConverter]::ToString($b[0..7]) } $null
        }
        'get-param' {
            $b = Invoke-Hwmi 0x1303
            Out-Json $true @{ value = [int]$b[1]; raw = [BitConverter]::ToString($b[0..7]) } $null
        }
        'set-param' {
            if ($Value -lt 0) { Out-Json $false $null '-Value required (0..2)'; exit 0 }
            $cmd = [uint64]0x1203 -bor ([uint64]$Value -shl 16)
            $b = Invoke-Hwmi $cmd
            Out-Json $true @{ set = $Value; raw = [BitConverter]::ToString($b[0..7]) } $null
        }
        'resume-full' {
            # Linux driver battery_reset quirk: clear to 0/0, wait, then 0/100
            $c0 = [uint64]0x1003
            $b = Invoke-Hwmi $c0
            Start-Sleep -Milliseconds 1000
            $c100 = [uint64]0x1003 -bor ([uint64]100 -shl 24)
            $b2 = Invoke-Hwmi $c100
            Start-Sleep -Milliseconds 300
            $r = Invoke-Hwmi 0x1103
            Out-Json $true @{ action = 'resume-full (0/0 -> 0/100)'; actual_start = [int]$r[1]; actual_end = [int]$r[2] } $null
        }
        default { Out-Json $false $null "Unknown action: $Action"; exit 0 }
    }
} catch {
    Out-Json $false $null $_.Exception.Message
}
