@echo off
setlocal DisableDelayedExpansion
set "DDM_REPORT_DIR=%~dp0"

"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$report=Join-Path $env:DDM_REPORT_DIR 'DDMonitorCE-check.txt';" ^
  "$exe='DD'+[char]0x76D1+[char]0x63A7+[char]0x5BA4+'CE.exe';" ^
  "$channel='Microsoft-Windows-CodeIntegrity/Operational';" ^
  "function EventData($event) { $fields=@{}; foreach ($d in ([xml]$event.ToXml()).Event.EventData.Data) { if ($d.Name) { $fields[[string]$d.Name]=[string]$d.'#text' } }; $fields };" ^
  "function Field($fields,$first,$second) { if ($fields[$first]) { $fields[$first] } else { $fields[$second] } };" ^
  "$lines=@('DDMonitorCE playback / uninstall check';" ^
  "'Collected: '+(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz');" ^
  "$os=Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion';" ^
  "'Windows: '+$os.DisplayVersion+' (build '+$os.CurrentBuild+'.'+$os.UBR+')';" ^
  "$keys='HKLM:\SOFTWARE','HKLM:\SOFTWARE\WOW6432Node','HKCU:\SOFTWARE';" ^
  "$registered=@(); $roots=@();" ^
  "foreach ($key in $keys) {" ^
  "  $entry=Get-ItemProperty ($key+'\Microsoft\Windows\CurrentVersion\Uninstall\DDMonitorCE_is1') -ErrorAction SilentlyContinue;" ^
  "  if ($entry) { $registered+=$entry; $root=$entry.InstallLocation; if (-not $root) { $root=$entry.'Inno Setup: App Path' }; if ($root) { $roots+=$root } };" ^
  "};" ^
  "'Uninstall registrations: '+$registered.Count;" ^
  "foreach ($entry in $registered) {" ^
  "  'Registered version: '+$entry.DisplayVersion;" ^
  "  $command=([string]$entry.UninstallString).TrimStart([char]34);" ^
  "  if ($command -match '^([A-Za-z]:\\.+?\.exe)(?=\s|'+[char]34+'|$)') {" ^
  "    'Registered uninstall EXE present: '+(Test-Path -LiteralPath $Matches[1] -PathType Leaf);" ^
  "  } else { 'Registered uninstall EXE present: unknown' };" ^
  "};" ^
  "foreach ($base in @($env:ProgramW6432,$env:ProgramFiles)) { if ($base) { $roots+=Join-Path $base 'DDMonitorCE' } };" ^
  "if ($env:LOCALAPPDATA) { $roots+=Join-Path $env:LOCALAPPDATA 'Programs\DDMonitorCE' };" ^
  "$roots=@($roots | Where-Object { $_ -match '^[A-Za-z]:\\.+' } | ForEach-Object { $_.TrimEnd('\') } | Select-Object -Unique);" ^
  "$installCount=0;" ^
  "foreach ($root in $roots) {" ^
  "  if (-not (Test-Path -LiteralPath $root -PathType Container)) { continue };" ^
  "  $installCount++; ''; 'Installation '+$installCount;" ^
  "  $app=Get-Item -LiteralPath (Join-Path $root $exe) -ErrorAction SilentlyContinue;" ^
  "  if ($app) { 'EXE version: '+$app.VersionInfo.ProductVersion } else { 'EXE: missing' };" ^
  "  $dll=Join-Path $root '_internal\libmpv-2.dll';" ^
  "  if (-not (Test-Path -LiteralPath $dll -PathType Leaf)) { $dll=Join-Path $root 'libmpv-2.dll' };" ^
  "  if (Test-Path -LiteralPath $dll -PathType Leaf) {" ^
  "    try { 'libmpv SHA256: '+(Get-FileHash -LiteralPath $dll).Hash } catch { 'libmpv SHA256: unavailable ('+$_.Exception.GetType().Name+')' };" ^
  "    try { 'libmpv signature: '+(Get-AuthenticodeSignature -LiteralPath $dll).Status } catch { 'libmpv signature: unavailable' };" ^
  "  } else { 'libmpv: missing' };" ^
  "  $uninstallers=@(Get-ChildItem -LiteralPath (Join-Path $root '.ddm-uninstall'),$root -Filter 'unins*.exe' -File -ErrorAction SilentlyContinue);" ^
  "  if (-not $uninstallers.Count) { 'Uninstaller EXE: missing' };" ^
  "  foreach ($uninstaller in $uninstallers) {" ^
  "    $data=[System.IO.Path]::ChangeExtension($uninstaller.FullName,'.dat');" ^
  "    'Uninstaller: '+$uninstaller.Name+'; paired .dat present: '+(Test-Path -LiteralPath $data -PathType Leaf);" ^
  "    try { 'Uninstaller signature: '+(Get-AuthenticodeSignature -LiteralPath $uninstaller.FullName).Status } catch { 'Uninstaller signature: unavailable' };" ^
  "  };" ^
  "};" ^
  "if (-not $installCount) { 'Installation folder: not found in registration or default locations' };" ^
  "''; 'Code Integrity (last 7 days, up to 1000 block records scanned):';" ^
  "$matched=0; $logReadable=$true;" ^
  "try { $blocks=Get-WinEvent -FilterHashtable @{LogName=$channel; Id=3077; StartTime=(Get-Date).AddDays(-7)} -MaxEvents 1000 } catch {" ^
  "  if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound,*') { $logReadable=$false; 'Code Integrity log: unavailable ('+$_.Exception.GetType().Name+')' };" ^
  "};" ^
  "foreach ($event in $blocks) {" ^
  "  $fields=EventData $event; $file=Field $fields 'FileName' 'File Name'; $process=Field $fields 'ProcessName' 'Process Name';" ^
  "  if (-not $file) { continue };" ^
  "  $name=[System.IO.Path]::GetFileName($file);" ^
  "  $ddmPath=$file -match '[\\/]DDMonitorCE[\\/]' -or $file -match '[\\/]\.ddm-uninstall[\\/]';" ^
  "  foreach ($root in $roots) { if ($root.Length -gt 3 -and $file -like ('*'+[WildcardPattern]::Escape($root.Substring(2))+'\*')) { $ddmPath=$true } };" ^
  "  if (-not ($name -eq $exe -or ($name -eq 'libmpv-2.dll' -and ($ddmPath -or $process -like ('*\'+$exe))) -or ($name -match '^unins\d+\.exe$' -and $ddmPath))) { continue };" ^
  "  $matched++; ''; '3077 '+$event.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss')+' '+$name;" ^
  "  foreach ($key in 'PolicyName','PolicyID','PolicyGuid','Status','RequestedSigningLevel','ValidatedSigningLevel') { if ($fields.ContainsKey($key)) { $key+': '+$fields[$key] } };" ^
  "  if ($event.ActivityId -and $event.ActivityId -ne [Guid]::Empty) {" ^
  "    $query='*[System[(EventID=3089) and Correlation[@ActivityID='+[char]39+$event.ActivityId.ToString('B').ToUpperInvariant()+[char]39+']]]';" ^
  "    try { foreach ($signature in (Get-WinEvent -LogName $channel -FilterXPath $query -MaxEvents 8)) {" ^
  "      $info=EventData $signature; '3089 signature details:';" ^
  "      foreach ($key in 'TotalSignatureCount','SignatureType','VerificationError') { if ($info.ContainsKey($key)) { $key+': '+$info[$key] } };" ^
  "    } } catch { '3089 signature details: unavailable' };" ^
  "  };" ^
  "  if ($matched -ge 12) { break };" ^
  "};" ^
  "if ($logReadable -and -not $matched) { 'No matching 3077 record in the scanned events' };" ^
  "); $lines | Set-Content -LiteralPath $report -Encoding UTF8;"

if errorlevel 1 goto failed
if "%~1"=="--no-open" exit /b 0
start "" notepad.exe "%~dp0DDMonitorCE-check.txt"
exit /b 0

:failed
echo Check failed. Press any key to close this window.
if "%~1"=="--no-open" exit /b 1
pause >nul
exit /b 1
