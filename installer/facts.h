/* SPDX-License-Identifier: GPL-2.0 */
/*
 * 지원하는 기기의 기준값. CT1105_BW, 펌웨어 1.0.2160, 슬롯 2.
 * 전부 순정 백업(ct1105-bw-root-backup)에서 계산했다. 다른 펌웨어를 지원하려면 그 기기의 값을 확인하고 여기에 더한다.
 * app/build.sh가 같은 값을 앱에 넣는다(이 파일을 읽는다). 이름과 형식을 바꾸면 그쪽도 고친다.
 */
#define FACT_MODEL "CT1105_BW"
#define FACT_FIRMWARE "1.0.2160"
/* p1(bootargs1) 앞 128 KiB. SPI NOR 0x200000의 정품 사본과 같은 내용이다 */
#define FACT_P1_HEAD "63c8b7c898b9f8bd78b631deb2389dd1c6f8e94e75ebb958e537af9a5a5e1a39"
/* p2(bootargs2) 앞 64 KiB: 순정 환경변수, 그 뒤 64 KiB: 서명 블록 */
#define FACT_ENV_STOCK "f07009aa001ea159ecf4a72cca697824a27e067d8d87728928295ed24f45f525"
#define FACT_P2_SIG "c18c500b36b3b6e1d02ceb8007f6eabc599b2e5946f5e1950282a9cbe541cf54"
/* 우리 환경변수. 2026-12-21에 실기에 넣어 부팅을 확인한 것과 바이트까지 같다 */
#define FACT_ENV_OURS "8bc45eae4ada05877d39143a0f62f8d0282a8acd4bf88a370c183e1327d75d22"
/* 부트로더가 서명을 검사하는 이미지. 서명 헤더에 적힌 길이까지만 본다 */
#define FACT_P13_BYTES 4849664
#define FACT_P13 "37674fe9445b4507029414a5074dce321e4e048456fe7f3d23cbb5471ab54e43"
#define FACT_P18_BYTES 9076736
#define FACT_P18 "7abd2f79772cd5a0a16a318bd7e8044f706b7f162cf189f93d20d05ef629a5d2"
/* 부트로더 (SPI NOR 앞 0x49200바이트) */
#define FACT_FASTBOOT_BYTES 299520
#define FACT_FASTBOOT "67809ec6734468a7b3c0b0e6c76809dbe88f7ceab3f6a4d8f20d545bb91ccd6e"
/* p18 안의 순정 BL31. 배포용 이미지는 이 자리를 비워 두고 앱이 채운다 */
#define FACT_BL31_BYTES 36904
#define FACT_BL31 "b79b41a2ebc1a3e1ff460da3dff688bbd1e9d4a1aa54d73cba4f90b87cb4c99d"
/* 우리 부트 이미지에서 BL31이 놓이는 자리: Android 헤더 0x4000 + FIP 136 */
#define FACT_BL31_OFFSET 16520
/* 순정 p18에서 BL31이 놓인 자리 */
#define FACT_P18_BL31_OFFSET 24712
/* 이 기기의 Wi-Fi 보정값. 순정 /system/lib/firmware/fakeboar.bin이고 배포용 kernel.img에는 비어 있다. 채우는 자리는 manifest.txt에 있다 */
#define FACT_BOARD_BYTES 8124
#define FACT_BOARD "859b59c501fae66eb8d904b5d68e19d8c4d87970a87919daddd17e58ce615b44"
/* 순정 p19에서 그 파일이 놓인 자리 (기기 두 대에서 같음) */
#define FACT_P19_BOARD_OFFSET 108687360
