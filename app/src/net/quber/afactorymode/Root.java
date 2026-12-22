package net.quber.afactorymode;

import android.os.Build;
import android.os.IBinder;
import android.os.Parcel;

import java.io.ByteArrayOutputStream;
import java.io.File;

/**
 * 제조사 서비스 HiSysManager의 38번(setProperty)으로 root 프로세스(Worker)를 띄운다.
 *
 * 38번은 CT1105_BW 펌웨어 1.0.2160의 libhisysmanagerservice.so(아래 크기와 해시)에서 확인한 값이다. 다른 펌웨어에서는
 * 같은 번호가 되돌릴 수 없는 기능일 수 있다. 그래서 모델, 라이브러리, 인터페이스가 모두 같을 때만 호출한다.
 * 배경: docs/steps/04, 05
 */
final class Root {
    private static final String LIBRARY = "/system/lib/libhisysmanagerservice.so";
    private static final long LIBRARY_SIZE = 103672;
    private static final String LIBRARY_SHA256 = "cc2ee2574b96f8903067734c82951329e3654f14dce734a669343ef25a358f6e";
    private static final String DESCRIPTOR = "android.os.HiSysManagerService";
    private static final int SET_PROPERTY = 38;
    /** 서비스가 쓰는 버퍼는 1024바이트다. 넘치면 서비스가 죽으므로 여유를 두고 막는다. */
    private static final int MAX_COMMAND = 700;

    private Root() { }

    /** 지원하지 않는 기기면 이유를, 띄웠으면 null을 돌려준다. */
    static String start(String apk, String mode, String usb, String library, String output) throws Exception {
        if (!Facts.MODEL.equals(Build.MODEL)) return "모델이 " + Build.MODEL + "예요. " + Facts.MODEL + "만 지원해요.";
        File file = new File(LIBRARY);
        if (file.length() != LIBRARY_SIZE || !LIBRARY_SHA256.equals(Worker.sha256(file, 0, LIBRARY_SIZE))) {
            return "지원하지 않는 펌웨어예요. " + Facts.FIRMWARE + "만 지원해요.";
        }
        // 셸 문자열에 그대로 들어가므로 형식을 검사한 값만 넣는다.
        if (!apk.matches("/data/app/net\\.quber\\.afactorymode-[0-9]+/base\\.apk") || !mode.matches("check|arm|reboot")
                || !usb.matches("/mnt/[A-Za-z0-9_/-]{1,40}")
                || !library.matches("/data/app/net\\.quber\\.afactorymode-[0-9]+/lib/arm/libhome_panel_spi\\.so")
                || !output.matches("/data/(data|user/0)/net\\.quber\\.afactorymode/files/[a-z]+\\.txt")) {
            return "앱이 예상과 다른 자리에 설치됐어요. (" + apk + ", " + usb + ")";
        }
        Class<?> manager = Class.forName("android.os.ServiceManager");
        IBinder binder = (IBinder) manager.getMethod("checkService", String.class).invoke(null, "HiSysManager");
        if (binder == null || !DESCRIPTOR.equals(binder.getInterfaceDescriptor())) return "제조사 서비스가 예상과 달라요.";
        String value = "\"$(CLASSPATH=" + apk + " /system/bin/app_process32 /system/bin net.quber.afactorymode.Worker "
            + mode + " " + usb + " " + library + " " + output + " >/dev/null 2>&1 & echo started)\"";
        transact(binder, "debug.kttv.run", value);
        return null;
    }

    private static void transact(IBinder binder, String key, String value) throws Exception {
        if (("setprop " + key + " " + value).getBytes("UTF-8").length > MAX_COMMAND) throw new IllegalArgumentException("command_too_long");
        byte[] payload = pair(key, value);
        Parcel data = Parcel.obtain(), strings = Parcel.obtain(), reply = Parcel.obtain();
        try {
            data.writeInterfaceToken(DESCRIPTOR);
            strings.unmarshall(payload, 0, payload.length);
            data.appendFrom(strings, 0, payload.length);
            if (!binder.transact(SET_PROPERTY, data, reply, 0)) throw new IllegalStateException("transaction_rejected");
        } finally {
            reply.recycle();
            strings.recycle();
            data.recycle();
        }
    }

    /** Parcel의 String8 형식: 길이(int32), 바이트, NUL, 4바이트 경계까지 0 채움. */
    private static byte[] pair(String key, String value) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (String text : new String[] {key, value}) {
            byte[] bytes = text.getBytes("UTF-8");
            for (int shift = 0; shift < 32; shift += 8) out.write((bytes.length >>> shift) & 255);
            out.write(bytes, 0, bytes.length);
            out.write(0);
            for (int pad = (4 - ((bytes.length + 1) & 3)) & 3; pad > 0; pad--) out.write(0);
        }
        return out.toByteArray();
    }
}
