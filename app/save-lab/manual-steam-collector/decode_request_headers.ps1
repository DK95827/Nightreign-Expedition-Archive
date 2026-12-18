param(
    [Parameter(Mandatory=$true)][string]$EtlPath,
    [Parameter(Mandatory=$true)][int]$ProcessId
)
$ErrorActionPreference = 'Stop'
$provider = [guid]'50B3E73C-9370-461D-BB9F-26F32D68887D'
try {
    $events = @(Get-WinEvent -Path $EtlPath -Oldest -ErrorAction Stop)
} catch {
    [Console]::Out.Write('NONE')
    exit 0
}
foreach ($e in $events) {
    if ([int]$e.Id -ne 100) { continue }
    if ([int]$e.ProcessId -ne $ProcessId) { continue }
    if ($e.ProviderId -ne $provider) { continue }
    if ($e.Properties.Count -lt 3) { continue }
    $headers = [string]$e.Properties[2].Value
    if ($headers -notmatch '(?im)^Host\s*:\s*cl-prod-app-steam\.fromsoftware-game\.net:10901\s*$') { continue }
    if ($headers -notmatch '(?im)^Cookie\s*:') { continue }
    if ($headers -notmatch '(?i)(?:Cookie\s*:\s*|;\s*)session-id=[^;]+') { continue }
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($headers))
    [Console]::Out.Write('FOUND ' + $encoded)
    exit 0
}
[Console]::Out.Write('NONE')
