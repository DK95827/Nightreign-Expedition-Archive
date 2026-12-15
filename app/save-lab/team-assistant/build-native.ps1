$ErrorActionPreference = 'Stop'

# Uses the bundled, separately licensed dependencies; no original P2P installation.

$binaryRoot = Join-Path $PSScriptRoot 'bin'

$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'

$wpfRoot = Join-Path (Split-Path $compiler -Parent) 'WPF'

if (-not (Test-Path -LiteralPath $compiler)) { throw 'Windows .NET Framework compiler not found' }

& $compiler /nologo /codepage:65001 /target:exe /platform:x64 "/out:$binaryRoot\PeerBridge-overlay-r5.exe" "/reference:$binaryRoot\Steamworks.NET.dll" "/reference:$binaryRoot\Microsoft.Diagnostics.Tracing.TraceEvent.dll" /reference:System.Web.Extensions.dll (Join-Path $PSScriptRoot 'PeerBridge.cs') (Join-Path $PSScriptRoot 'ETWPingMonitor.cs')

if ($LASTEXITCODE -ne 0) { throw 'PeerBridge compilation failed' }

& $compiler /nologo /codepage:65001 /target:exe /platform:x64 "/out:$binaryRoot\OverlayHost-columns-r6.exe" /reference:System.Web.Extensions.dll /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /reference:System.Xaml.dll "/reference:$wpfRoot\PresentationFramework.dll" "/reference:$wpfRoot\PresentationCore.dll" "/reference:$wpfRoot\WindowsBase.dll" (Join-Path $PSScriptRoot 'OverlayHost.cs') (Join-Path $PSScriptRoot 'P2POverlayTextBlock.cs')

if ($LASTEXITCODE -ne 0) { throw 'Overlay compilation failed' }

& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 "/win32icon:$PSScriptRoot\assets\app-icon.ico" "/out:$binaryRoot\黑夜君临出击档案-游戏连接.exe" /reference:System.Windows.Forms.dll /reference:System.Web.Extensions.dll (Join-Path $PSScriptRoot 'GameConnector.cs')

if ($LASTEXITCODE -ne 0) { throw 'GameConnector compilation failed' }

& $compiler /nologo /codepage:65001 /target:exe /platform:x64 "/out:$binaryRoot\ResultResponseReader.exe" "/reference:$binaryRoot\Microsoft.Diagnostics.Tracing.TraceEvent.dll" /reference:System.Web.Extensions.dll (Join-Path $PSScriptRoot 'ResultResponseReader.cs')

if ($LASTEXITCODE -ne 0) { throw 'ResultResponseReader compilation failed' }

Write-Host 'Native components compiled. Rebuild program-manifest.json before distributing.'


& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 "/win32icon:$PSScriptRoot\assets\app-icon.ico" "/out:$binaryRoot\ArchiveHost.exe" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/reference:$binaryRoot\Microsoft.Web.WebView2.Core.dll" "/reference:$binaryRoot\Microsoft.Web.WebView2.WinForms.dll" (Join-Path $PSScriptRoot 'ArchiveHost.cs')
if ($LASTEXITCODE -ne 0) { throw 'Archive host compilation failed' }
