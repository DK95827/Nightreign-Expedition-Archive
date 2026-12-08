param(
    [Parameter(Mandatory=$true)][string]$TracePath,
    [Parameter(Mandatory=$true)][string]$OutputPath,
    [Parameter(Mandatory=$true)][int]$GameProcessId
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$utf8Encoding=New-Object System.Text.UTF8Encoding($false)
$writer=New-Object System.IO.StreamWriter($OutputPath,$false,$utf8Encoding)
$diagnostic=@{requestedProcessId=$GameProcessId;totalEvents=0;responseEvents=0;eventCounts=@{}}
try {
    try { Get-WinEvent -Path $TracePath -Oldest -ErrorAction Stop | ForEach-Object {
        $record=$_
        $diagnostic.totalEvents++
        $eventKey=([string]$record.ProviderId)+':'+$record.Id+':'+$record.ProcessId
        if(-not $diagnostic.eventCounts.ContainsKey($eventKey)){$diagnostic.eventCounts[$eventKey]=0}
        $diagnostic.eventCounts[$eventKey]++
        if($record.ProviderId -eq [guid]'50B3E73C-9370-461D-BB9F-26F32D68887D' -and
           $record.Id -eq 129 -and $record.ProcessId -eq $GameProcessId) {
            $diagnostic.responseEvents++
            if($record.Properties.Count -ne 5) { throw 'Unexpected WebIO response schema' }
            $bytes=[byte[]]$record.Properties[4].Value
            $row=[ordered]@{
                requestId=[string]$record.Properties[0].Value
                dataChunks=[string]$record.Properties[1].Value
                index=[int]$record.Properties[2].Value
                length=[int]$record.Properties[3].Value
                dataBase64=[Convert]::ToBase64String($bytes)
                time=$record.TimeCreated.ToString('o')
            }
            $writer.WriteLine(($row | ConvertTo-Json -Compress))
        }
    } } catch {
        if($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') { throw }
    }
} finally {
    $writer.Dispose()
    if($diagnostic.responseEvents -eq 0){
        try {
            $sessionsPath=Join-Path (Split-Path $OutputPath -Parent) 'sessions.json'
            if(Test-Path -LiteralPath $sessionsPath){
                $names=Get-Content -LiteralPath $sessionsPath -Raw | ConvertFrom-Json
                $name=if($names -is [string]){$names}else{$names[0]}
                if($name -match '^NRSteamResult-[0-9a-f]{32}$'){
                    $details=& "$env:WINDIR\System32\logman.exe" query -n ([string]$name) -ets 2>&1
                    $diagnostic.activeSession=($details -join "`n")
                }
            }
        } catch { $diagnostic.sessionQueryError=$_.Exception.Message }
    }
    [System.IO.File]::WriteAllText($OutputPath+'.diagnostic.json',($diagnostic | ConvertTo-Json -Depth 5 -Compress),$utf8Encoding)
}
