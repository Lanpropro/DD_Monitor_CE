"""Test the one-click support report with isolated Windows event and install data."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'tools/diagnostics/DDMonitorCE-check.cmd'
MOCKS = r'''
Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Utility');
function Get-ItemProperty($Path) {
    if ($Path -like '*CurrentVersion') {
        return @{DisplayVersion='25H2'; CurrentBuild='26200'; UBR=123}
    }
    if ($Path -like 'HKCU:*') {
        return @{DisplayVersion='1.0.1'; InstallLocation=$env:DDM_FIXTURE_ROOT;
                 UninstallString=([char]34 + (Join-Path $env:DDM_FIXTURE_ROOT '.ddm-uninstall\unins000.exe') + [char]34)}
    }
}
function Get-AuthenticodeSignature($LiteralPath) { @{Status='NotSigned'} }
function New-Event($file, $process, $activity, $data) {
    $event = [pscustomobject]@{TimeCreated=(Get-Date); ActivityId=$activity;
        Xml=('<Event><EventData><Data Name="FileName">'+$file+'</Data><Data Name="ProcessName">'+$process+'</Data>'+$data+'</EventData></Event>')}
    $event | Add-Member -MemberType ScriptMethod -Name ToXml -Value { $this.Xml } -PassThru
}
function Get-WinEvent($FilterHashtable,$LogName,$FilterXPath,$MaxEvents) {
    if ($env:DDM_FIXTURE_NO_LOG) { throw [UnauthorizedAccessException]::new() }
    $activity = [guid]'a5fdf83d-3bc7-499e-b9e8-f53e411d1bbe'
    if ($FilterXPath) {
        if ($FilterXPath -notlike '*{A5FDF83D-3BC7-499E-B9E8-F53E411D1BBE}*') { throw 'Wrong correlation' }
        return New-Event '' '' $activity '<Data Name="TotalSignatureCount">0</Data>'
    }
    New-Event '\Device\HarddiskVolume1\Other\libmpv-2.dll' '\Device\HarddiskVolume1\Other\another.exe' $activity '<Data Name="PolicyName">OtherApp</Data>'
    New-Event '\Device\HarddiskVolume1\Program Files\DDMonitorCE\_internal\libmpv-2.dll' '' $activity '<Data Name="PolicyName">Fixture policy</Data>'
    New-Event ('\Device\HarddiskVolume1'+$env:DDM_FIXTURE_ROOT.Substring(2)+'\.ddm-uninstall\unins000.exe') '' ([guid]::Empty) ''
}
'''


@unittest.skipUnless(os.name == 'nt', 'requires Windows PowerShell')
class PlaybackInstallReportTests(unittest.TestCase):
    def report(self, directory, *, log_available=True):
        report_dir = Path(directory)
        app = report_dir / 'Custom install'
        library = app / '_internal' / 'libmpv-2.dll'
        library.parent.mkdir(parents=True)
        library.write_bytes(b'fixture library')
        uninstaller = app / '.ddm-uninstall' / 'unins000.exe'
        uninstaller.parent.mkdir()
        uninstaller.write_bytes(b'fixture uninstaller')
        env = {**os.environ, 'DDM_REPORT_DIR': directory, 'DDM_FIXTURE_ROOT': str(app),
               'DDM_FIXTURE_NO_LOG': '' if log_available else '1', 'LOCALAPPDATA': directory,
               'ProgramFiles': directory, 'ProgramW6432': directory}
        command = []
        for line in SCRIPT.read_text(encoding='ascii').splitlines():
            line = line.strip().removesuffix(' ^')
            if line.startswith('"$ErrorActionPreference'):
                command.append(line[1:-1])
            elif command and line.startswith('"'):
                command.append(line[1:-1])
            elif command:
                break
        result = subprocess.run(['powershell.exe', '-NoProfile', '-Command', MOCKS + '\n' + ' '.join(command)],
                                env=env, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        return (report_dir / 'DDMonitorCE-check.txt').read_text(encoding='utf-8-sig')

    def test_reports_only_relevant_blocks_and_correlated_signature(self):
        with tempfile.TemporaryDirectory() as directory:
            report = self.report(directory)
            self.assertNotIn(directory, report)
        self.assertIn('Uninstall registrations: 1', report)
        self.assertIn('Registered uninstall EXE present: True', report)
        self.assertIn('paired .dat present: False', report)
        self.assertIn('libmpv SHA256: ' + hashlib.sha256(b'fixture library').hexdigest().upper(), report)
        self.assertIn('PolicyName: Fixture policy', report)
        self.assertIn('TotalSignatureCount: 0', report)
        self.assertIn('unins000.exe', report.split('Code Integrity', 1)[1])
        self.assertNotIn('OtherApp', report)
        self.assertNotIn('HarddiskVolume', report)

    def test_missing_event_access_keeps_installation_report(self):
        with tempfile.TemporaryDirectory() as directory:
            report = self.report(directory, log_available=False)
        self.assertIn('Code Integrity log: unavailable', report)
        self.assertIn('libmpv signature: NotSigned', report)


if __name__ == '__main__':
    unittest.main(verbosity=2)
