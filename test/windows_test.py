#!/usr/bin/env python3
"""Windows용 PowerShell을 가짜 디스크 명령으로 돌려 본다. 진짜 디스크는 건드리지 않는다. pwsh가 있으면 어느 OS에서든 돈다.

사용법: windows_test.py <pwsh> [<pack.py가 만든 KttvUsb.ps1>]
진짜 Windows의 저장소 명령, 관리자 권한 창, 창 띄우기는 확인하지 못한다.
"""
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from kttv_usb import disks  # noqa: E402

PWSH = sys.argv[1]
MOCK = r"""
$script:style = '%s'; $script:log = @()
function Get-CimInstance { @([pscustomobject]@{Index=0;InterfaceType='SCSI';MediaType='Fixed hard disk media'}, [pscustomobject]@{Index=1;InterfaceType='USB';MediaType='External hard disk media'}, [pscustomobject]@{Index=2;InterfaceType='SCSI';MediaType='Removable Media'}) }
function Get-Disk { param($Number)
  $all = 0..2 | ForEach-Object { [pscustomobject]@{Number=$_;BusType=$(if ($_) {'USB'} else {'NVMe'});IsBoot=($_ -eq 0);IsSystem=($_ -eq 0);IsReadOnly=$false;FriendlyName="disk $_ ";Size=[uint64]61524148224;UniqueId="id'$_";PartitionStyle=$script:style;LargestFreeExtent=[uint64]61523099648} }
  if ($null -ne $Number) { $all[$Number] } else { $all } }
function Get-Partition { [CmdletBinding()] param($DiskNumber) [pscustomobject]@{Offset=2;DriveLetter=[char]0}; [pscustomobject]@{Offset=1;DriveLetter=[char]'E'} }
function Get-Volume { param([Parameter(ValueFromPipeline)]$p) process { if ([int]$p.DriveLetter) { [pscustomobject]@{FileSystem='FAT32'} } } }
function Clear-Disk { param($Number,[switch]$RemoveData,[switch]$RemoveOEM,[switch]$Confirm) $script:style = $script:after; Write-Host "clear $Number" }
function Initialize-Disk { param($Number,$PartitionStyle) $script:style = $PartitionStyle; Write-Host "init $Number $PartitionStyle" }
function Set-Disk { param($Number,$PartitionStyle) Write-Host "set $Number $PartitionStyle" }
function New-Partition { param($DiskNumber,$Size,$MbrType) Write-Host "part $DiskNumber $Size $MbrType"; [pscustomobject]@{n=1} }
function Format-Volume { param([Parameter(ValueFromPipeline)]$p,$FileSystem,$NewFileSystemLabel,[switch]$Confirm) process { %s; Write-Host "format $FileSystem $NewFileSystemLabel" } }
function Add-PartitionAccessPath { param([Parameter(ValueFromPipeline)]$p,[switch]$AssignDriveLetter) process { Write-Host "letter" } }
$script:after = '%s'
"""


def run(script, style='MBR', after='RAW', fail=''):
    done = subprocess.run([PWSH, '-NoProfile', '-NonInteractive', '-EncodedCommand', disks._encode(MOCK % (style, fail, after) + script)],
                          capture_output=True, text=True)
    return done.returncode, done.stdout.strip(), done.stderr


code, out, err = run(disks.WIN_LIST)
assert code == 0, err
found, = disks._win_parse(out)
assert found == disks.Disk('2', 'disk 2', 61524148224, "id'2", True, (disks.Volume(1, 'E:\\', True), disks.Volume(2, '', False))), found

with tempfile.TemporaryDirectory() as folder:
    log = pathlib.Path(folder, "err'or.txt")

    def erase(number=2, size=found.size, serial=found.serial):
        return disks.WIN_ERASE % {'number': number, 'size': size, 'serial': disks._quote(serial), 'label': disks._quote('KTTV'), 'log': disks._quote(str(log))}
    tail = 'part 2 33554432000 FAT32\nformat FAT32 KTTV\nletter'
    for style, after, first in (('MBR', 'RAW', 'clear 2\ninit 2 MBR\n'), ('GPT', 'RAW', 'clear 2\ninit 2 MBR\n'), ('RAW', 'RAW', 'init 2 MBR\n'),
                                ('GPT', 'GPT', 'clear 2\nset 2 MBR\n'), ('MBR', 'MBR', 'clear 2\n')):
        code, out, err = run(erase(), style, after)
        assert (code, out) == (0, first + tail), (style, after, code, out, err)
    # 다른 디스크면 지우기 전에 멈춘다
    for wrong in (erase(size=1), erase(serial="ID'2"), erase(number=0, serial="id'0")):
        assert run(wrong)[:2] == (10, ''), run(wrong)
    code, out, err = run(erase(), fail="throw 'broken'")
    assert code == 11 and log.read_text() == 'broken', (code, out, err)
    assert len(disks.WIN_ELEVATE % disks._encode(erase(serial='x' * 100))) < 8000

if len(sys.argv) > 2:
    text = pathlib.Path(sys.argv[2]).read_bytes()
    text.decode('ascii')
    assert b'@BASE@/' not in text and text.count(b'\r\n') == text.count(b'\n')
    check = "$e=$null; [void][Management.Automation.Language.Parser]::ParseFile('%s',[ref]$null,[ref]$e); if ($e) { $e; exit 1 }" % sys.argv[2]
    done = subprocess.run([PWSH, '-NoProfile', '-Command', check], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
print('통과')
