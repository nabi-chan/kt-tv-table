package net.quber.afactorymode;

/**
 * ktt(dasjjl-svg/KT_TABLE_TV, MIT)의 native/spi_identity.c가 내보내는 JNI 함수에 이름을 맞춘 선언이다.
 * SPI NOR 4 MiB를 두 번 읽어 서로 같은지 확인한 뒤 돌려준다. 플래시에는 쓰지 않는다.
 * 돌려주는 값은 [보고서 글, 내용]이고, 실패하면 내용은 빈 배열이다.
 */
public final class SpiBackupProbe {
    private SpiBackupProbe() { }

    private static native byte[][] runBackup();

    static byte[][] run(String library) {
        System.load(library);
        return runBackup();
    }
}
