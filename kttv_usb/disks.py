"""USB 메모리 찾기, 파티션 만들기, 꺼내기. macOS는 diskutil, Windows는 PowerShell을 쓴다.

지우는 함수(erase)는 고를 때 본 디스크와 지금 그 번호의 디스크가 같은지 직전에 다시 확인한다.
"""
import base64
import json
import os
import plistlib
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

LABEL = 'KTTV'
MIN_BYTES = 15_000_000_000          # 16 GB라고 파는 USB 메모리의 실제 크기는 이보다 조금 크다
WINDOWS = sys.platform == 'win32'


class DiskError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 오류."""


@dataclass(frozen=True)
class Volume:
    number: int                     # 몇 번째 파티션인가
    path: str                       # 마운트 위치. 없으면 빈 글
    fat32: bool


@dataclass(frozen=True)
class Disk:
    id: str                         # macOS disk4, Windows 디스크 번호
    name: str
    size: int
    serial: str                     # 같은 자리에 다른 USB가 꽂힌 것을 알아보는 값
    mbr: bool
    volumes: tuple

    def same_device(self, other):
        return (self.id, self.name, self.size, self.serial) == (other.id, other.name, other.size, other.serial)


def find(disk):
    """고른 디스크의 지금 상태. 빠졌거나 다른 것으로 바뀌었으면 멈춘다."""
    for now in list_disks():
        if now.same_device(disk):
            return now
    raise DiskError('고른 USB 메모리가 빠졌거나 바뀌었어요. 다시 골라 주세요.')


# ---------------------------------------------------------------- macOS
MAC_LIST = ['list', '-plist', 'external', 'physical']


def _diskutil(*args):
    done = subprocess.run(['/usr/sbin/diskutil', *args], capture_output=True)
    if done.returncode:
        text = (done.stderr + done.stdout).decode('utf-8', 'replace').strip()
        raise DiskError('USB 메모리를 다루지 못했어요.\n' + text[-300:])
    return done.stdout


def _mac_info(node):
    return plistlib.loads(_diskutil('info', '-plist', node))


def _mac_is_usb_stick(info):
    return (info.get('BusProtocol') == 'USB' and not info.get('Internal') and info.get('RemovableMedia')
            and info.get('WritableMedia') and info.get('WholeDisk'))


def _mac_list():
    result = []
    for entry in plistlib.loads(_diskutil(*MAC_LIST))['AllDisksAndPartitions']:
        try:
            info = _mac_info(entry['DeviceIdentifier'])
            if not _mac_is_usb_stick(info):
                continue
            volumes = []
            for number, part in enumerate(entry.get('Partitions', []), 1):
                detail = _mac_info(part['DeviceIdentifier'])
                volumes.append(Volume(number, detail.get('MountPoint') or '',
                                      'FAT32' in (detail.get('FilesystemUserVisibleName') or detail.get('FilesystemName') or '')))
        except DiskError:
            continue                # 목록을 읽는 사이에 빠졌다
        result.append(Disk(entry['DeviceIdentifier'], (info.get('MediaName') or 'USB').strip(), info['TotalSize'],
                           info.get('DeviceTreePath') or '', entry.get('Content') == 'FDisk_partition_scheme', tuple(volumes)))
    return result


def _mac_erase(disk):
    _diskutil('eraseDisk', 'FAT32', LABEL, 'MBRFormat', disk.id)


def _mac_remount(disk):
    """뺐다가 다시 붙인다. 그래야 다음에 읽는 내용이 메모리가 아니라 USB에서 온다."""
    _diskutil('unmount', disk.id + 's1')
    _diskutil('mount', disk.id + 's1')


# ---------------------------------------------------------------- Windows
WIN_LIST = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
# UASP로 붙는 USB 메모리는 Win32_DiskDrive의 InterfaceType이 SCSI다. USB인지는 Get-Disk의 BusType으로만 본다.
$sticks = @(Get-CimInstance Win32_DiskDrive | Where-Object { $_.MediaType -eq 'Removable Media' } | ForEach-Object { [int]$_.Index })
$out = @(Get-Disk | Where-Object { $sticks -contains [int]$_.Number -and "$($_.BusType)" -eq 'USB' -and -not $_.IsBoot -and -not $_.IsSystem -and -not $_.IsReadOnly } | ForEach-Object {
    $disk = $_
    $volumes = @(Get-Partition -DiskNumber $disk.Number -ErrorAction SilentlyContinue | Sort-Object Offset | ForEach-Object {
        $letter = if ([int][char]$_.DriveLetter) { "$($_.DriveLetter):\" } else { '' }
        $volume = $_ | Get-Volume -ErrorAction SilentlyContinue
        @{ path = $letter; fs = "$($volume.FileSystem)" }
    })
    @{ id = "$($disk.Number)"; name = "$($disk.FriendlyName)".Trim(); size = [long]$disk.Size; serial = "$($disk.UniqueId)"; style = "$($disk.PartitionStyle)"; volumes = $volumes }
})
ConvertTo-Json -InputObject $out -Depth 4 -Compress
"""

# Windows의 FAT32 포맷은 32 GB까지만 된다. 설치 파일과 순정 백업을 합쳐도 10 GB 안쪽이라 앞 32 GB만 쓴다.
# 드라이브 문자는 포맷한 뒤에 붙인다. 먼저 붙이면 탐색기가 "포맷할까요?" 창을 띄운다.
WIN_ERASE = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try {
    $n = %(number)d
    $d = Get-Disk -Number $n
    if ("$($d.BusType)" -ne 'USB' -or $d.IsBoot -or $d.IsSystem -or [long]$d.Size -ne %(size)d -or "$($d.UniqueId)" -cne %(serial)s) { exit 10 }
    if ("$($d.PartitionStyle)" -ne 'RAW') { Clear-Disk -Number $n -RemoveData -RemoveOEM -Confirm:$false }
    $style = "$((Get-Disk -Number $n).PartitionStyle)"
    if ($style -eq 'RAW') { Initialize-Disk -Number $n -PartitionStyle MBR }
    elseif ($style -ne 'MBR') { Set-Disk -Number $n -PartitionStyle MBR }
    $free = [long](Get-Disk -Number $n).LargestFreeExtent
    $size = [Math]::Min($free, 32000MB)
    $p = New-Partition -DiskNumber $n -Size $size -MbrType FAT32
    $p | Format-Volume -FileSystem FAT32 -NewFileSystemLabel %(label)s -Confirm:$false | Out-Null
    $p | Add-PartitionAccessPath -AssignDriveLetter
    exit 0
} catch {
    [IO.File]::WriteAllText(%(log)s, "$_")
    exit 11
}
"""
WIN_ELEVATE = r"""
try { $p = Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','%s' } catch { exit 12 }
exit $p.ExitCode
"""


def _quote(text):
    return "'" + text.replace("'", "''") + "'"


def _encode(script):
    return base64.b64encode(script.encode('utf-16-le')).decode()


def _powershell(script):
    return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', _encode(script)],
                          capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def _win_parse(text):
    result = []
    for row in json.loads(text or '[]'):
        volumes = tuple(Volume(i, v['path'], v['fs'] == 'FAT32') for i, v in enumerate(row['volumes'] or [], 1))
        result.append(Disk(row['id'], row['name'] or 'USB', row['size'], row['serial'], row['style'] == 'MBR', volumes))
    return result


def _win_list():
    done = _powershell(WIN_LIST)
    if done.returncode:
        raise DiskError('USB 메모리 목록을 읽지 못했어요.\n' + done.stderr.decode('utf-8', 'replace')[-300:])
    return _win_parse(done.stdout.decode('utf-8-sig').strip())


def _win_erase(disk):
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder, 'error.txt')
        script = WIN_ERASE % {'number': int(disk.id), 'size': disk.size, 'serial': _quote(disk.serial),
                              'label': _quote(LABEL), 'log': _quote(str(log))}
        code = _powershell(WIN_ELEVATE % _encode(script)).returncode
        if code == 10:
            raise DiskError('고른 USB 메모리가 바뀌었어요. 아무것도 지우지 않았어요.')
        if code == 12:
            raise DiskError('관리자 권한을 받지 못했어요. 아무것도 지우지 않았어요.\n다시 누르고 권한을 묻는 창에서 "예"를 누르세요.')
        if code:
            detail = log.read_text('utf-8', 'replace') if log.exists() else '코드 %d' % code
            raise DiskError('USB 메모리를 포맷하지 못했어요.\n' + detail[-300:])


# ---------------------------------------------------------------- 공통
def list_disks():
    """쓸 수 있는 USB 메모리. 내장 디스크, 외장 SSD·하드, 16 GB보다 작은 것은 나오지 않는다."""
    return [disk for disk in (_win_list() if WINDOWS else _mac_list()) if disk.size >= MIN_BYTES]


def erase(disk):
    """디스크를 지우고 MBR + FAT32 파티션 하나를 만든다. 새 상태를 돌려준다."""
    find(disk)
    (_win_erase if WINDOWS else _mac_erase)(disk)
    now = find(disk)
    if not (now.mbr and now.volumes and now.volumes[0].path and now.volumes[0].fat32):
        raise DiskError('USB 메모리를 포맷했지만 열 수 없어요. 뺐다가 다시 꽂고 해 보세요.')
    return now


def reopen(disk):
    if not WINDOWS:
        _mac_remount(disk)
    return find(disk)


def eject(disk):
    """꺼낸다. Windows에서는 하지 않는다(파일마다 디스크까지 썼으므로 탐색기에서 꺼내면 된다)."""
    if WINDOWS:
        return False
    os.sync()
    _diskutil('eject', disk.id)
    return True
