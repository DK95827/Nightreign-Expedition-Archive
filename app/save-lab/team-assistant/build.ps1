$ErrorActionPreference = 'Stop'

$targetRoot = $PSScriptRoot

$bindingRoot = Join-Path (Split-Path $targetRoot -Parent) 'p2p-player-library/SteamP2PInfo/steamworks_bin'

$binaryRoot = Join-Path $targetRoot 'bin'

New-Item -ItemType Directory -Path $binaryRoot -Force | Out-Null

Copy-Item -LiteralPath (Join-Path $bindingRoot 'Steamworks.NET.dll') -Destination $binaryRoot

Copy-Item -LiteralPath (Join-Path $bindingRoot 'steam_api64.dll') -Destination $binaryRoot

$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'

$traceRoot = Join-Path (Split-Path $targetRoot -Parent) 'p2p-player-library/.tools/nuget/microsoft.diagnostics.tracing.traceevent/2.0.76'

Get-ChildItem -LiteralPath (Join-Path $traceRoot 'lib/net45') -Filter '*.dll' | ForEach-Object {Copy-Item -LiteralPath $_.FullName -Destination $binaryRoot}

Copy-Item -LiteralPath (Join-Path $traceRoot 'build/native/amd64/KernelTraceControl.dll') -Destination $binaryRoot

& $compiler /nologo /target:exe /platform:x64 "/out:$binaryRoot\PeerBridge-overlay-r4.exe" "/reference:$bindingRoot\Steamworks.NET.dll" "/reference:$binaryRoot\Microsoft.Diagnostics.Tracing.TraceEvent.dll" /reference:System.Web.Extensions.dll (Join-Path $targetRoot 'PeerBridge.cs') (Join-Path $targetRoot 'ETWPingMonitor.cs')

if ($LASTEXITCODE -ne 0) { throw 'PeerBridge compilation failed' }

& (Join-Path $binaryRoot 'PeerBridge-overlay-r4.exe') --self-test

if ($LASTEXITCODE -ne 0) { throw 'PeerBridge self-test failed' }



$unsafe = Join-Path (Split-Path $targetRoot -Parent) 'p2p-player-library/.tools/nuget/system.runtime.compilerservices.unsafe/4.5.2/lib/netstandard2.0/System.Runtime.CompilerServices.Unsafe.dll'

Copy-Item -LiteralPath $unsafe -Destination $binaryRoot

& (Join-Path $binaryRoot 'PeerBridge-overlay-r4.exe') --trace-self-test

if ($LASTEXITCODE -ne 0) {throw 'TraceEvent packet-reader dependency self-test failed'}



$wpfRoot = Join-Path (Split-Path $compiler -Parent) 'WPF'

& $compiler /nologo /target:exe /platform:x64 "/out:$binaryRoot\OverlayHost-columns-r4.exe" /reference:System.Web.Extensions.dll /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /reference:System.Xaml.dll "/reference:$wpfRoot\PresentationFramework.dll" "/reference:$wpfRoot\PresentationCore.dll" "/reference:$wpfRoot\WindowsBase.dll" (Join-Path $targetRoot 'OverlayHost.cs') (Join-Path $targetRoot 'P2POverlayTextBlock.cs')

if ($LASTEXITCODE -ne 0) { throw 'WPF overlay compilation failed' }

& (Join-Path $binaryRoot 'OverlayHost-columns-r4.exe') --self-test

if ($LASTEXITCODE -ne 0) { throw 'WPF overlay self-test failed' }



& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 "/win32icon:$targetRoot\assets\app-icon.ico" "/out:$binaryRoot\黑夜君临出击档案-游戏连接.exe" /reference:System.Windows.Forms.dll /reference:System.Web.Extensions.dll (Join-Path $targetRoot 'GameConnector.cs')

if ($LASTEXITCODE -ne 0) { throw 'Game connector compilation failed' }

& (Join-Path $binaryRoot '黑夜君临出击档案-游戏连接.exe') --self-test

if ($LASTEXITCODE -ne 0) { throw 'Game connector self-test failed' }



& $compiler /nologo /codepage:65001 /target:exe /platform:x64 "/out:$binaryRoot\ResultResponseReader.exe" "/reference:$binaryRoot\Microsoft.Diagnostics.Tracing.TraceEvent.dll" /reference:System.Web.Extensions.dll (Join-Path $targetRoot 'ResultResponseReader.cs')

if ($LASTEXITCODE -ne 0) { throw 'Real-time response reader compilation failed' }

& (Join-Path $binaryRoot 'ResultResponseReader.exe') --self-test

if ($LASTEXITCODE -ne 0) { throw 'Real-time response reader self-test failed' }

