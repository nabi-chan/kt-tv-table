package net.quber.afactorymode;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.FileReader;
import java.io.RandomAccessFile;
import java.math.BigInteger;
import java.nio.channels.FileLock;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.zip.CRC32;

/**
 * root로 도는 프로세스. app_process로 직접 띄운다(앱 프로세스가 아니다).
 *   Worker <check|arm|reboot> <USB 폴더> <SPI 라이브러리> <결과 파일>
 *
 * check  기기와 USB가 설치 조건에 맞는지 본다. 기기 저장소에는 쓰지 않는다. USB에 kttv/report.txt와 SPI NOR 사본을 남긴다.
 *        조건에 맞지 않으면 원인을 볼 수 있게 kttv/diag/<기기 번호>/에 부팅에 쓰는 영역의 사본을 남긴다.
 * arm    같은 확인을 다시 한 뒤 부트 환경변수를 바꾸고 재부팅한다. 다음 부팅부터 부트로더가 USB의 설치 커널을 먼저 찾는다.
 *        쓰는 곳은 eMMC p2의 앞 64 KiB와 p10(misc)의 앞 64바이트뿐이다. SPI NOR에는 부트로더가 스스로 옮긴다.
 * reboot 이미 바뀌어 있을 때 재부팅만 한다.
 *
 * 결과 파일의 줄: "OK 글", "BAD 글", "RUN 글"(진행 중), 마지막 줄은 "END ready|active|armed|bad|reboot".
 * 배경: docs/steps/13, 14, 15, 35
 */
public final class Worker {
    // 호스트 시험에서만 시스템 속성으로 바꾼다. 기기에서는 속성이 없어 기본값을 쓴다.
    private static final String PART = System.getProperty("kttv.test.part", "/dev/block/mmcblk0p");
    private static final String CMDLINE = System.getProperty("kttv.test.cmdline", "/proc/cmdline");
    private static final String SPI_FILE = System.getProperty("kttv.test.spi");
    private static final String TEST_FIRMWARE = System.getProperty("kttv.test.firmware");
    /** 순정의 Wi-Fi 보정값 */
    private static final String BOARD = System.getProperty("kttv.test.board", "/system/lib/firmware/fakeboar.bin");
    private static final int ENV = 0x10000, HEAD = 0x20000, BCB = 0x1800;
    private static final long MIB = 1 << 20;
    /** 데이터 영역(순정 p22)의 최소 크기. installer.c의 check_device와 같다. */
    private static final long DATA_MIN = 2048 * MIB;
    /** 순정 백업(eMMC 전체)에 드는 USB 공간의 여유분 */
    private static final long USB_SPARE = 64 * MIB;

    private static final String STOCK_MTD = "mtdparts=hi_sfc:1M(fastboot),1M(bootargs) ";
    private static final String OUR_MTD = "mtdparts=hi_sfc:1M(fastboot),1M(spare),1M(bootargs) ";
    private static final String TEE = "mmc read 0 0x7E700000 0xE6800 0x5000;bootm 0x7E700000;";
    private static final String STOCK_KERNEL = "mmc read 0 0x1FFBFC0 0x2C6800 0x5000; bootm 0x1FFBFC0";
    /** 실기에서 확인한 부팅 명령. tools/emmc-install/make_emmc_env.py가 만드는 것과 같다(해시로 확인한다). */
    private static final String OUR_CMD = TEE
        + "mw.l 0x1FFBFC0 0 0x2000;setenv filesize;"
        + "usb start;fatload usb 0:1 0x1FFBFC0 kttvboot.img;usb start;fatload usb 0:1 0x1FFBFC0 kttvboot.img;"
        + "usb stop;setenv bootargs $(bootargs) kttv_fs=$(filesize);bootm 0x1FFBFC0;"
        + "mmc read 0 0x1FFBFC0 0x1E000 0x4000;mmc read 0 0x27FBFC0 0x22000 0x4000;"
        + "mmc read 0 0x2FFBFC0 0x26000 0x4000;mmc read 0 0x37FBFC0 0x2A000 0x4000;bootm 0x1FFBFC0;"
        + STOCK_KERNEL;

    private static File output;
    private static final StringBuilder lines = new StringBuilder();
    private static boolean good = true;

    /** 조건이 맞지 않아 멈춘다. 이때까지 쓴 것이 없거나 되돌린 상태다. */
    private static final class Stop extends Exception {
        Stop(String text) { super(text); }
    }

    public static void main(String[] args) {
        output = new File(args[3]);
        String end = "bad";
        try {
            String mode = args[0];
            File usb = new File(args[1]);
            if (mode.equals("reboot")) end = "reboot";
            else {
                alone();
                end = run(mode.equals("arm"), usb, args[2]);
            }
        } catch (Stop stop) {
            line("BAD " + stop.getMessage());
        } catch (Throwable error) {
            line("BAD 확인하다가 오류가 났어요. " + error);
        }
        try {
            writable(new File(args[1]));
            save(new File(args[1], "kttv/report.txt"), lines.toString().getBytes("UTF-8"));
            sync();     // 바로 USB를 빼도 남아 있게 한다
        } catch (Throwable error) {
            line("BAD USB에 결과를 저장하지 못했어요. " + error);
        }
        if (remounted && !end.equals("armed")) mount("ro", new File(args[1]));
        line("END " + end);
        if (end.equals("armed") || end.equals("reboot")) reboot();
    }

    private static String run(boolean arm, File usb, String library) throws Exception {
        // ---- 기기 ----
        String firmware = TEST_FIRMWARE != null ? TEST_FIRMWARE : property("ro.mainsoftware.ver");
        must(Facts.FIRMWARE.equals(firmware), "펌웨어 " + firmware, "펌웨어가 " + firmware + "예요. " + Facts.FIRMWARE + "만 지원해요.");
        String cmdline = first(CMDLINE);
        must(cmdline.contains("bootid=2"), "부팅 슬롯 2", "부팅 슬롯이 달라요. 슬롯 2로 부팅한 기기만 지원해요.");
        must(length(22) >= DATA_MIN, "내장 저장소 용량", "내장 저장소가 작아요.");

        byte[] p1 = read(PART + "1", 0, HEAD), p2 = read(PART + "2", 0, HEAD), misc = read(PART + "10", 0, BCB);
        String p2Env = sha256(Arrays.copyOf(p2, ENV));
        boolean stockEnv = p2Env.equals(Facts.ENV_STOCK), ourEnv = p2Env.equals(Facts.ENV_OURS);
        must(sha256(p1).equals(Facts.P1_HEAD) && sha256(Arrays.copyOfRange(p2, ENV, HEAD)).equals(Facts.P2_SIG) && (stockEnv || ourEnv),
            "부팅 설정", "부팅 설정이 예상과 달라요.");
        must(zero(misc), "대기 중인 부팅 명령 없음", "다른 부팅 명령이 걸려 있어요. 전원을 껐다 켠 뒤 다시 해 보세요.");
        must(ourEnv || zero(read(PART + "8", 0, HEAD)), "커널을 넣을 자리", "커널을 넣을 자리가 비어 있지 않아요.");
        line("RUN 서명된 이미지를 확인하고 있어요");
        must(sha256(new File(PART + "13"), 0, Facts.P13_BYTES).equals(Facts.P13)
            && sha256(new File(PART + "18"), 0, Facts.P18_BYTES).equals(Facts.P18), "서명된 이미지", "펌웨어 내용이 예상과 달라요.");
        byte[] board = new File(BOARD).length() == Facts.BOARD_BYTES ? read(BOARD, 0, Facts.BOARD_BYTES) : new byte[0];
        must(sha256(board).equals(Facts.BOARD), "Wi-Fi 설정 파일", "펌웨어의 Wi-Fi 설정 파일이 예상과 달라요.");
        String id = id();

        // ---- SPI NOR. 정품 부팅 설정 사본이 있어야 서명 검사를 통과한다. 없으면 바꾼 설정으로 부팅되지 않는다. ----
        line("RUN 부트로더를 확인하고 있어요. 몇 분 걸려요");
        byte[] spi = spi(library);
        String spiEnv = sha256(Arrays.copyOfRange(spi, 0x100000, 0x100000 + ENV));
        must(sha256(Arrays.copyOf(spi, Facts.FASTBOOT_BYTES)).equals(Facts.FASTBOOT), "부트로더", "부트로더 버전이 달라요.");
        byte[] copy = Arrays.copyOfRange(spi, 0x200000, 0x200000 + HEAD);
        String signed = sha256(copy).equals(Facts.P1_HEAD) ? null : unsigned(spi, copy, p2);
        must(signed == null, "정품 부팅 설정 사본",
            blank(copy) ? "부트로더 쪽에 정품 부팅 설정 사본이 없어요. 비어 있어요."
                : "부트로더 쪽의 정품 부팅 설정 사본을 쓸 수 없어요. " + signed + " " + describe(copy));
        must(spiEnv.equals(Facts.ENV_STOCK) || spiEnv.equals(Facts.ENV_OURS), "지금 쓰는 부팅 설정", "지금 쓰는 부팅 설정이 예상과 달라요.");

        // ---- USB ----
        File kttv = new File(usb, "kttv");
        File boot = new File(usb, "kttvboot.img"), kernel = new File(kttv, "kernel.img"), system = new File(kttv, "system.img");
        long[] sizes = {manifestSize(kttv, "kttvboot.img"), manifestSize(kttv, "kernel.img"), manifestSize(kttv, "system.img")};
        must(sizes[0] > 0 && boot.length() == sizes[0] && kernel.length() == sizes[1] && system.length() == sizes[2],
            "USB의 설치 파일", "USB의 설치 파일이 빠졌거나 크기가 달라요. USB를 다시 만들어 주세요.");
        File backup = new File(kttv, "backup/" + id);
        if (!new File(backup, "backup.txt").isFile()) {
            long need = 0, have = usb.getUsableSpace() + stored(backup);
            for (int n = 1; n <= 22; n++) need += length(n);
            must(have >= need + USB_SPARE, "USB의 남은 공간",
                "USB의 남은 공간이 부족해요. 순정 백업에 " + (need >> 20) + " MB가 필요해요. 16 GB 이상의 USB를 쓰세요.");
        }
        if (!writable(usb)) throw new Stop("USB에 쓸 수 없어요. 쓰기 잠금을 확인하세요.");
        if (!good) {
            diagnose(new File(kttv, "diag/" + id), spi, cmdline, firmware);
            return "bad";
        }
        backup.mkdirs();
        File spiCopy = new File(backup, "spi-nor.bin");
        if (!spiCopy.isFile() && spiEnv.equals(Facts.ENV_STOCK)) save(spiCopy, spi);

        boolean active = ourEnv && spiEnv.equals(Facts.ENV_OURS);
        if (!arm) {
            if (active) line("OK " + usbHint(cmdline));
            return active ? "active" : "ready";
        }

        // ---- 여기부터 쓴다. USB 먼저, 그다음 기기 ----
        line("RUN USB의 커널을 확인하고 있어요");
        byte[] bl31 = read(PART + "18", Facts.P18_BL31_OFFSET, (int) Facts.BL31_BYTES);
        if (!sha256(bl31).equals(Facts.BL31)) throw new Stop("펌웨어 내용이 예상과 달라요.");
        for (File image : new File[] {boot, kernel}) {
            fill(image, Facts.BL31_OFFSET, bl31);
            // 자리는 이미지마다 달라서 make_usb.py가 manifest.txt에 적어 둔다. 줄이 없으면 채울 것이 없는 이미지다.
            long at = manifestSize(kttv, image.getName() + ":board.bin");
            if (at > 0) fill(image, at, board);
            if (!sha256(image, 0, image.length()).equals(manifestSha(kttv, image.getName()))) {
                throw new Stop("USB의 " + image.getName() + "이 손상됐어요. USB를 다시 만들어 주세요.");
            }
        }
        // 다 쓴 작업 표시가 남아 있으면 설치 프로그램이 그 작업을 이어서 해 버린다.
        File job = new File(kttv, "job.txt");
        if (job.exists() && !job.delete()) throw new Stop("USB에 쓸 수 없어요. 쓰기 잠금을 확인하세요.");
        sync();
        if (active) return "armed";

        line("RUN 부팅 설정을 바꾸고 있어요. 전원을 뽑지 마세요");
        if (stockEnv) {
            byte[] ours = environment(Arrays.copyOf(p2, ENV));
            write(PART + "2", ours);
            byte[] after = read(PART + "2", 0, HEAD);
            if (!Arrays.equals(Arrays.copyOf(after, ENV), ours) || !Arrays.equals(Arrays.copyOfRange(after, ENV, HEAD), Arrays.copyOfRange(p2, ENV, HEAD))) {
                write(PART + "2", Arrays.copyOf(p2, ENV));
                throw new Stop("쓴 내용을 다시 읽었더니 달라요. 원래대로 되돌렸어요. 되돌린 내용 일치: " + Arrays.equals(read(PART + "2", 0, HEAD), p2));
            }
        }
        byte[] command = new byte[64];
        System.arraycopy("boot-kernel".getBytes("US-ASCII"), 0, command, 0, 11);
        System.arraycopy("install-success-2".getBytes("US-ASCII"), 0, command, 32, 17);
        write(PART + "10", command);
        byte[] expected = Arrays.copyOf(command, BCB);
        if (!Arrays.equals(read(PART + "10", 0, BCB), expected)) {
            write(PART + "10", new byte[64]);
            throw new Stop("쓴 내용을 다시 읽었더니 달라요. 부팅에는 아직 쓰이지 않아요. 다시 시도해 주세요.");
        }
        line("OK 부팅 설정을 바꿨어요");
        return "armed";
    }

    /** 순정 환경변수에서 bootargs의 파티션 표와 bootcmd만 바꾼다. 결과가 실기에서 확인한 것과 같은지 해시로 본다. */
    static byte[] environment(byte[] stock) throws Exception {
        int end = 4;
        while (stock[end] != 0 || stock[end + 1] != 0) end++;
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (String entry : new String(stock, 4, end - 4, "ISO-8859-1").split("\0")) {
            if (entry.equals("bootcmd=" + TEE + STOCK_KERNEL)) entry = "bootcmd=" + OUR_CMD;
            else if (entry.startsWith("bootargs=")) entry = entry.replace(STOCK_MTD, OUR_MTD) + " kttv_env=2";
            out.write(entry.getBytes("ISO-8859-1"));
            out.write(0);
        }
        byte[] image = new byte[ENV];
        System.arraycopy(out.toByteArray(), 0, image, 4, out.size());
        CRC32 crc = new CRC32();
        crc.update(image, 4, ENV - 4);
        for (int i = 0; i < 4; i++) image[i] = (byte) (crc.getValue() >>> 8 * i);
        if (!sha256(image).equals(Facts.ENV_OURS)) throw new Stop("새 부팅 설정을 만들지 못했어요.");
        return image;
    }

    /** 배포용 커널 이미지는 제조사 파일의 자리가 0으로 비어 있다. 이 기기의 순정에서 꺼낸 것으로 채운다. */
    private static void fill(File image, long at, byte[] data) throws Exception {
        byte[] now = read(image.getPath(), at, data.length);
        if (!zero(now)) return;
        RandomAccessFile file = new RandomAccessFile(image, "rw");
        try {
            file.seek(at);
            file.write(data);
            file.getFD().sync();
        } finally {
            file.close();
        }
    }

    /** 바꾼 설정으로 순정이 떴다는 것은 부트로더가 USB의 커널을 못 읽었다는 뜻이다. 읽은 크기가 kttv_fs에 남는다. */
    private static String usbHint(String cmdline) {
        if (cmdline.matches(".*kttv_fs=( .*|$)")) return "설치 준비는 끝났는데 부트로더가 USB를 읽지 못했어요. 다른 USB 단자나 다른 USB 메모리를 써 보세요.";
        return "설치 준비가 끝나 있어요. 다시 시작하면 설치 화면이 나와요.";
    }

    /** 기기 번호. p3 맨 앞의 MAC 주소를 해시한 값이다. installer.c의 device_id와 같아야 한다. */
    private static String id() throws Exception {
        String mac = new String(read(PART + "3", 0, 17), "ISO-8859-1");
        if (!mac.matches("([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")) throw new Stop("기기 정보를 읽을 수 없어요.");
        return sha256(mac.toLowerCase(java.util.Locale.US).getBytes("US-ASCII")).substring(0, 12);
    }

    /** 앱이 이 글을 보고 다시 해 본다. 읽기는 쓰기보다 먼저라서 다시 해도 된다. */
    static final String UNREAD = "부트로더를 읽지 못했어요.";
    private static FileLock lock;

    /**
     * 한 번에 하나만 돈다. USB를 다시 꽂으면 순정이 앱을 또 띄우는데, 앞의 root 프로세스는 앱과 함께 끝나지 않는다.
     * 둘이 같이 SPI 제어기를 쓰면 읽기가 실패한다. 잠금은 프로세스가 끝나면 저절로 풀린다.
     */
    private static void alone() throws Exception {
        RandomAccessFile file = new RandomAccessFile(new File(output.getParentFile(), "worker.lock"), "rw");
        for (int tick = 0; tick < 1200; tick++) {
            lock = file.getChannel().tryLock();
            if (lock != null) return;
            if (tick == 0) line("RUN 앞에서 하던 확인이 끝나기를 기다리고 있어요");
            Thread.sleep(500);
        }
        throw new Stop("앞에서 하던 확인이 끝나지 않았어요. 전원을 껐다 켠 뒤 다시 해 보세요.");
    }

    private static byte[] spi(String library) throws Exception {
        if (SPI_FILE != null) return read(SPI_FILE, 0, 4 << 20);
        byte[][] reply = SpiBackupProbe.run(library);
        if (reply == null || reply[1].length != 4 << 20) {
            String why = "";
            if (reply != null) for (String row : new String(reply[0], "UTF-8").split("\n")) if (row.startsWith("reason=")) why = row.substring(7);
            throw new Stop(UNREAD + " 전원 어댑터를 뽑았다 다시 꽂고 해 보세요. (" + why + ")");
        }
        return reply[1];
    }

    /**
     * 부트로더와 같은 방법으로 환경변수의 서명을 확인한다. 맞으면 null, 아니면 이유.
     * 공개키는 부트로더 맨 앞 256바이트(e=3)다. 서명 블록은 0x10000에 있고 해시가 0x50, 서명이 0x74에 있다. 배경: docs/steps/11, 39
     * 서명 블록의 나머지는 이미 정품으로 확인한 이 기기의 p2 것과 같아야 한다. 0x174~0x383에는 서명한 파일의 이름과
     * 검사값이 있어 정품끼리도 다르다(p1과 p2).
     */
    private static String unsigned(byte[] spi, byte[] copy, byte[] p2) throws Exception {
        CRC32 crc = new CRC32();
        crc.update(copy, 4, ENV - 4);
        long stored = 0;
        for (int i = 3; i >= 0; i--) stored = stored << 8 | copy[i] & 255;
        if (crc.getValue() != stored) return "내용이 깨졌어요.";
        byte[] hash = MessageDigest.getInstance("SHA-256").digest(Arrays.copyOf(copy, ENV));
        if (!Arrays.equals(hash, Arrays.copyOfRange(copy, ENV + 0x50, ENV + 0x70))) return "해시가 달라요.";
        BigInteger key = new BigInteger(1, Arrays.copyOf(spi, 256));
        byte[] opened = new BigInteger(1, Arrays.copyOfRange(copy, ENV + 0x74, ENV + 0x174)).modPow(BigInteger.valueOf(3), key).toByteArray();
        byte[] want = new byte[255];        // 앞의 00은 BigInteger가 떼고 준다
        Arrays.fill(want, (byte) 0xff);
        want[0] = 1;
        want[203] = 0;
        byte[] kind = {0x30, 0x31, 0x30, 0x0d, 0x06, 0x09, 0x60, (byte) 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x01, 0x05, 0x00, 0x04, 0x20};
        System.arraycopy(kind, 0, want, 204, kind.length);
        System.arraycopy(hash, 0, want, 223, 32);
        if (!Arrays.equals(opened, want)) return "서명이 맞지 않아요.";
        for (int i = 0; i < ENV; i++) {
            boolean own = i >= 0x50 && i < 0x70 || i >= 0x74 && i < 0x384;
            if (!own && copy[ENV + i] != p2[ENV + i]) return String.format("서명 정보의 형식이 달라요 (%x).", i);
        }
        return null;
    }

    /** 환경변수 앞부분에서 슬롯 번호를 찾고 해시 앞자리를 붙인다. 화면 사진만으로도 무엇인지 알 수 있게 한다. */
    private static String describe(byte[] copy) throws Exception {
        String slot = "?";
        for (String entry : new String(copy, 4, ENV - 4, "ISO-8859-1").split("\0")) {
            if (entry.startsWith("bootid=") && entry.length() < 12) slot = entry.substring(7);
        }
        return "슬롯 " + slot + ", " + sha256(copy).substring(0, 12);
    }

    /** 순정은 USB를 읽기 전용으로 마운트한다(docs/steps/03). 쓰기로 바꾸고, 끝나면 되돌린다. */
    private static boolean remounted;

    private static boolean writable(File usb) throws Exception {
        if (probe(usb)) return true;
        mount("rw", usb);
        remounted = true;
        return probe(usb);
    }

    private static boolean probe(File usb) {
        File test = new File(usb, "kttv/write.tmp");
        try {
            new FileOutputStream(test).close();
            return true;
        } catch (Throwable error) {
            return false;
        } finally {
            test.delete();
        }
    }

    private static void mount(String how, File usb) {
        if (SPI_FILE != null) return;
        try {
            sync();
            String path = usb.getCanonicalPath();
            new ProcessBuilder("/system/bin/mount", "-o", "remount," + how, path).start().waitFor();
        } catch (Throwable ignored) { }
    }

    private static boolean blank(byte[] data) {
        for (byte value : data) if (value != data[0]) return false;
        return data[0] == 0 || data[0] == -1;
    }

    /** 왜 안 되는지 나중에 볼 수 있게 읽은 것을 USB에 남긴다. 기기 고유값이 들어 있을 수 있다. */
    private static void diagnose(File folder, byte[] spi, String cmdline, String firmware) throws Exception {
        line("RUN 원인을 볼 자료를 USB에 저장하고 있어요");
        folder.mkdirs();
        StringBuilder info = new StringBuilder("firmware " + firmware + "\ncmdline " + cmdline + "\n");
        for (int n = 1; n <= 22; n++) info.append("p").append(n).append(' ').append(length(n)).append('\n');
        for (int at = 0; at < spi.length; at += ENV) {
            byte[] block = Arrays.copyOfRange(spi, at, at + ENV);
            info.append(String.format("spi %06x ", at)).append(blank(block) ? "blank " + (block[0] & 255) : sha256(block)).append('\n');
        }
        save(new File(folder, "info.txt"), info.toString().getBytes("UTF-8"));
        save(new File(folder, "spi-nor.bin"), spi);
        for (int n : new int[] {1, 2}) save(new File(folder, "p0" + n + ".bin"), read(PART + n, 0, (int) Math.min(length(n), MIB)));
        save(new File(folder, "p10.bin"), read(PART + "10", 0, BCB));
        sync();
    }

    private static String[] manifest(File kttv, String name) throws Exception {
        BufferedReader reader = new BufferedReader(new FileReader(new File(kttv, "manifest.txt")));
        try {
            String line;
            while ((line = reader.readLine()) != null) {
                String[] part = line.trim().split(" ");
                if (part.length == 3 && part[2].equals(name)) return part;
            }
        } finally {
            reader.close();
        }
        return new String[] {"", "-1", name};
    }

    private static long manifestSize(File kttv, String name) throws Exception { return Long.parseLong(manifest(kttv, name)[1]); }
    private static String manifestSha(File kttv, String name) throws Exception { return manifest(kttv, name)[0]; }

    private static long stored(File folder) {
        long sum = 0;
        File[] files = folder.listFiles();
        if (files != null) for (File file : files) sum += file.length();
        return sum;
    }

    private static void must(boolean ok, String name, String why) throws Stop {
        if (!ok) good = false;
        line((ok ? "OK " + name : "BAD " + why));
    }

    private static void line(String text) {
        lines.append(text).append('\n');
        try {
            // 앱이 만들어 둔 파일에 덧붙인다. 주인이 앱이라서 앱이 읽을 수 있다.
            FileOutputStream stream = new FileOutputStream(output, true);
            stream.write((text + "\n").getBytes("UTF-8"));
            stream.close();
        } catch (Throwable ignored) { }
    }

    private static void save(File file, byte[] data) throws Exception {
        File fresh = new File(file.getPath() + ".new");
        FileOutputStream stream = new FileOutputStream(fresh);
        try {
            stream.write(data);
            stream.getFD().sync();
        } finally {
            stream.close();
        }
        file.delete();
        if (!fresh.renameTo(file)) throw new Stop("USB에 쓸 수 없어요. 쓰기 잠금을 확인하세요.");
    }

    private static byte[] read(String path, long offset, int length) throws Exception {
        RandomAccessFile file = new RandomAccessFile(path, "r");
        try {
            byte[] data = new byte[length];
            file.seek(offset);
            file.readFully(data);
            return data;
        } finally {
            file.close();
        }
    }

    /** 파티션 크기. 블록 장치는 File.length()가 0이라 sysfs에서 읽는다. */
    private static long length(int part) throws Exception {
        if (SPI_FILE != null) return new File(PART + part).length();
        return Long.parseLong(first("/sys/class/block/mmcblk0p" + part + "/size").trim()) * 512;
    }

    private static void write(String path, byte[] data) throws Exception {
        if (!path.equals(PART + "2") && !path.equals(PART + "10")) throw new IllegalArgumentException("write target");
        if (data.length > ENV) throw new IllegalArgumentException("write range");
        RandomAccessFile file = new RandomAccessFile(path, "rw");
        try {
            file.write(data);
            file.getFD().sync();
        } finally {
            file.close();
        }
    }

    private static boolean zero(byte[] data) {
        for (byte value : data) if (value != 0) return false;
        return true;
    }

    private static String first(String path) throws Exception {
        BufferedReader reader = new BufferedReader(new FileReader(path));
        try {
            String line = reader.readLine();
            return line == null ? "" : line;
        } finally {
            reader.close();
        }
    }

    private static String property(String name) throws Exception {
        return (String) Class.forName("android.os.SystemProperties").getMethod("get", String.class).invoke(null, name);
    }

    static String sha256(File path, long offset, long length) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        RandomAccessFile file = new RandomAccessFile(path, "r");
        try {
            byte[] buffer = new byte[1 << 20];
            file.seek(offset);
            for (long left = length; left > 0; ) {
                int count = (int) Math.min(buffer.length, left);
                file.readFully(buffer, 0, count);
                digest.update(buffer, 0, count);
                left -= count;
            }
        } finally {
            file.close();
        }
        return hex(digest.digest());
    }

    private static String sha256(byte[] data) throws Exception { return hex(MessageDigest.getInstance("SHA-256").digest(data)); }

    private static String hex(byte[] data) {
        StringBuilder text = new StringBuilder();
        for (byte value : data) text.append(String.format("%02x", value & 0xff));
        return text.toString();
    }

    private static void sync() throws Exception {
        if (SPI_FILE == null) new ProcessBuilder("/system/bin/sync").start().waitFor();
    }

    private static void reboot() {
        if (SPI_FILE != null) return;
        try {
            Thread.sleep(3000);
            sync();
            new ProcessBuilder("/system/bin/reboot").start().waitFor();
        } catch (Throwable ignored) { }
    }
}
