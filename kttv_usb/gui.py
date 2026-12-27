"""창 화면 (Tkinter). 오래 걸리는 일은 작업 스레드에서 하고, 화면은 큐로만 바꾼다."""
import queue
import subprocess
import sys
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, ttk

from . import addons, core, disks

WIDTH = 520
# 배포할 수 없어서 들어 있지 않은 것. 사용자가 직접 받은 파일을 고르면 같이 넣는다: 이름, 설명, 파일 종류, 읽는 함수
EXTRAS = (('MindTheGapps', 'Google Play 등 Google 앱. TV 버전은 17.0.0-arm64-ATV minimal, 태블릿 버전은 17.0.0-arm64 ZIP', '*.zip', addons.load_gapps),
          ('Widevine', '보호된 영상 재생(L3). com.google.android.widevine.nonupdatable.apex', '*.apex', addons.load_widevine))
# 순정 백업이 없는 USB는 확인 앱이 기기의 순정 파일로 완성한다. 그래서 순정 기기에서만 쓸 수 있다 (stock.py).
NEXT = {'erase': '1. 순정 OS가 켜진 테이블TV에 USB 메모리를 꽂으세요.\n'
                 '2. 테이블TV 화면의 안내를 따르세요.\n\n'
                 'LineageOS를 이미 설치한 테이블TV에서는 이 USB로 부팅되지 않아요.',
        'keep': '1. 테이블TV에 USB 메모리를 꽂으세요.\n'
                '2. 순정이면 켜진 채로 꽂고, LineageOS가 깔려 있으면 꽂은 뒤 전원을 껐다 켜세요.\n'
                '3. 테이블TV 화면의 안내를 따르세요.'}


def gb(size):
    return '%.0f GB' % (size / 1e9)


class App:
    def __init__(self, root):
        self.root, self.events = root, queue.Queue()
        self.release, self.disks, self.busy, self.made = None, [], False, False
        self.latest, self.tags, self.asked = None, [], 0        # 최신 정식 버전, 고를 수 있는 버전, 릴리스를 물은 횟수
        self.scanning, self.extras = False, {}      # 고른 파일: {이름: (파일 이름, 넣을 것)}
        self.pick = tk.StringVar()
        root.title('테이블TV 설치 USB 만들기')
        root.resizable(False, False)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.frame = ttk.Frame(root, padding=24)
        self.frame.grid(sticky='nsew')
        self.frame.columnconfigure(0, minsize=WIDTH)
        ttk.Label(self.frame, text='테이블TV 설치 USB 만들기', font=('TkDefaultFont', 18, 'bold')).grid(sticky='w')
        row = ttk.Frame(self.frame)
        row.grid(sticky='w', pady=(4, 16))
        self.chooser = ttk.Combobox(row, state='disabled', width=24)
        self.chooser.grid(row=0, column=0, padx=(0, 8))
        self.chooser.bind('<<ComboboxSelected>>', self.choose_release)
        self.version = ttk.Label(row)
        self.version.grid(row=0, column=1)
        self.body = ttk.Frame(self.frame)
        self.body.grid(sticky='ew')
        self.body.columnconfigure(0, weight=1)
        self.show_list()
        self.ask_release(None)
        self.work(core.list_releases, self.got_tags)
        self.scan()
        self.root.after(50, self.pump)

    # ---- 작업 스레드
    def work(self, job, done):
        def run():
            try:
                result, error = job(), None
            except disks.DiskError as problem:
                result, error = None, str(problem)
            except Exception as problem:
                traceback.print_exc()
                result, error = None, '예상하지 못한 오류가 났어요.\n%s' % problem
            self.events.put(lambda: done(result, error))
        threading.Thread(target=run, daemon=True).start()

    def pump(self):
        while True:
            try:
                self.events.get_nowait()()
            except queue.Empty:
                break
        self.root.after(50, self.pump)

    # ---- 릴리스 고르기. 기본은 최신 정식 버전이고, 목록을 받지 못해도 그것은 쓸 수 있다.
    def ask_release(self, tag):
        self.release = None
        self.asked += 1
        asked = self.asked
        self.version['text'] = '릴리스를 확인하고 있어요'
        self.refresh_button()

        def done(release, error):
            if asked != self.asked:
                return              # 그 사이에 다른 버전을 골랐다
            if error:
                self.version['text'] = '릴리스를 확인하지 못했어요'
                self.show_message('릴리스를 쓸 수 없어요', error, '다시 시도', lambda: self.retry_release(tag))
                return
            self.release = release
            self.latest = self.latest or release['version']
            self.version['text'] = '받을 크기 %.1f GB' % (core.total(release) / 1e9)
            self.fill_chooser()
            self.refresh_button()
        self.work(lambda: core.load_release(tag), done)

    def retry_release(self, tag):
        self.show_list()
        self.ask_release(tag)

    def got_tags(self, tags, error):
        self.tags = tags or []
        self.fill_chooser()

    def name_release(self, tag):
        return tag + (' (최신 정식 버전)' if tag == self.latest else ' (태블릿, 디버그)' if core.is_tablet(tag) and core.is_debug(tag)
                      else ' (태블릿)' if core.is_tablet(tag) else ' (디버그)' if core.is_debug(tag) else '')

    def fill_chooser(self):
        if not self.latest:
            return
        self.tags = [self.latest] + [tag for tag in self.tags if tag != self.latest]
        self.chooser['values'] = [self.name_release(tag) for tag in self.tags]
        if self.release:
            self.chooser.set(self.name_release(self.release['version']))
        self.lock_chooser()

    def lock_chooser(self):
        """목록 화면에서만 바꿀 수 있다. 확인하거나 쓰는 중에 버전이 바뀌면 안 된다."""
        self.chooser['state'] = 'readonly' if self.screen == 'list' and len(self.tags) > 1 else 'disabled'

    def choose_release(self, event=None):
        tag = self.tags[self.chooser.current()]
        self.chooser.selection_clear()
        if not self.release or tag != self.release['version']:
            self.ask_release(None if tag == self.latest else tag)

    def scan(self):
        """2초마다 USB 목록을 다시 읽는다. 목록 화면일 때만 읽는다."""
        if self.screen == 'list' and not self.scanning:
            self.scanning = True
            self.work(disks.list_disks, self.got_disks)
        self.root.after(2000, self.scan)

    def got_disks(self, found, error):
        self.scanning = False
        if self.screen != 'list':
            return
        self.scan_error = error
        if error is None and found == self.disks and self.scanned:
            return
        self.disks, self.scanned = found or [], True
        self.fill_list()

    # ---- 화면
    def clear(self, screen):
        self.screen = screen
        self.lock_chooser()
        for child in self.body.winfo_children():
            child.destroy()

    def text(self, words, **grid):
        label = ttk.Label(self.body, text=words, wraplength=WIDTH, justify='left')
        label.grid(sticky='w', **grid)
        return label

    def buttons(self, *items):
        row = ttk.Frame(self.body)
        row.grid(sticky='e', pady=(20, 0))
        made = []
        for column, (words, command) in enumerate(items):
            button = ttk.Button(row, text=words, command=command)
            button.grid(row=0, column=column, padx=(8, 0))
            made.append(button)
        return made

    def show_list(self):
        self.clear('list')
        self.scanned, self.scan_error = False, None
        self.text('16 GB 이상의 USB 메모리를 꽂고 고르세요.')
        self.rows = ttk.Frame(self.body)
        self.rows.grid(sticky='ew', pady=(12, 0))
        ttk.Label(self.rows, text='USB 메모리를 찾고 있어요').grid(sticky='w')
        extras = ttk.Frame(self.body)
        extras.grid(sticky='ew', pady=(20, 0))
        extras.columnconfigure(0, weight=1)
        ttk.Label(extras, text='같이 설치할 파일 (선택)').grid(sticky='w', columnspan=2)
        for row, (name, about, pattern, load) in enumerate(EXTRAS, 1):
            chosen = self.extras.get(name)
            words = '%s: %s' % (name, chosen[0] if chosen else about)
            ttk.Label(extras, text=words, wraplength=WIDTH - 120, justify='left').grid(row=row, column=0, sticky='w', pady=(8, 0))
            command = (lambda name=name: self.drop_extra(name)) if chosen else (lambda row=row: self.pick_extra(*EXTRAS[row - 1]))
            ttk.Button(extras, text='빼기' if chosen else '파일 고르기', command=command).grid(row=row, column=1, sticky='e', pady=(8, 0))
        self.go, = self.buttons(('USB 만들기', self.confirm))
        self.refresh_button()

    def drop_extra(self, name):
        self.extras.pop(name, None)
        self.show_list()

    def pick_extra(self, name, about, pattern, load):
        path = filedialog.askopenfilename(parent=self.root, title='%s 파일 고르기' % name, filetypes=[(name, pattern)])
        if not path:
            return
        self.clear('check')
        self.text('%s 파일을 확인하고 있어요' % name)
        bar = ttk.Progressbar(self.body, mode='indeterminate', length=WIDTH)
        bar.grid(sticky='ew', pady=(12, 8))
        bar.start(20)

        def done(found, error):
            if error:
                self.show_message('이 파일은 넣을 수 없어요', error, '돌아가기', self.show_list)
                return
            self.extras[name] = (Path(path).name, found)
            self.show_list()
        self.work(lambda: load(path), done)

    def fill_list(self):
        for child in self.rows.winfo_children():
            child.destroy()
        ids = [disk.id for disk in self.disks]
        if self.pick.get() not in ids:
            self.pick.set(ids[0] if len(ids) == 1 else '')
        if not ids:
            ttk.Label(self.rows, text=self.scan_error or '꽂힌 USB 메모리가 없어요. 외장 SSD와 하드디스크는 나오지 않아요.',
                      wraplength=WIDTH, justify='left').grid(sticky='w')
        for disk in self.disks:
            ttk.Radiobutton(self.rows, text='%s · %s' % (disk.name, gb(disk.size)), value=disk.id, variable=self.pick,
                            command=self.refresh_button).grid(sticky='w', pady=3)
        self.refresh_button()

    def refresh_button(self):
        if self.screen == 'list':
            self.go.state(['!disabled' if self.release and self.pick.get() else 'disabled'])

    def confirm(self):
        disk = next((disk for disk in self.disks if disk.id == self.pick.get()), None)
        if not disk:
            return
        self.go.state(['disabled'])
        release, additions = self.release, [item for _, found in self.extras.values() for item in found]

        def job():
            core.check_additions(release, additions)
            return core.plan(disk)
        self.work(job, lambda task, error: self.show_confirm(disk, task, error))

    def show_confirm(self, disk, task, error):
        if error:
            self.show_message('만들 수 없어요', error, '돌아가기', self.show_list)
            return
        self.clear('confirm')
        name = '%s (%s)' % (disk.name, gb(disk.size))
        if task == 'erase':
            title, action = '%s의 내용이 모두 지워져요' % name, '지우고 만들기'
            detail = ('지운 내용은 되돌릴 수 없어요. 필요한 파일이 있으면 먼저 옮겨 두세요.\n'
                      '이 USB는 순정 테이블TV에 처음 설치할 때만 쓸 수 있어요. LineageOS를 이미 설치했다면 '
                      '순정 백업(kttv/backup 폴더)이 든 USB를 고르세요.')
            if disks.WINDOWS:
                detail += '\nWindows가 관리자 권한을 물으면 "예"를 누르세요.'
        else:
            title, action = '설치 파일만 바꿀게요', '파일 바꾸기'
            detail = '%s에 테이블TV의 순정 백업이 있어요. 백업은 그대로 두고 설치 파일만 버전 %s로 바꿔요.' % (name, self.release['version'])
        if core.is_tablet(self.release['version']):
            detail += ('\n태블릿 버전(%s)이에요. TV 버전에서 바꾸려면 처음부터 설치해야 해서 테이블TV의 앱과 데이터가 지워져요.'
                       % self.release['version'])
        if core.is_debug(self.release['version']):
            detail += '\n디버그 버전(%s)이에요. 개발과 문제 확인용이라 평소에는 정식 버전을 쓰세요.' % self.release['version']
        if self.extras:
            detail += '\n같이 설치: %s' % ', '.join(name for name, *_ in EXTRAS if name in self.extras)
        ttk.Label(self.body, text=title, font=('TkDefaultFont', 14, 'bold'), wraplength=WIDTH).grid(sticky='w')
        self.text(detail, pady=(8, 0))
        cancel, _ = self.buttons(('취소', self.show_list), (action, lambda: self.start(disk, task)))
        cancel.focus_set()

    def start(self, disk, task):
        self.clear('work')
        self.busy, self.task = True, task
        self.stage = self.text('준비하고 있어요')
        self.bar = ttk.Progressbar(self.body, maximum=1000, length=WIDTH)
        self.bar.grid(sticky='ew', pady=(12, 8))
        self.text('끝날 때까지 USB 메모리를 빼지 마세요.')
        self.last = None

        def report(label, fraction):
            key = (label, None if fraction is None else int(fraction * 1000))
            if key != self.last:
                self.last = key
                self.events.put(lambda: self.progress(*key))
        self.awake = None
        if sys.platform == 'darwin':
            self.awake = subprocess.Popen(['/usr/bin/caffeinate', '-i'])
        additions = [item for _, found in self.extras.values() for item in found]
        self.work(lambda: core.make(disk, task, self.release, report, additions), self.finish)

    def progress(self, label, value):
        if self.screen != 'work':
            return
        self.stage['text'] = label if value is None else '%s (%d%%)' % (label, value // 10)
        if value is None:
            self.bar.configure(mode='indeterminate')
            self.bar.start(20)
        else:
            self.bar.stop()
            self.bar.configure(mode='determinate', value=value)

    def finish(self, ejected, error):
        self.busy = False
        if self.awake:
            self.awake.terminate()
        if error:
            self.show_message('USB를 만들지 못했어요', error, '돌아가기', self.show_list)
            return
        self.made = True
        out = '이제 USB 메모리를 빼도 돼요.' if ejected else '탐색기에서 USB 드라이브를 "꺼내기" 한 다음 빼세요.'
        self.show_message('설치 USB를 만들었어요', out + '\n\n' + NEXT[self.task], '하나 더 만들기', self.show_list)

    def show_message(self, title, detail, action, command):
        self.clear('message')
        ttk.Label(self.body, text=title, font=('TkDefaultFont', 14, 'bold'), wraplength=WIDTH).grid(sticky='w')
        self.text(detail, pady=(8, 0))
        self.buttons((action, command))

    def close(self):
        if self.busy:
            self.root.bell()        # 쓰는 중에 닫으면 USB가 반만 만들어진다
            return
        if self.made:
            core.clear_images()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()
