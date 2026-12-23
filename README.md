# USB 설치 툴

USB 메모리 하나로 KT 기가지니 테이블TV `CT1105_BW`(펌웨어 1.0.2160)에 LineageOS를 설치한다. PC, adb, 분해가 필요 없다. 업데이트와 순정 복원도 같은 USB로 한다.

> 실기에서 업데이트(첫 기기), 순정 백업과 처음부터 설치(두 번째 기기)를 확인했다. 순정 복원은 QEMU로만 했다. 진행 기록은 kt-table-tv 저장소의 `docs/steps/39_USB-설치-툴.md`에 있다.

## 사용법

준비물: 16 GB 이상의 USB 메모리(MBR, 첫 파티션 FAT32), 단단히 꽂힌 전원.

1. `make_usb.py`가 만든 폴더의 내용을 USB 최상위에 복사한다.
2. 순정 OS가 켜진 기기에 꽂는다. 확인 앱이 저절로 뜬다. 확인하는 동안에는 기기에 쓰지 않는다.
3. "계속"을 누르고 한 번 더 확인하면 부팅 설정을 바꾸고 다시 시작한다. **이 순간의 정전이 가장 위험하다.**
4. 설치 화면에서 "설치"를 누른다. 순정을 USB에 백업한 다음 설치한다.
5. 끝나면 USB를 뺀다. 빼면 다시 시작한다.

- 설치하다가 전원이 나가면 USB를 꽂은 채 다시 켠다. 멈춘 곳부터 이어서 한다.
- 업데이트하거나 순정으로 되돌리려면 USB를 꽂고 켠다. 메뉴가 나온다.
- 순정 기기에서는 그 기기의 백업이 USB에 없으면 메뉴에 "순정 복원" 대신 "순정 백업"이 나온다. 설치하지 않고 순정을 USB에 백업만 한다. "설치"를 눌러도 백업이 없으면 먼저 백업한다. LineageOS를 설치한 뒤에는 순정이 남아 있지 않아 백업할 수 없다.
- 터치가 안 되면 리모컨(적외선)의 방향키로 버튼을 고르고 확인을 누른다. 본체의 음량·전원 버튼으로도 된다.
- **USB의 `kttv/backup/`을 PC에 따로 보관한다.** 순정으로 돌아가는 유일한 사본이고, 그 기기의 고유값이 들어 있어 남에게 주면 안 된다.

## kt-table-tv 저장소와의 관계

기기 조사, 커널, LineageOS 빌드를 하는 `kt-table-tv` 저장소에서 설치 툴만 뽑았다(2026-12-23). 앱(SPI 읽기 코드는 ktt 저장소의 것을 쓴다), 설치 프로그램, USB 만들기 창은 여기서 만든다. 다음은 `kt-table-tv`가 있어야 한다. 옆 폴더(`../kt-table-tv`)에 두거나 `KT_TABLE_TV`로 위치를 준다.

- 설치 커널과 내장 저장소용 커널: `tools/kernel/build.sh`
- QEMU 시험의 디스크 만들기(`test/disk.py`): `tools/probe-app`, `tools/emmc-install`의 스크립트

코드 주석의 `docs/...`와 `tools/...`도 그 저장소의 경로다.

## 구성

| 폴더·파일 | 내용 |
|---|---|
| `app/` | 첫 단계 앱. 순정 OS가 USB의 `SmartFactory.apk`를 실행한다. 모델, 펌웨어, 슬롯, SPI 사본, 서명된 커널을 확인하고 p2에 부트 환경변수를 한 번 쓴다 |
| `installer/` | 둘째 단계. 설치용 커널의 유일한 프로세스(PID 1). 화면·터치·백업·설치·복원. `facts.h`에 기준 해시가 모여 있다 |
| `make_usb.py` | USB 폴더를 만든다. `--dist`면 커널 안의 제조사 BL31을 비우고, 앱이 설치하는 기기에서 꺼내 채운다 |
| `check_dist.py` | 배포하면 안 되는 것이 들었는지 본다 |
| `convert_backup.py` | 전에 `dd`로 뜬 순정 백업을 이 툴의 백업 형식으로 바꾼다 |
| `export-tools/` | USB 만들기 창(macOS, Windows). [README](export-tools/README.md) |
| `test/` | 시험. 아래 참고 |

쓰는 파티션은 p2, p6(로고가 있을 때), p8, p10, p19~p21뿐이다. SPI NOR에는 직접 쓰지 않는다. 부트로더가 p2의 환경변수를 스스로 옮긴다. 모든 쓰기는 비교 → 쓰기 → 다시 읽어 비교 순서다. 커널(p8)을 맨 끝에 쓰므로, 끝나기 전에는 USB의 설치 커널로만 부팅한다.

## 만들기

```sh
# 1. 앱 (macOS)
JAVA_HOME=/opt/homebrew/opt/openjdk@25 app/build.sh <앱 폴더>
# 2. 설치 프로그램과 설치 커널 (arm64 Linux)
installer/build.sh <프로그램 폴더>
INSTALLER_OUT=<프로그램 폴더> OUT=<커널 폴더> $KT_TABLE_TV/tools/kernel/build.sh installer
# 3. USB 폴더
make_usb.py --apk <앱 폴더>/SmartFactory.apk --boot <커널 폴더>/kttvboot.img \
  --kernel <내장 저장소용 kttvboot.img> --system <system.img> --version <번호> [--logo <p6 이미지>] [--dist] <출력 폴더>
```

화면 문구를 바꾸면 `installer/gen_font.py`로 `font.bin`을 다시 만든다(쓰는 글자만 들어 있다. Noto Sans KR, OFL 1.1).

## 배포용

개인용 이미지에는 배포할 수 없는 것이 들어 있다. 배포하려면 셋 다 해야 한다.

1. LineageOS를 `KTTV_DIST=true`로 빌드한다. GApps, Widevine, KT 부팅 화면, 순정 펌웨어(Wi-Fi `board.bin`, 블루투스)가 빠지고 펌웨어는 linux-firmware 것을 쓴다.
2. 내장 저장소용 커널을 그 빌드의 `ramdisk.img`와 `FW=<linux-firmware 폴더>`로 빌드한다. 평소 커널의 ramdisk에는 순정 `board.bin`이 들어 있다.
3. `make_usb.py --dist`로 묶고 `check_dist.py`를 통과시킨다.

공개할 때 같이 갖춰야 하는 것: HeliBoard와 AirPlay 앱(GPLv3), 커널과 `mke2fs`(GPLv2)의 소스와 패치, linux-firmware의 라이선스 파일.

## 시험

| 시험 | 도는 곳 | 내용 |
|---|---|---|
| `worker_test.py` | macOS | 앱의 확인·쓰기 코드를 순정 백업 사본으로 22가지 경우에 돌린다 |
| `spi_test.c` | macOS | 확인 앱의 SPI 읽기를 가짜 제어기로 돌려, 전원을 켠 뒤 여러 번 읽어도 되는지 본다 |
| `sha256_test.py` | arm64 Linux | SHA-256을 `hashlib`과 비교한다 |
| `qemu_cases.sh` | arm64 Linux | 설치 커널을 QEMU로 띄워 화면을 누른다. 커널은 `KTTV_QEMU=1`로 따로 빌드한다. 한 경우에 수십 분 걸리는 것이 있다(QEMU의 SD 카드가 느리다) |
