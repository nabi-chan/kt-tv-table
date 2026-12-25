# KT 기가지니 테이블TV LineageOS 설치 도구

KT 기가지니 테이블TV(`CT1105_BW`)에 USB 메모리 하나로 LineageOS를 설치하는 도구입니다. 기기 분해나 adb 연결 없이 설치, 업데이트, 순정 백업과 복원을 수행합니다.

이 저장소는 다음 세 가지로 구성되어 있습니다.

- **USB 만들기 프로그램**: 설치 파일을 내려받아 USB 메모리를 준비하는 macOS·Windows용 프로그램
- **확인 앱**: 순정 OS에서 기기의 호환성을 검사하고 부팅 설정을 변경하는 앱
- **설치 프로그램**: USB로 부팅하여 백업, 설치, 업데이트, 복원을 수행하는 프로그램

## 지원 환경

| 항목 | 조건 |
|---|---|
| 기기 | `CT1105_BW`, 순정 펌웨어 1.0.2160 |
| USB 메모리 | 16 GB 이상 |
| USB를 만들 컴퓨터 | macOS 또는 Windows 10/11(x64) |

> [!WARNING]
> 이 도구는 기기의 부팅 설정과 내장 저장소를 변경하며, 처음 설치할 때 기기의 데이터를 모두 삭제합니다. 작업 중 전원이 차단되면 기기가 부팅되지 않을 수 있습니다. 사용에 따른 책임은 사용자에게 있습니다.

## 검증 현황

| 항목 | 상태 |
|---|---|
| 순정 백업, 신규 설치 | 실제 기기에서 확인 |
| 업데이트 | 실제 기기에서 확인 |
| 릴리스 1.0.0의 시스템 이미지(Wi-Fi, 블루투스 포함) | 실제 기기에서 확인하지 않음 |
| 순정 복원 | QEMU에서만 확인 |
| Google 앱과 Widevine 함께 설치 | 이미지 검증만 수행. 실제 기기에서는 확인하지 않음 |
| USB 만들기 프로그램(macOS) | 가상 디스크로 확인 |
| USB 만들기 프로그램(Windows) | 모의 시험만 수행. 실제 Windows에서는 확인하지 않음 |

### 릴리스 1.0.0

- Google 앱과 Widevine은 포함되어 있지 않습니다. 직접 준비한 파일을 [함께 설치](#google-앱과-widevine-함께-설치하기-선택)할 수 있습니다.
- 일부 앱에서 미디어를 처리할 때 앱이 멈추거나 종료되는 문제의 수정 사항이 포함되어 있습니다.
- GPU가 버스 오류로 멈추면 칩을 초기화하여 복구를 시도합니다. 실제 오류 상황에서 복구되는지는 확인하지 않았습니다.

## 사용 방법

### 1. 설치 USB 만들기

아래 명령으로 실행합니다. 별도로 설치할 프로그램은 없습니다.

```sh
# macOS
curl -fsSL https://github.com/nabi-chan/kt-tv-table/releases/latest/download/KttvUsb.sh | sh
```

```powershell
# Windows (PowerShell)
irm https://github.com/nabi-chan/kt-tv-table/releases/latest/download/KttvUsb.ps1 | iex
```

프로그램은 항상 최신 릴리스의 설치 파일을 사용합니다. USB 메모리를 선택하면 설치 파일(약 1.2 GB)을 내려받아 포맷, 복사, 검증을 차례로 진행합니다. **USB 메모리의 기존 내용은 삭제됩니다.** 단, 순정 백업이 들어 있는 USB는 포맷하지 않고 설치 파일만 교체합니다.

`make_usb.py`로 만든 폴더를 직접 복사할 수도 있습니다. 이 경우 USB 메모리를 MBR 방식으로 초기화하고 첫 번째 파티션을 FAT32로 포맷한 뒤, 폴더의 내용을 최상위에 복사하십시오.

#### Google 앱과 Widevine 함께 설치하기 (선택)

이 저장소와 릴리스는 Google 앱과 Widevine을 제공하지 않습니다. 직접 준비한 파일을 USB 만들기 프로그램에서 선택하면 시스템 이미지에 추가합니다.

| 항목 | 필요한 파일 |
|---|---|
| Google 앱 | [MindTheGapps](https://github.com/MindTheGapps/17.0.0-arm64-ATV/releases)의 `17.0.0-arm64-ATV` **minimal** ZIP. `full`과 `gtv`는 지원하지 않습니다 |
| Widevine(L3) | `com.google.android.widevine.nonupdatable.apex`, SHA-256 `d5f36c0da3d5af782cd580227110b007fd21c3b3c25448af3e67c8652b60d82a` |

- 이미 LineageOS를 설치한 기기에는 파일을 선택하여 만든 USB로 **업데이트**하면 추가됩니다. 앱과 데이터는 유지됩니다.
- 이후 버전으로 업데이트할 때에도 파일을 다시 선택해야 합니다. 선택하지 않으면 해당 구성 요소가 제거됩니다.
- Google 설정 마법사는 설치하지 않으며, LineageOS의 설정 마법사를 사용합니다.
- 이렇게 만든 USB 메모리와 이미지는 타인에게 배포하지 마십시오.

### 2. 기기에 설치하기

1. 전원 어댑터가 단단히 연결되어 있는지 확인합니다.
2. 순정 OS가 켜진 상태에서 USB 메모리를 연결합니다. 확인 앱이 자동으로 실행됩니다. 검사 중에는 기기의 저장소에 쓰지 않습니다.
3. **계속**을 누르고 안내에 따라 부팅 설정을 변경합니다. 기기가 자동으로 다시 시작됩니다. **이 단계에서는 전원을 절대 차단하지 마십시오.**
4. 설치 화면에서 **설치**를 선택합니다. 순정 시스템을 USB에 백업한 후 설치를 진행합니다.
5. 설치가 끝나면 USB 메모리를 분리합니다. 기기가 다시 시작됩니다.

설치 중 전원이 차단된 경우, USB 메모리를 연결한 상태로 전원을 다시 켜면 중단된 지점부터 이어서 진행합니다.

### 3. 업데이트, 백업 및 복원

USB 메모리를 연결하고 전원을 켜면 메뉴가 표시됩니다.

| 메뉴 | 표시 조건 | 동작 |
|---|---|---|
| 설치 | 순정 | 백업이 없으면 먼저 백업한 후 설치합니다 |
| 순정 백업 | 순정, 해당 기기의 백업이 USB에 없음 | 설치하지 않고 백업만 수행합니다 |
| 업데이트 | LineageOS | 앱과 데이터를 유지하고 시스템을 교체합니다 |
| 처음부터 설치 | LineageOS | 데이터를 삭제하고 다시 설치합니다 |
| 순정 복원 | 해당 기기의 백업이 USB에 있음 | 순정 상태로 되돌립니다 |

터치를 사용할 수 없는 경우 적외선 리모컨의 방향키와 확인 버튼으로 조작할 수 있습니다.

> [!IMPORTANT]
> USB 메모리의 `kttv/backup/` 폴더를 컴퓨터에 별도로 보관하십시오. 순정으로 복원할 수 있는 유일한 사본이며, LineageOS를 설치한 후에는 다시 만들 수 없습니다. 기기 고유 정보가 포함되어 있으므로 타인에게 제공하지 마십시오.

## 안전 설계

### 기기

- 모델, 펌웨어, 부팅 슬롯, 부트로더, 서명된 이미지를 검사하며, 하나라도 조건에 맞지 않으면 부팅 설정을 변경하지 않습니다.
- 쓰기 대상은 p2, p6(로고가 있는 경우), p8, p10, p19~p21 파티션입니다. SPI NOR에는 직접 쓰지 않습니다.
- 모든 쓰기는 비교, 쓰기, 다시 읽어 비교의 순서로 수행합니다.
- 커널(p8)을 마지막에 기록합니다. 설치가 완료되기 전에는 USB의 설치 커널로만 부팅합니다.

### USB 만들기 프로그램

- 내장 디스크, 외장 SSD·하드디스크, 16 GB 미만의 USB 메모리는 목록에 표시하지 않습니다.
- 포맷 직전에 이름, 크기, 고유값으로 선택한 USB 메모리가 맞는지 다시 확인합니다.
- 내려받은 파일과 복사한 파일을 SHA-256으로 검증합니다.
- 설치가 중단된 상태의 USB 메모리(`kttv/job.txt`)는 변경하지 않습니다.
- `kttvboot.img`를 마지막에 기록하므로, 완성되지 않은 USB 메모리로는 설치 화면이 실행되지 않습니다.

## 저장소 구성

| 경로 | 설명 |
|---|---|
| `KttvUsb.sh`, `KttvUsb.ps1` | USB 만들기 프로그램 실행 스크립트의 템플릿. `pack.py`가 주소와 해시를 채웁니다 |
| `kttv_usb/` | USB 만들기 프로그램. Python 표준 라이브러리만 사용합니다 |
| `python.lock` | 실행 스크립트가 내려받는 Python의 주소와 SHA-256 |
| `pack.py` | 릴리스에 게시할 파일을 생성합니다 |
| `app/` | 확인 앱(`SmartFactory.apk`) |
| `installer/` | 설치 프로그램. 기준 해시는 `installer/facts.h`에서 관리합니다 |
| `make_usb.py` | 설치 USB에 넣을 폴더를 생성합니다 |
| `check_dist.py` | 배포할 수 없는 파일이 포함되어 있는지 검사합니다 |
| `convert_backup.py` | `dd`로 만든 순정 백업을 이 도구의 형식으로 변환합니다 |
| `test/` | 시험 코드 |

## 빌드

설치 커널과 LineageOS 이미지는 별도의 `kt-table-tv` 저장소에서 빌드합니다. 해당 저장소를 같은 상위 폴더에 두거나 `KT_TABLE_TV` 환경 변수로 경로를 지정하십시오. 소스 주석에 있는 `docs/`와 `tools/` 경로도 해당 저장소를 기준으로 합니다.

```sh
# 1. 확인 앱 (macOS, JDK 25, Android SDK·NDK, ktt 저장소 필요)
SDK=<Android SDK> KTT_ROOT=<ktt 저장소> JAVA_HOME=<JDK> app/build.sh <앱 폴더>

# 2. 설치 프로그램과 설치 커널 (arm64 Linux)
installer/build.sh <프로그램 폴더>
INSTALLER_OUT=<프로그램 폴더> OUT=<커널 폴더> "$KT_TABLE_TV/tools/kernel/build.sh" installer

# 3. USB 폴더
python3 make_usb.py --apk <앱 폴더>/SmartFactory.apk --boot <커널 폴더>/kttvboot.img \
  --kernel <내장 저장소용 kttvboot.img> --system <system.img> --version <버전> \
  [--logo <p6 이미지>] [--dist] <출력 폴더>
```

설치 화면의 문구를 변경한 경우 `installer/gen_font.py`로 `installer/font.bin`을 다시 생성해야 합니다.

## 릴리스 만들기

Google 앱, Widevine, KT 브랜드 자산, 순정 펌웨어가 포함된 이미지는 배포할 수 없습니다. 다음 절차에 따라 배포용 이미지를 준비하십시오.

1. LineageOS를 `KTTV_DIST=true`로 빌드합니다.
2. 해당 빌드의 `ramdisk.img`와 linux-firmware의 펌웨어로 내장 저장소용 커널을 빌드합니다.
3. `make_usb.py --dist`로 USB 폴더를 생성하고 `check_dist.py`로 검사합니다.
4. 릴리스 파일을 생성합니다.

```sh
python3 pack.py --tag <버전> <배포용 USB 폴더> <출력 폴더>
```

출력 폴더의 모든 파일을 같은 이름의 태그(예: `1.0.0`)로 만든 릴리스에 게시합니다. 최신 릴리스로 지정된 버전이 USB 만들기 프로그램에 자동으로 적용됩니다. 로그인하지 않고 내려받을 수 있는 저장소여야 합니다. 게시하기 전에 확인하려면 `--base file://<출력 폴더>`로 생성한 후 `sh <출력 폴더>/KttvUsb.sh`를 실행하십시오.

## 시험

| 파일 | 실행 환경 | 내용 |
|---|---|---|
| `test/make_test.py` | macOS | 가상 디스크로 USB 만들기의 전체 과정을 검증합니다 |
| `test/addons_test.py` | Linux(root) | Google 앱과 Widevine을 추가한 이미지를 마운트하여 원본과 비교합니다 |
| `test/windows_test.py` | PowerShell | 모의 디스크 명령으로 Windows용 스크립트를 검증합니다 |
| `test/worker_test.py` | macOS | 순정 백업 사본으로 확인 앱의 검사와 쓰기를 검증합니다 |
| `test/spi_test.c` | macOS | 모의 제어기로 SPI 읽기를 검증합니다 |
| `test/sha256_test.py` | arm64 Linux | SHA-256 구현을 `hashlib`과 비교합니다 |
| `test/qemu_cases.sh` | arm64 Linux | QEMU에서 백업, 설치, 업데이트, 복원과 전원 차단 상황을 검증합니다. `KTTV_QEMU=1`로 빌드한 커널이 필요합니다 |

실행 방법은 각 파일의 첫머리에 있습니다. `worker_test.py`와 `qemu_cases.sh`에는 순정 백업이 필요하며, 백업은 저장소에 포함되어 있지 않습니다.
