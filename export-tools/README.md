# 테이블TV 설치 USB 만들기

릴리스에서 설치 파일을 받아 USB 메모리를 포맷하고 복사하는 창 프로그램. macOS와 Windows 10/11(x64)에서 돈다. 따로 깔 것은 없다.

```sh
curl -fsSL <릴리스 자산 주소>/KttvUsb.sh | sh        # macOS
```

```powershell
irm <릴리스 자산 주소>/KttvUsb.ps1 | iex             # Windows (PowerShell)
```

> 아직 릴리스를 올린 곳이 없다. 주소는 저장소가 정해지면 `pack.py --base`로 넣는다.
> macOS에서는 가상 디스크로 끝까지 확인했다. 진짜 Windows에서는 아직 돌려 보지 않았다.

## 하는 일

1. 실행기가 고정한 Python(약 30 MB, Tkinter 포함)과 앱을 OS 임시 폴더의 `kttv-usb/`에 받고 창을 띄운다.
2. USB 메모리를 고르고 확인하면 설치 파일(약 1.2 GB)을 받는다. 끊기면 다음에 이어서 받는다.
3. MBR + FAT32 파티션 하나를 만든다. Windows에서는 이때만 관리자 권한을 묻고, 앞 32 GB만 쓴다(Windows의 FAT32 포맷 한계).
4. 복사한 뒤 USB에서 다시 읽어 SHA-256을 확인한다. Windows에서는 메모리에 남은 내용을 읽을 수도 있다. 시스템 이미지와 커널은 테이블TV의 설치 화면이 쓰기 전에 한 번 더 확인한다.

받은 설치 파일은 USB를 만든 뒤 창을 닫으면 지운다. Python과 앱은 임시 폴더에 남는다.

## 지키는 것

- 내장 디스크, 외장 SSD·하드, 16 GB보다 작은 USB는 목록에 나오지 않는다. "고정 디스크"로 잡히는 일부 고속 USB 메모리도 나오지 않는다.
- 지우기 직전에 이름·크기·고유값으로 같은 USB인지 다시 확인한다.
- **USB에 순정 백업(`kttv/backup`)이 있으면 포맷하지 않고 설치 파일만 바꾼다.** 순정으로 돌아가는 유일한 사본이다.
- 설치하다가 멈춘 USB(`kttv/job.txt`)는 건드리지 않는다.
- `kttvboot.img`를 맨 끝에 쓴다. 만들다 만 USB로는 설치 화면이 뜨지 않는다.

## 구성

| 파일 | 내용 |
|---|---|
| `KttvUsb.sh`, `KttvUsb.ps1` | 실행기의 틀. `pack.py`가 주소와 해시를 채운다. `ps1`은 ASCII만 쓴다(한국어는 base64) |
| `kttv_usb/` | 앱. `disks.py`(찾기·파티션), `core.py`(받기·복사·확인), `gui.py`(창). 표준 라이브러리만 쓴다 |
| `python.lock` | 실행기가 받는 Python의 주소와 SHA-256 |
| `pack.py` | 릴리스에 올릴 파일을 만든다. 배포용이 아닌 USB 폴더는 거절한다 |
| `test/` | 시험 |

## 릴리스 만들기

```sh
export-tools/pack.py --base https://github.com/<계정>/<저장소>/releases/download/<태그> <배포용 USB 폴더> <출력 폴더>
```

배포용 USB 폴더를 만드는 법과 같이 올려야 하는 소스·라이선스는 [tools/usb-installer](../tools/usb-installer/README.md#배포용)에 있다. 출력 폴더의 파일을 모두 그 태그의 릴리스에 올린다. 누구나 받을 수 있는 저장소여야 한다.

올리지 않고 보려면 `--base file://<출력 폴더>`로 묶고 `sh <출력 폴더>/KttvUsb.sh`를 실행한다.

## 시험

```sh
<임시 폴더>/kttv-usb/python-3.12.16/bin/python3 export-tools/test/make_test.py   # macOS, 가상 디스크. 약 30초
python3 export-tools/test/windows_test.py <pwsh> [<출력 폴더>/KttvUsb.ps1]        # 가짜 디스크 명령으로 PowerShell 확인
```
