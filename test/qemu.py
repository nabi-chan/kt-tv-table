#!/usr/bin/env python3
"""설치 커널을 QEMU에서 돌려 설치 과정을 시험한다. kttv-arm64(arm64 Linux)에서 실행한다. 기기가 필요 없다.

사용법: qemu.py <QEMU용 Image> <디스크 이미지> <USB 이미지> <결과 폴더> <동작>...
  디스크 이미지는 make_disk가, USB 이미지는 make_usb_image가 만든다 (qemu_cases.sh 참고).
동작:
  wait:<글>        설치 프로그램의 기록에 글이 나올 때까지 기다린다 (새로 나온 것만)
  tap:<x>,<y>      화면을 누른다 (1920x1080 좌표)
  key:<QEMU 키>    키를 누른다
  shot:<이름>      화면을 PNG로 남긴다
  unplug           USB를 뽑는다
  kill             전원을 끊는다 (QEMU를 바로 죽인다)
  reboot           재부팅을 기다린다 (-no-reboot이라 QEMU가 끝난다)
"""
import json
import pathlib
import socket
import subprocess
import sys
import time

image, disk, usb, out = sys.argv[1:5]
out = pathlib.Path(out)
out.mkdir(parents=True, exist_ok=True)
sock, log = out / 'qmp', out / 'serial.log'
sock.unlink(missing_ok=True)
vm = subprocess.Popen([
    'qemu-system-aarch64', '-M', 'virt,gic-version=3,virtualization=on', '-accel', 'tcg,thread=multi', '-cpu', 'cortex-a53', '-smp', '4', '-m', '2048',
    '-kernel', image, '-append', 'console=ttyAMA0 loglevel=7 printk.devkmsg=on rdinit=/init panic=0 stack_depot_disable=on',
    '-display', 'none', '-serial', 'file:%s' % log, '-no-reboot', '-qmp', 'unix:%s,server,nowait' % sock,
    '-device', 'virtio-gpu-pci,xres=1920,yres=1080', '-device', 'qemu-xhci,id=x', '-device', 'usb-tablet,bus=x.0',
    '-device', 'usb-kbd,bus=x.0', '-device', 'sdhci-pci', '-drive', 'if=none,id=emmc,format=raw,cache=unsafe,aio=io_uring,file=' + disk,
    '-device', 'sd-card,drive=emmc', '-drive', 'if=none,id=stick,format=raw,cache=unsafe,aio=io_uring,file=' + usb,
    '-device', 'usb-storage,bus=x.0,drive=stick,id=stick0,removable=on'])
for _ in range(100):
    if sock.exists():
        break
    time.sleep(0.1)
channel = socket.socket(socket.AF_UNIX)
channel.connect(str(sock))
stream = channel.makefile('rw')


def qmp(command, **arguments):
    stream.write(json.dumps({'execute': command, 'arguments': arguments}) + '\n')
    stream.flush()
    while True:
        reply = json.loads(stream.readline())
        if 'return' in reply:
            return reply['return']
        if 'error' in reply:
            raise SystemExit(reply)


json.loads(stream.readline())
qmp('qmp_capabilities')
seen = 0
start = time.time()
try:
    for action in sys.argv[5:]:
        verb, _, value = action.partition(':')
        if verb == 'wait':
            limit = time.time() + 3600
            while True:
                text = log.read_text(errors='replace')
                at = text.find(value, seen)
                if at >= 0:
                    seen = at + len(value)
                    break
                fail = text.find('kttv-install: FAIL', seen)
                if fail >= 0 and 'FAIL' not in value:
                    raise SystemExit('설치 프로그램이 멈췄다: ' + text[fail:].split('\n')[0])
                if time.time() > limit or vm.poll() is not None:
                    raise SystemExit('기다리던 글이 나오지 않았다: %s\n%s' % (value, text[-1500:]))
                time.sleep(0.2)
        elif verb == 'tap':
            x, y = map(int, value.split(','))
            time.sleep(0.7)
            move = [{'type': 'abs', 'data': {'axis': a, 'value': v}} for a, v in (('x', x * 32767 // 1920), ('y', y * 32767 // 1080))]
            for down in (True, False):
                qmp('input-send-event', events=move + [{'type': 'btn', 'data': {'button': 'left', 'down': down}}])
                time.sleep(0.2)
        elif verb == 'key':
            time.sleep(0.5)
            qmp('send-key', keys=[{'type': 'qcode', 'data': value}])
        elif verb == 'shot':
            time.sleep(0.8)
            qmp('screendump', filename=str(out / (value + '.png')), format='png')
        elif verb == 'unplug':
            qmp('device_del', id='stick0')
        elif verb == 'kill':
            vm.kill()
        elif verb == 'reboot':
            vm.wait(60)
        elif verb == 'sleep':
            time.sleep(float(value))
        else:
            raise SystemExit('모르는 동작: ' + action)
        print('%6.1f초  %s' % (time.time() - start, action), flush=True)
finally:
    vm.kill()
    vm.wait()
