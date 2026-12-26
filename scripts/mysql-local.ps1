<#
.SYNOPSIS
Manage the local Order Quality Lab MySQL 8 instance under %LOCALAPPDATA%\orderlab-mysql.
.EXAMPLE
.\scripts\mysql-local.ps1 status
.\scripts\mysql-local.ps1 start
.\scripts\mysql-local.ps1 stop
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("start", "stop", "status")]
    [string]$Action
)

$ErrorActionPreference = "Stop"
$BaseDir = Join-Path $env:LOCALAPPDATA "orderlab-mysql"
$Mysqld = Join-Path $BaseDir "server\bin\mysqld.exe"
$MysqlAdmin = Join-Path $BaseDir "server\bin\mysqladmin.exe"
$IniFile = Join-Path $BaseDir "my.ini"

function Get-OrderLabMySqlProcess {
    Get-Process -Name "mysqld" -ErrorAction SilentlyContinue | Where-Object {
        $_.Path -eq $Mysqld
    }
}

switch ($Action) {
    "status" {
        $proc = Get-OrderLabMySqlProcess
        $listening = $false
        try {
            $client = [System.Net.Sockets.TcpClient]::new()
            $task = $client.ConnectAsync("127.0.0.1", 3306)
            $listening = $task.Wait(1000) -and $client.Connected
            $client.Close()
        } catch {
            $listening = $false
        }
        [pscustomobject]@{
            base_dir = $BaseDir
            installed = (Test-Path $Mysqld)
            running = [bool]$proc
            pid = if ($proc) { $proc.Id } else { $null }
            listening_127_0_0_1_3306 = $listening
        } | Format-List
    }
    "start" {
        if (!(Test-Path $Mysqld) -or !(Test-Path $IniFile)) {
            throw "Local MySQL 8 not found at $BaseDir"
        }
        if (Get-OrderLabMySqlProcess) {
            Write-Host "MySQL is already running."
            exit 0
        }
        $proc = Start-Process -FilePath $Mysqld -ArgumentList "--defaults-file=$IniFile" -WindowStyle Hidden -PassThru
        for ($i = 0; $i -lt 30; $i++) {
            try {
                $client = [System.Net.Sockets.TcpClient]::new()
                $task = $client.ConnectAsync("127.0.0.1", 3306)
                if ($task.Wait(500) -and $client.Connected) {
                    $client.Close()
                    Write-Host "MySQL started (PID $($proc.Id)) on 127.0.0.1:3306."
                    exit 0
                }
                $client.Close()
            } catch {}
            Start-Sleep -Milliseconds 300
        }
        throw "MySQL did not start listening on 127.0.0.1:3306 in time."
    }
    "stop" {
        $proc = Get-OrderLabMySqlProcess
        if (!$proc) {
            Write-Host "MySQL is not running."
            exit 0
        }
        if (Test-Path $MysqlAdmin) {
            try {
                & $MysqlAdmin -h 127.0.0.1 -P 3306 -u root "-pOrderLab-Root-2027!" shutdown 2>$null
            } catch {}
        }
        Start-Sleep -Seconds 1
        $proc = Get-OrderLabMySqlProcess
        if ($proc) {
            Stop-Process -Id $proc.Id -Force
        }
        Write-Host "MySQL stopped."
    }
}
