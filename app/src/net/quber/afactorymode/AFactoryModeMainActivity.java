package net.quber.afactorymode;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Bundle;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;

/**
 * USB 설치의 첫 화면. 순정 OS가 USB의 SmartFactory.apk로 실행한다.
 *
 * 켜지면 기기가 설치 조건에 맞는지 확인만 한다(Worker check). 사용자가 버튼을 두 번 눌러야 부트 환경변수를 바꾸고
 * 재부팅한다(Worker arm). 스스로 재부팅하지 않는다: 순정 OS는 켜질 때마다 이 앱을 다시 실행하므로 자동으로 하면
 * 재부팅을 되풀이한다(docs/steps/12). 백업과 설치는 재부팅 뒤 USB의 설치 커널이 한다.
 */
public class AFactoryModeMainActivity extends Activity {
    private TextView title, body, list;
    private Button button;
    private int stage;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(0xff101418);
        root.setPadding(140, 90, 140, 70);
        title = label(root, 64, Color.WHITE);
        body = label(root, 38, 0xffc6ced6);
        body.setPadding(0, 24, 0, 24);
        ScrollView scroll = new ScrollView(this);
        list = new TextView(this);
        style(list, 32, 0xff9aa4ae);
        scroll.addView(list);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        button = new Button(this);
        style(button, 42, Color.WHITE);
        button.setGravity(Gravity.CENTER);
        button.setVisibility(View.GONE);
        root.addView(button, new LinearLayout.LayoutParams(760, 130));
        setContentView(root);
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        title.setText("설치할 수 있는지 확인하고 있어요");
        body.setText("몇 분 걸려요. USB와 전원을 그대로 두세요.\n확인하는 동안에는 기기의 내용을 바꾸지 않아요.");
        work("check");
    }

    private TextView label(LinearLayout root, int size, int color) {
        TextView view = new TextView(this);
        style(view, size, color);
        root.addView(view);
        return view;
    }

    private static void style(TextView view, int size, int color) {
        view.setTextSize(TypedValue.COMPLEX_UNIT_PX, size);
        view.setTextColor(color);
        view.setLineSpacing(0, 1.25f);
    }

    /** 터치와 리모컨(포커스 + OK) 둘 다로 누를 수 있다. */
    private void offer(String text, int color, final Runnable action) {
        StateListDrawable look = new StateListDrawable();
        look.addState(new int[] {android.R.attr.state_pressed}, shape(0xff5b6570, 0));
        look.addState(new int[] {android.R.attr.state_focused}, shape(color, 6));
        look.addState(new int[] {}, shape(color, 0));
        button.setBackground(look);
        button.setText(text);
        button.setVisibility(View.VISIBLE);
        button.setEnabled(true);
        button.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View view) {
                button.setEnabled(false);
                action.run();
            }
        });
        button.requestFocus();
    }

    private static GradientDrawable shape(int color, int border) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(16);
        if (border > 0) shape.setStroke(border, Color.WHITE);
        return shape;
    }

    private void work(final String mode) {
        final int mine = ++stage;
        new Thread(new Runnable() {
            @Override
            public void run() {
                String result;
                try {
                    result = perform(mode, mine);
                    // 부트로더 읽기는 가끔 실패한다. 아직 아무것도 쓰기 전이라 다시 해도 된다.
                    for (int again = 0; again < 2 && mine == stage && result.equals("bad") && unread; again++) {
                        Thread.sleep(5000);
                        result = perform(mode, mine);
                    }
                } catch (Throwable error) {
                    show("BAD 작업을 시작하지 못했어요. " + error);
                    result = "bad";
                }
                final String end = result;
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() { if (mine == stage) done(end); }
                });
            }
        }).start();
    }

    private volatile boolean unread;

    private String perform(String mode, int mine) throws Exception {
        unread = false;
        File usb = null;
        for (String candidate : new String[] {"/mnt/usb1", "/mnt/sda/sda1", "/mnt/usb2", "/mnt/sdb/sdb1"}) {
            if (new File(candidate, "kttv/manifest.txt").isFile()) {
                usb = new File(candidate);
                break;
            }
        }
        if (usb == null) {
            show("BAD USB에서 설치 파일을 찾지 못했어요. USB를 다시 만들어 주세요.");
            return "bad";
        }
        getFilesDir().mkdirs();
        File output = new File(getFilesDir(), mode + ".txt");
        new FileOutputStream(output).close();   // 비운다. 주인이 앱이어야 root가 덧붙인 내용을 앱이 읽을 수 있다.
        String refused = Root.start(getPackageCodePath(), mode, usb.getPath(),
            getApplicationInfo().nativeLibraryDir + "/libhome_panel_spi.so", output.getPath());
        if (refused != null) {
            show("BAD " + refused);
            return "bad";
        }
        String text = "";
        for (int tick = 0; tick < 2400 && mine == stage; tick++) {
            Thread.sleep(500);
            text = read(output);
            show(text);
            int end = text.lastIndexOf("END ");
            unread = text.contains("BAD " + Worker.UNREAD);
            if (end >= 0 && text.endsWith("\n")) return text.substring(end + 4).trim();
            if (tick == 60 && text.isEmpty()) {
                show("BAD 30초 동안 시작되지 않았어요.");
                return "bad";
            }
        }
        show(text + "BAD 시간이 너무 오래 걸려서 멈췄어요.");
        return "bad";
    }

    private static String read(File file) throws Exception {
        BufferedReader reader = new BufferedReader(new InputStreamReader(new FileInputStream(file), "UTF-8"));
        try {
            StringBuilder text = new StringBuilder();
            char[] buffer = new char[4096];
            int count;
            while ((count = reader.read(buffer)) > 0) text.append(buffer, 0, count);
            return text.toString();
        } finally {
            reader.close();
        }
    }

    /** Worker의 줄을 사람이 읽을 글로 바꾼다. 진행 중 표시는 마지막 것만 보인다. */
    private void show(String raw) {
        final StringBuilder text = new StringBuilder();
        String[] rows = raw.split("\n");
        for (int i = 0; i < rows.length; i++) {
            if (rows[i].startsWith("OK ")) text.append("✓  ").append(rows[i].substring(3)).append('\n');
            else if (rows[i].startsWith("BAD ")) text.append("✕  ").append(rows[i].substring(4)).append('\n');
            else if (rows[i].startsWith("RUN ") && i == rows.length - 1) text.append("…  ").append(rows[i].substring(4)).append('\n');
        }
        runOnUiThread(new Runnable() {
            @Override
            public void run() { list.setText(text); }
        });
    }

    private void done(String end) {
        if (end.equals("ready")) {
            title.setText("이 기기에 설치할 수 있어요");
            body.setText("계속하면 부팅 설정을 바꾸고 설치 화면으로 다시 시작해요.\n앱과 데이터는 설치 화면에서 한 번 더 확인한 뒤에 지워요.");
            offer("계속", 0xff3b82f6, new Runnable() {
                @Override
                public void run() { ask(); }
            });
        } else if (end.equals("active")) {
            title.setText("설치 화면으로 갈 수 있어요");
            body.setText("USB를 꽂은 채로 다시 시작하세요.");
            offer("다시 시작", 0xff3b82f6, new Runnable() {
                @Override
                public void run() {
                    body.setText("USB의 파일을 확인한 뒤 다시 시작해요.");
                    work("arm");
                }
            });
        } else if (end.equals("armed") || end.equals("reboot")) {
            title.setText("다시 시작하고 있어요");
            body.setText("전원과 USB를 뽑지 마세요. 잠시 뒤 설치 화면이 나와요.");
        } else {
            title.setText("설치할 수 없어요");
            body.setText("기기의 부팅 설정은 바뀌지 않았어요. 이 화면을 사진으로 남겨 주세요.");
        }
    }

    private void ask() {
        title.setText("부팅 설정을 바꿀까요?");
        body.setText("바꾸는 동안과 다시 켜지는 동안 전원이 끊기면 기기가 켜지지 않을 수 있어요.\n전원이 단단히 꽂혀 있는지 확인하세요. 그만두려면 USB를 빼세요.");
        // 같은 자리를 잇달아 눌러서 넘어가지 않게 잠깐 뒤에 버튼을 낸다.
        button.setVisibility(View.INVISIBLE);
        button.postDelayed(new Runnable() {
            @Override
            public void run() {
                offer("바꾸고 다시 시작", 0xffd93a3a, new Runnable() {
                    @Override
                    public void run() {
                        title.setText("부팅 설정을 바꾸고 있어요");
                        body.setText("전원과 USB를 뽑지 마세요. 끝나면 자동으로 다시 시작해요.");
                        list.setText("");
                        button.setVisibility(View.INVISIBLE);
                        work("arm");
                    }
                });
            }
        }, 1500);
    }
}
