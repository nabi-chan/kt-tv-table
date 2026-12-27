# KT 기가지니 테이블TV LineageOS 설치 도구

KT 기가지니 테이블TV(`CT1105_BW`)에 USB 메모리 하나로 LineageOS를 설치하는 도구입니다. 기기 분해나 adb 연결 없이 설치, 업데이트, 순정 백업과 복원을 수행합니다.

이 저장소는 세 가지로 구성되어 있습니다.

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

프로그램은 TVOS의 최신 정식 릴리스를 기본으로 사용하며, 화면 위쪽의 목록에서 다른 릴리스를 선택할 수 있습니다. USB 메모리를 선택하면 설치 파일(약 1.2 GB)을 내려받아 포맷, 복사, 검증을 차례로 진행합니다. **USB 메모리의 기존 내용은 삭제됩니다.** 단, 순정 백업이 들어 있는 USB는 포맷하지 않고 설치 파일만 교체합니다.

#### 버전 선택

| 이름 | 릴리스 태그 | 설명 |
|---|---|---|
| TVOS | `1.0.3` | 리모컨과 터치로 사용하는 Android TV 화면. 기본값 |
| TabletOS | `1.0.0-tablet` | 태블릿 화면. 내비게이션 바와 태블릿용 앱을 사용합니다 |

- TVOS와 TabletOS는 데이터가 호환되지 않습니다. 서로 바꾸려면 설치 화면에서 **처음부터 설치**를 선택해야 하며, 기기의 앱과 데이터가 모두 삭제됩니다.
- TabletOS를 설치한 기기에 TVOS 1.0.2 이하를 **업데이트**하지 마십시오. 1.0.2 이하의 설치 화면은 두 버전을 구분하지 못합니다.

#### 디버그 버전

이름이 `-debug`로 끝나는 릴리스는 개발과 문제 확인을 위한 `userdebug` 빌드입니다. 일반적인 사용에는 정식 버전을 권장합니다.

- 개발자 옵션에서 USB 디버깅을 활성화한 후, 화면에서 승인한 컴퓨터만 adb로 연결할 수 있습니다.
- 개발자 옵션에서 루트 디버깅을 활성화하면 `adb root`를 사용할 수 있습니다. 승인한 컴퓨터가 기기의 모든 데이터에 접근할 수 있으므로 신뢰하는 컴퓨터만 승인하십시오.
- 정식 버전과 같은 키로 서명하므로 **업데이트**로 두 버전을 오갈 수 있으며 앱과 데이터는 유지됩니다.

#### Google 앱과 Widevine 함께 설치하기 (선택)

직접 준비한 파일을 USB 만들기 프로그램에서 선택하면 시스템 이미지에 추가합니다.

| 항목 | 필요한 파일 |
|---|---|
| Google 앱(TVOS) | [MindTheGapps](https://github.com/MindTheGapps/17.0.0-arm64-ATV/releases)의 `17.0.0-arm64-ATV` **minimal** ZIP. `full`과 `gtv`는 지원하지 않습니다 |
| Google 앱(TabletOS) | [MindTheGapps](https://github.com/MindTheGapps/17.0.0-arm64/releases)의 `17.0.0-arm64` ZIP. 저장 공간이 제한되어 Play 스토어와 Play 서비스를 중심으로 추가합니다 |
| Widevine(L3) | LineageOS 24의 Amlogic G12 계열 Android TV 기기(`amlogic/g12-common`, `lineage-24.0`)에 포함된 `com.google.android.widevine.nonupdatable.apex`. 3,334,144바이트, SHA-256 `d5f36c0da3d5af782cd580227110b007fd21c3b3c25448af3e67c8652b60d82a` |

- 이미 LineageOS를 설치한 기기에는 파일을 선택하여 만든 USB로 **업데이트**하면 추가됩니다. 앱과 데이터는 유지됩니다.
- 이후 버전으로 업데이트할 때도 파일을 다시 선택해야 합니다. 선택하지 않으면 해당 구성 요소가 제거됩니다.
- Widevine은 위의 해시와 일치하는 파일만 지원합니다. 다른 버전을 넣으면 기기가 부팅되지 않을 수 있으므로 해시 검사를 우회하지 마십시오.
- 이렇게 만든 USB 메모리와 이미지는 타인에게 배포하지 마십시오.

### 2. 기기에 설치하기

1. 전원 어댑터가 단단히 연결되어 있는지 확인합니다.
2. 순정 OS가 켜진 상태에서 USB 메모리를 연결합니다. 확인 앱이 자동으로 실행됩니다. 검사 중에는 기기의 저장소에 쓰지 않습니다.
3. **계속**을 누르고 안내에 따라 부팅 설정을 변경합니다. 기기가 자동으로 다시 시작됩니다. **이 단계에서는 전원을 절대 차단하지 마십시오.**
4. 설치 화면에서 **설치**를 선택합니다. 순정 시스템을 USB에 백업한 후 설치합니다.
5. 설치가 끝나면 USB 메모리를 분리합니다. 기기가 다시 시작됩니다.

설치 중 전원이 차단되어도 USB 메모리를 연결한 상태로 전원을 다시 켜면 중단된 지점부터 이어서 진행합니다.

### 3. 업데이트, 백업 및 복원

USB 메모리를 연결하고 전원을 켜면 메뉴가 표시됩니다.

| 메뉴 | 표시 조건 | 동작 |
|---|---|---|
| 설치 | 순정 | 백업이 없으면 먼저 백업한 후 설치합니다 |
| 순정 백업 | 순정, 해당 기기의 백업이 USB에 없음 | 설치하지 않고 백업만 수행합니다 |
| 업데이트 | LineageOS | 앱과 데이터를 유지하고 시스템을 교체합니다 |
| 처음부터 설치 | LineageOS | 데이터를 삭제하고 다시 설치합니다 |
| 순정 복원 | 해당 기기의 백업이 USB에 있음 | 순정 상태로 되돌립니다 |

LineageOS를 설치한 기기에 사용할 USB는 **순정 백업이 들어 있는 USB 메모리**로 만들어야 합니다. USB 만들기 프로그램이 부팅과 Wi-Fi에 필요한 파일을 순정 백업에서 추출합니다. 백업이 없는 USB는 기가지니 로고에서 멈춥니다. 다른 USB 메모리를 사용하려면 FAT32(MBR)로 포맷하고 보관한 `kttv/backup/` 폴더를 같은 경로에 복사한 후 프로그램을 실행하십시오.

터치를 사용할 수 없으면 적외선 리모컨의 방향키와 확인 버튼으로 조작할 수 있습니다.

> [!IMPORTANT]
> USB 메모리의 `kttv/backup/` 폴더를 컴퓨터에 별도로 보관하십시오. 순정으로 복원할 수 있는 유일한 사본이며, LineageOS를 설치한 후에는 다시 만들 수 없습니다. 기기 고유 정보가 포함되어 있으므로 타인에게 제공하지 마십시오.

## 저장소 구성

| 경로 | 설명 |
|---|---|
| `KttvUsb.sh`, `KttvUsb.ps1` | USB 만들기 프로그램 실행 스크립트의 템플릿. `pack.py`가 주소와 해시를 채웁니다 |
| `kttv_usb/` | USB 만들기 프로그램. Python 표준 라이브러리만 사용합니다 |
| `pack.py` | 릴리스에 게시할 파일을 생성합니다 |
| `app/` | 확인 앱(`SmartFactory.apk`) |
| `installer/` | 설치 프로그램. 기준 해시는 `installer/facts.h`에서 관리합니다 |
| `make_usb.py` | 설치 USB에 넣을 폴더를 생성합니다 |
| `check_dist.py` | 배포할 수 없는 파일이 포함되어 있는지 검사합니다 |
| `test/` | 시험 코드. 실행 방법은 각 파일의 첫머리에 있습니다 |

## 빌드

설치 커널과 LineageOS 이미지는 별도의 `kt-table-tv` 저장소에서 빌드합니다. 해당 저장소를 같은 상위 폴더에 두거나 `KT_TABLE_TV` 환경 변수로 경로를 지정하십시오.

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

설치 화면의 문구를 변경하면 `installer/gen_font.py`로 `installer/font.bin`을 다시 생성해야 합니다.

## 릴리스 만들기

Google 앱, Widevine, KT 브랜드 자산, 순정 펌웨어가 포함된 이미지는 배포할 수 없습니다. 다음 절차에 따라 배포용 이미지를 준비하십시오.

1. LineageOS를 `KTTV_DIST=true`로 빌드합니다.
2. 해당 빌드의 `ramdisk.img`와 순정 `board.bin`으로 내장 저장소용 커널을 빌드합니다.
3. `make_usb.py --dist`로 USB 폴더를 생성하고(이때 순정 BL31과 `board.bin`을 이미지에서 제거합니다) `check_dist.py`로 검사합니다.
4. 릴리스 파일을 생성합니다.

```sh
python3 pack.py --tag <버전> <배포용 USB 폴더> <출력 폴더>
```

출력 폴더의 모든 파일을 같은 이름의 태그(예: `1.0.0`)로 만든 릴리스에 게시합니다. 최신 릴리스로 지정한 버전이 USB 만들기 프로그램의 기본값이 됩니다. 디버그 버전은 `KTTV_VARIANT=userdebug`로 빌드하여 `<버전>-debug` 태그로 만듭니다. TabletOS는 `KTTV_DEVICE=ct1105_bw_tab`과 `KTTV_EDITION=tablet`(커널)으로 빌드하여 `<버전>-tablet`, `<버전>-tablet-debug` 태그로 만듭니다. 이 세 가지는 최신 릴리스가 되지 않도록 pre-release로 게시합니다. 로그인하지 않고 내려받을 수 있는 저장소여야 합니다. 게시하기 전에 확인하려면 `--base file://<출력 폴더>`로 생성한 후 `sh <출력 폴더>/KttvUsb.sh`를 실행하십시오.
