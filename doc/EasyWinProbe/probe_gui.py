# -*- coding: utf-8 -*-
"""검사기 v4 GUI — 창을 고르면 읽기 검사 → 쓰기 테스트를 자동으로 하고 결과 zip 1개를 만든다.

실행: 검사_시작하기.bat (python\\pythonw.exe probe_gui.py)
- ① 창 고르기(목록 + 실시간 미리보기 + 화면에서 클릭해서 고르기)
- ② 확인: 체크 2개(새 접수 빈 화면 / 저장하지 않고 닫기)가 동의를 대신함
- 대상이 관리자 권한이면 윈도우 확인 창(UAC)으로 검사기를 관리자 권한으로 다시 시작(사용자가 '예'를 눌러야 함)
- ③ 진행: probe.py(읽기) → writetest.py(쓰기 테스트)를 차례로 실행. 등록/저장/삭제 버튼은 누르지 않음
- ④ 결과: 검사결과\\보낼파일_검사기v4_<프로그램>_<시각>.zip  (읽기검사/ + 쓰기테스트/ + 진행기록.txt)

시험용 인자: --hwnd 0x.. (미리 고름) --start(확인 화면 건너뛰고 바로 시작) --si y|n --capture y|n
            --quit-when-done --result-file 경로(끝나면 요약 JSON 저장)
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
# 창 고르기 부품: 배포 zip에서는 BASE\easywinwork\winpick, 개발 PC에서는 저장소의 src\easywinwork\winpick
for _p in (BASE, os.path.normpath(os.path.join(BASE, '..', '..', 'src'))):
    if os.path.isdir(os.path.join(_p, 'easywinwork', 'winpick')):
        sys.path.insert(0, _p)
        break

import datetime
import time  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import traceback  # noqa: E402
import zipfile  # noqa: E402

try:
    from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer  # noqa: E402
except Exception:  # GUI 부품을 못 불러오면(보안 프로그램 차단 등) 조용히 끝나지 않게 알림
    import ctypes
    import traceback as _tb
    _msg = _tb.format_exc()
    try:
        os.makedirs(os.path.join(BASE, '검사결과'), exist_ok=True)
        with open(os.path.join(BASE, '검사결과', '검사기_오류기록.txt'), 'a', encoding='utf-8') as _f:
            _f.write(_msg)
    except Exception:
        pass
    ctypes.windll.user32.MessageBoxW(None, '검사기 화면을 열지 못했습니다.\n"고급_터미널용" 폴더의 bat 파일로 검사하거나, '
                                     '검사결과 폴더의 "검사기_오류기록.txt"를 담당자에게 보내 주세요.\n\n' + _msg[-600:],
                                     'AI 화면 제어 검사기', 0x10)
    raise SystemExit(1)
from PySide6.QtGui import QFont, QGuiApplication  # noqa: E402
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QMessageBox,  # noqa: E402
                               QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from easywinwork.winpick import wininfo as wi  # noqa: E402
from easywinwork.winpick.picker import ThumbnailView, WindowPicker  # noqa: E402

VERSION = '4.0 GUI'
OUT_DIR = os.path.join(BASE, '검사결과')
PY = os.path.join(os.path.dirname(sys.executable), 'python.exe')  # 자식 검사는 콘솔용 python.exe(창 없이 실행)
WRITE_SECTIONS = ['0-1', '0-2', '1', '2', '3', '4', '5', '6', '7', '8']

STYLE = """
QWidget { font-family: 'Malgun Gothic'; font-size: 10pt; }
QLabel#h1 { font-size: 15pt; font-weight: bold; }
QLabel#guide { background: #eef5ff; border: 1px solid #c9ddf7; border-radius: 6px; padding: 8px; }
QLabel#warn { background: #fff4e0; border: 1px solid #f0c27b; border-radius: 6px; padding: 8px; }
QLabel#bad { background: #fdecea; border: 1px solid #f5b7b1; border-radius: 6px; padding: 8px; }
QLabel#good { background: #eaf7ee; border: 1px solid #a9dfbf; border-radius: 6px; padding: 8px; }
QPushButton { padding: 6px 14px; }
QPushButton#primary { background: #2f6fde; color: white; border: none; border-radius: 4px; padding: 8px 22px;
                      font-weight: bold; }
QPushButton#primary:disabled { background: #a9bfe6; }
QListWidget::item { padding: 4px; }
"""


def esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def label(text, name=None, wrap=True):
    lb = QLabel(text)
    lb.setWordWrap(wrap)
    lb.setTextFormat(Qt.TextFormat.RichText)
    if name:
        lb.setObjectName(name)
    return lb


# ------------------------------------------------------------------ ① 창 고르기
class PickPage(QWidget):
    def __init__(self, app_win):
        super().__init__()
        self.w = app_win
        self.picker = WindowPicker(self)
        self.next = QPushButton('다음 ▶', objectName='primary')
        self.next.setEnabled(False)
        self.next.clicked.connect(lambda: self.w.go_confirm(self.picker.current()))
        self.picker.selectionChanged.connect(lambda i: self.next.setEnabled(i is not None))
        self.picker.activated.connect(lambda i: i and self.w.go_confirm(i))
        lay = QVBoxLayout(self)
        lay.addWidget(label('① 검사할 프로그램 창 고르기', 'h1'))
        lay.addWidget(label(
            '1. 검사할 프로그램(예: 시험관리시스템)에서 <b>"새 접수" 빈 화면</b>을 열어 두세요. '
            '이미 입력 중이거나 조회한 화면은 안 됩니다.<br>'
            '2. 아래 목록에서 그 프로그램 창을 고르거나, <b>[화면에서 클릭해서 고르기]</b>를 누른 뒤 그 창을 클릭하세요.',
            'guide'))
        lay.addWidget(self.picker, 1)
        row = QHBoxLayout()
        row.addWidget(label('<span style="color:#666">오른쪽 미리보기로 고른 창이 맞는지 확인하세요.</span>'), 1)
        row.addWidget(self.next)
        lay.addLayout(row)


# ------------------------------------------------------------------ ② 확인
class ConfirmPage(QWidget):
    def __init__(self, app_win):
        super().__init__()
        self.w = app_win
        self.info = None
        self.title = label('', wrap=True)
        self.preview = ThumbnailView()
        self.preview.setMinimumSize(300, 220)
        self.c1 = QCheckBox('고른 화면은 아무것도 입력하지 않은 "새 접수" 화면입니다')
        self.c2 = QCheckBox('검사가 끝나면 이 화면을 저장하지 않고 닫겠습니다')
        self.si = QCheckBox('실제 키보드·마우스 입력 시험도 함께 (키보드 보안 확인용, 권장)')
        self.si.setChecked(True)
        self.cap = QCheckBox('읽기 검사 결과에 화면 캡처와 입력칸 내용 포함 (민감한 정보가 보이면 끄세요)')
        self.cap.setChecked(True)
        self.admin = label('', 'warn')
        self.admin.hide()
        self.start = QPushButton('검사 시작', objectName='primary')
        self.start.setEnabled(False)
        self.start.clicked.connect(self._start)
        back = QPushButton('◀ 다시 고르기')
        back.clicked.connect(self.w.go_pick)
        for c in (self.c1, self.c2):
            c.toggled.connect(lambda _=None: self.start.setEnabled(self.c1.isChecked() and self.c2.isChecked()))

        info = label(
            '<b>검사기가 하는 일</b> (1~3분)<br>'
            '· 화면 구조 읽기<br>'
            '· 빈 입력칸에 시험 글자 "EWW1"을 넣었다가 지우기<br>'
            '· 목록·날짜·체크·탭을 바꿨다가 되돌리기, 표 복사(Ctrl+C), 돋보기 검색 창 열었다 닫기<br>'
            '· 보안 프로그램 이름 확인<br><br>'
            '<b>하지 않는 일</b><br>'
            '· 등록/저장/삭제/수정/출력 버튼, 상단 도구 모음은 누르지 않습니다<br>'
            '· 입력칸에 원래 있던 값과 표 내용은 결과에 적지 않습니다<br>'
            '· 보안 프로그램을 끄거나 우회하지 않습니다')
        right = QVBoxLayout()
        right.addWidget(self.title)
        right.addWidget(info)
        right.addStretch(1)
        top = QHBoxLayout()
        top.addWidget(self.preview, 5)
        top.addLayout(right, 6)
        lay = QVBoxLayout(self)
        lay.addWidget(label('② 확인하고 시작하기', 'h1'))
        lay.addLayout(top, 1)
        lay.addWidget(self.admin)
        box = QFrame()
        box.setFrameShape(QFrame.Shape.StyledPanel)
        bl = QVBoxLayout(box)
        bl.addWidget(label('<b>아래 두 가지를 확인해 주세요</b> (둘 다 체크해야 시작할 수 있습니다)'))
        bl.addWidget(self.c1)
        bl.addWidget(self.c2)
        bl.addSpacing(6)
        bl.addWidget(self.si)
        bl.addWidget(self.cap)
        lay.addWidget(box)
        row = QHBoxLayout()
        row.addWidget(back)
        row.addStretch(1)
        row.addWidget(label('<span style="color:#c0392b"><b>시작하면 끝날 때까지 마우스와 키보드를 만지지 마세요.</b></span>',
                            wrap=False))
        row.addSpacing(12)
        row.addWidget(self.start)
        lay.addLayout(row)

    def set_info(self, info):
        self.info = info
        self.c1.setChecked(False)
        self.c2.setChecked(False)
        self.title.setText('<b>고른 창</b><br>%s<br><span style="color:#666">%s</span>' % (
            esc(info.title), esc(' · '.join([info.exe_name] + info.badges()))))
        self.preview.set_source(info.hwnd)
        if info.needs_admin:
            self.admin.setText('이 프로그램은 <b>관리자 권한</b>으로 실행 중입니다. [검사 시작]을 누르면 윈도우 확인 창이 뜹니다. '
                               '<b>"예"</b>를 눌러 주세요. (관리자 계정 비밀번호를 물으면 IT 담당자에게 요청해 주세요)')
            self.admin.show()
        else:
            self.admin.hide()

    def _start(self):
        self.w.start_checks(self.info, self.si.isChecked(), self.cap.isChecked())


# ------------------------------------------------------------------ ③ 진행
class RunPage(QWidget):
    def __init__(self):
        super().__init__()
        self.head = label('검사 중입니다 — <span style="color:#c0392b">마우스와 키보드를 만지지 마세요</span>', 'h1')
        self.step = label('')
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.notice = label('', 'warn')
        self.notice.hide()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        f = QFont('Consolas')
        f.setPointSize(9)
        self.log.setFont(f)
        lay = QVBoxLayout(self)
        lay.addWidget(self.head)
        lay.addWidget(self.step)
        lay.addWidget(self.bar)
        lay.addWidget(self.notice)
        lay.addWidget(self.log, 1)


# ------------------------------------------------------------------ ④ 결과
class DonePage(QWidget):
    def __init__(self, app_win):
        super().__init__()
        self.w = app_win
        self.head = label('', 'h1')
        self.summary = label('')
        self.save_note = label('⚠ <b>방금 검사한 화면은 [저장하지 말고] 닫아 주세요.</b> (검사기는 등록/저장 버튼을 누르지 않았습니다)',
                               'warn')
        self.file = label('', 'good')
        self.file.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        b_open = QPushButton('결과 폴더 열기', objectName='primary')
        b_open.clicked.connect(self.w.open_result)
        b_again = QPushButton('다른 창 검사하기')
        b_again.clicked.connect(self.w.go_pick)
        b_close = QPushButton('닫기')
        b_close.clicked.connect(self.w.close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.head)
        lay.addWidget(self.summary)
        lay.addWidget(self.save_note)
        lay.addWidget(self.file)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addWidget(b_again)
        row.addStretch(1)
        row.addWidget(b_close)
        row.addWidget(b_open)
        lay.addLayout(row)


# ------------------------------------------------------------------ 본 창
class ProbeWindow(QWidget):
    def __init__(self, args):
        super().__init__()
        self.args = args
        self.setWindowTitle('AI 화면 제어 검사기 v4')
        self.stack = QStackedWidget()
        self.p_pick = PickPage(self)
        self.p_confirm = ConfirmPage(self)
        self.p_run = RunPage()
        self.p_done = DonePage(self)
        for p in (self.p_pick, self.p_confirm, self.p_run, self.p_done):
            self.stack.addWidget(p)
        lay = QVBoxLayout(self)
        lay.addWidget(self.stack)
        self.resize(980, 640)
        self.proc = None
        self.queue = []
        self.log_lines = []
        self.state = {}
        self.result_zip = ''

    # -- 화면 이동
    def go_pick(self):
        self._normal_mode()
        self.p_pick.picker.set_auto_refresh(True)
        self.stack.setCurrentWidget(self.p_pick)

    def go_confirm(self, info):
        if not info:
            return
        if not info.alive():
            QMessageBox.warning(self, '창이 닫혔습니다', '고른 창이 닫혔습니다. 다시 골라 주세요.')
            self.p_pick.picker.refresh()
            return
        self.p_pick.picker.set_auto_refresh(False)
        self.p_confirm.set_info(wi.window_info(info.hwnd))
        self.stack.setCurrentWidget(self.p_confirm)

    # -- 시작
    def start_checks(self, info, si, cap, already_admin_try=False):
        info = wi.window_info(info.hwnd) if info.alive() else None
        if not info:
            QMessageBox.warning(self, '창이 닫혔습니다', '고른 창이 닫혔습니다. 다시 골라 주세요.')
            self.go_pick()
            return
        if info.needs_admin and not already_admin_try:
            if self._relaunch_admin(info, si, cap):
                return
        self.p_pick.picker.set_auto_refresh(False)
        self.state = {'info': info, 'si': si, 'cap': cap, 'read_zip': '', 'write_zip': '', 'grade': '',
                      'errors': [], 'started': datetime.datetime.now()}
        self.t0 = time.time()  # 검사 전체를 1분 안에 끝낸다
        self.log_lines = []
        self.p_run.log.clear()
        self.p_run.notice.hide()
        self.p_run.bar.setValue(0)
        self.stack.setCurrentWidget(self.p_run)
        self._log('검사기 %s / Python %s / 관리자 권한=%s' % (VERSION, sys.version.split()[0], wi.self_elevated()))
        self._log('고른 창: %s (%s)' % (info.title, ' · '.join([info.exe_name] + info.badges())))
        self._compact_mode(info)
        hx = hex(info.hwnd)
        self.queue = [
            ('read', '1/2 화면 구조 읽기', [os.path.join(BASE, 'probe.py'), '--hwnd', hx, '--capture', 'y' if cap else 'n']),
            ('write', '2/2 입력 방식 시험(쓰기 테스트)', [os.path.join(BASE, 'writetest.py'), '--auto', '--hwnd', hx,
                                                  '--sendinput', 'y' if si else 'n']),
        ]
        QTimer.singleShot(300, self._next)

    def _relaunch_admin(self, info, si, cap):
        """관리자 권한 검사기를 새로 띄우고 이 창은 닫는다. 실패하면 사용자에게 물어서 계속할지 정한다."""
        pyw = sys.executable
        args = [os.path.abspath(__file__), '--hwnd', hex(info.hwnd), '--start',
                '--si', 'y' if si else 'n', '--capture', 'y' if cap else 'n']
        ok, err = wi.run_as_admin(pyw, args, BASE, int(self.winId()))
        if ok:
            QApplication.quit()
            return True
        why = ('윈도우 확인 창에서 "아니요"를 눌렀거나 창이 닫혔습니다.' if err == wi.ERROR_CANCELLED
               else '관리자 권한으로 시작하지 못했습니다(오류 %d).' % err)
        box = QMessageBox(self)
        box.setWindowTitle('관리자 권한이 필요합니다')
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(why + '\n\n이 프로그램은 관리자 권한으로 실행 중이라, 검사기도 관리자 권한이어야 시험할 수 있습니다.\n'
                    '관리자 계정 비밀번호가 필요하면 IT 담당자에게 요청해 주세요.')
        retry = box.addButton('다시 시도', QMessageBox.ButtonRole.AcceptRole)
        anyway = box.addButton('관리자 권한 없이 진행', QMessageBox.ButtonRole.DestructiveRole)
        box.addButton('취소', QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is retry:
            return self._relaunch_admin(info, si, cap)
        if box.clickedButton() is anyway:
            self.start_checks(info, si, cap, already_admin_try=True)
        return True

    # -- 자식 검사 실행
    def _next(self):
        if not self.queue:
            self._finish()
            return
        key, title, argv = self.queue.pop(0)
        if key == 'write':  # 읽기 검사에 쓴 시간을 뺀 만큼만 시험한다(최소 20초)
            argv = argv + ['--limit', str(max(20, int(52 - (time.time() - self.t0))))]
        self.cur = key
        self.p_run.step.setText('<b>%s</b>' % esc(title))
        self._log('')
        self._log('━━ %s ━━' % title)
        p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert('PYTHONIOENCODING', 'utf-8')
        env.insert('PYTHONUTF8', '1')
        p.setProcessEnvironment(env)
        p.setWorkingDirectory(BASE)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.readyReadStandardOutput.connect(self._read)
        p.finished.connect(self._done_one)
        p.errorOccurred.connect(lambda e: self._log('실행 오류: %s' % e))
        self.proc = p
        self._buf = b''
        p.start(PY, ['-u'] + argv)

    def _read(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        *lines, self._buf = self._buf.split(b'\n')
        for raw in lines:
            self._line(raw.decode('utf-8', 'replace').rstrip('\r'))

    def _line(self, s):
        self._log(s)
        if s.startswith('ZIP='):
            self.state['%s_zip' % self.cur] = s[4:].strip()
        m = re.match(r'\[(\d)/6\]', s)
        if m and self.cur == 'read':
            self.p_run.bar.setValue(int(m.group(1)) * 4)
        m = re.match(r'【([0-9-]+)】', s)
        if m and self.cur == 'write' and m.group(1) in WRITE_SECTIONS:
            self.p_run.bar.setValue(25 + 75 * WRITE_SECTIONS.index(m.group(1)) // len(WRITE_SECTIONS))
            self.p_run.step.setText('<b>2/2 입력 방식 시험</b> — %s' % esc(s))
        m = re.match(r'판정\s*:\s*(.+)', s)
        if m:
            self.state['grade'] = m.group(1).strip()
        if s.strip().startswith('※ 검색 창이 자동으로 닫히지'):
            self.p_run.notice.setText('<b>도움이 필요합니다:</b> 프로그램에 뜬 검색 창의 [닫기] 버튼을 직접 눌러 주세요. '
                                      '닫으면 검사가 이어집니다.')
            self.p_run.notice.show()
            QApplication.alert(self, 0)
        elif s.startswith('  [검색 팝업]'):
            self.p_run.notice.hide()

    def _done_one(self, code, _status):
        if self._buf:
            self._line(self._buf.decode('utf-8', 'replace'))
            self._buf = b''
        if code != 0 or not self.state.get('%s_zip' % self.cur):
            self.state['errors'].append('%s 종료 코드 %s' % (self.cur, code))
            self._log('(이 단계에서 문제가 있었습니다: 종료 코드 %s)' % code)
        if self.cur == 'read':
            self.p_run.bar.setValue(25)
        QTimer.singleShot(200, self._next)

    # -- 결과 묶기
    def _finish(self):
        self.p_run.bar.setValue(100)
        st = self.state
        info = st['info']
        os.makedirs(OUT_DIR, exist_ok=True)
        prog = 'unknown'
        m = re.search(r'보낼파일_검사결과_(.+?)_\d+월', os.path.basename(st['read_zip']))
        if m:
            prog = m.group(1)
        else:
            prog = re.sub(r'[\\/:*?"<>|\s]+', '_', os.path.splitext(info.exe_name)[0])[:40] or 'unknown'
        stamp = datetime.datetime.now().strftime('%m월%d일_%H시%M분%S초')
        out = os.path.join(OUT_DIR, '보낼파일_검사기v4_%s_%s.zip' % (prog, stamp))
        summary = {'version': VERSION, 'program': prog, 'grade': st['grade'], 'errors': st['errors'],
                   'probe_admin': wi.self_elevated(), 'target_admin': info.elevated, 'target_32bit': info.is32,
                   'sendinput': st['si'], 'capture': st['cap']}
        wdata = None
        try:
            with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
                for key, folder in (('read_zip', '읽기검사'), ('write_zip', '쓰기테스트')):
                    src = st.get(key)
                    if not src or not os.path.exists(src):
                        continue
                    if src.lower().endswith('.zip'):
                        with zipfile.ZipFile(src) as s:
                            for n in s.namelist():
                                data = s.read(n)
                                z.writestr('%s/%s' % (folder, n), data)
                                if n.endswith('.json') and key == 'write_zip':
                                    wdata = json.loads(data.decode('utf-8'))
                    else:  # zip 실패로 폴더만 있는 경우
                        for n in os.listdir(src):
                            z.write(os.path.join(src, n), '%s/%s' % (folder, n))
                if wdata:
                    tests = wdata.get('tests', [])
                    summary.update(write_tests=len(tests), restore_diff=len(wdata.get('restore_diff') or []),
                                   not_restored=sum(1 for t in tests if t.get('restored') is False),
                                   blocked=sum(1 for t in tests if '권한' in (t.get('note') or '')),
                                   write_errors=len(wdata.get('errors', [])))
                z.writestr('요약.json', json.dumps(summary, ensure_ascii=False, indent=1))
                z.writestr('진행기록.txt', '\r\n'.join(self.log_lines))
            for key in ('read_zip', 'write_zip'):  # 합쳤으면 따로 만든 zip은 지움(헷갈리지 않게)
                src = st.get(key)
                if src and src.lower().endswith('.zip') and os.path.exists(src):
                    os.remove(src)
            self.result_zip = out
        except Exception:
            self._log(traceback.format_exc())
            self.result_zip = st.get('write_zip') or st.get('read_zip') or OUT_DIR
            summary['errors'].append('결과 묶기 실패')
        self.summary = summary
        self._show_done(summary)
        if self.args.result_file:
            with open(self.args.result_file, 'w', encoding='utf-8') as f:
                json.dump(dict(summary, zip=self.result_zip), f, ensure_ascii=False)
        if self.args.quit_when_done:
            QTimer.singleShot(500, QApplication.quit)

    def _show_done(self, s):
        self._normal_mode()
        ok = not s['errors'] and s.get('restore_diff', 1) == 0 and s.get('not_restored', 0) == 0
        self.p_done.head.setText('✅ 검사가 끝났습니다' if ok else '⚠ 검사가 끝났습니다 (확인할 점이 있습니다)')
        lines = []
        if s.get('grade'):
            lines.append('· 읽기 검사 판정: <b>%s</b>' % esc(s['grade']))
        if 'write_tests' in s:
            lines.append('· 입력 방식 시험: %d가지 해 봄' % s['write_tests'])
            if s['restore_diff'] == 0 and s['not_restored'] == 0:
                lines.append('· 화면 되돌리기: <b style="color:#1e8449">모두 원래대로 돌아왔습니다</b>')
            else:
                lines.append('· 화면 되돌리기: <b style="color:#c0392b">%d칸이 처음과 다릅니다.</b> '
                             '이 화면은 저장하지 말고 닫은 뒤 담당자에게 알려 주세요.' % max(s['restore_diff'], s['not_restored']))
            if s.get('blocked'):
                lines.append('· 권한 부족으로 막힌 시험: %d개 (관리자 권한 문제일 수 있습니다)' % s['blocked'])
        for e in s['errors']:
            lines.append('· <span style="color:#c0392b">문제: %s</span>' % esc(e))
        self.p_done.summary.setText('<br>'.join(lines))
        self.p_done.file.setText('<b>담당자에게 보낼 파일</b> (이 파일 1개만 보내면 됩니다)<br>%s<br>'
                                 '<span style="color:#666">폴더: %s</span>' % (
                                     esc(os.path.basename(self.result_zip)), esc(os.path.dirname(self.result_zip))))
        self.stack.setCurrentWidget(self.p_done)
        QApplication.alert(self, 0)

    def open_result(self):
        import subprocess
        try:
            if os.path.isfile(self.result_zip):
                subprocess.Popen(['explorer.exe', '/select,' + self.result_zip])
            else:
                subprocess.Popen(['explorer.exe', OUT_DIR])
        except Exception:
            pass

    # -- 검사 중 창 배치: 대상 창과 겹치지 않게(실제 마우스 클릭 시험이 검사기를 누르지 않도록)
    def _compact_mode(self, info):
        self._saved_geo = self.saveGeometry()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)
        self.resize(460, 300)
        self.show()
        tl, tt, tr, tb = info.rect
        for scr in QGuiApplication.screens():
            g = scr.availableGeometry()
            for x, y in ((g.right() - 470, g.bottom() - 340), (g.left() + 10, g.bottom() - 340),
                         (g.right() - 470, g.top() + 10), (g.left() + 10, g.top() + 10)):
                self.move(x, y)
                QApplication.processEvents()
                l, t, r, b = wi.window_rect(int(self.winId()))
                if r <= tl or l >= tr or b <= tt or t >= tb:
                    self._log('(검사기 창을 대상 창과 겹치지 않는 곳으로 옮겼습니다)')
                    return
        self._log('(대상 창이 화면을 가득 채워 검사기 창을 최소화합니다. 끝나면 다시 나타납니다)')
        self.showMinimized()

    def _normal_mode(self):
        if self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, False)
            self.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, False)
            if getattr(self, '_saved_geo', None):
                self.restoreGeometry(self._saved_geo)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _log(self, s):
        self.log_lines.append(s)
        self.p_run.log.appendPlainText(s)

    def closeEvent(self, e):
        if self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning:
            r = QMessageBox.question(self, '검사 중', '검사 중에 닫으면 화면이 원래대로 돌아오지 않을 수 있습니다. 그래도 닫을까요?')
            if r != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.proc.kill()
        super().closeEvent(e)


def parse_args(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--hwnd', type=lambda s: int(s, 0), default=0)
    ap.add_argument('--start', action='store_true')
    ap.add_argument('--si', choices=['y', 'n'], default='y')
    ap.add_argument('--capture', choices=['y', 'n'], default='y')
    ap.add_argument('--quit-when-done', action='store_true')
    ap.add_argument('--result-file', default='')
    return ap.parse_args(argv)


def write_crash(text):
    try:
        os.makedirs(OUT_DIR, exist_ok=True)
        with open(os.path.join(OUT_DIR, '검사기_오류기록.txt'), 'a', encoding='utf-8') as f:
            f.write('\n[%s]\n%s\n' % (datetime.datetime.now().isoformat(timespec='seconds'), text))
    except Exception:
        pass


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    app = QApplication(sys.argv[:1])
    app.setStyleSheet(STYLE)

    def hook(t, v, tb):
        text = ''.join(traceback.format_exception(t, v, tb))
        write_crash(text)
        QMessageBox.critical(None, '오류', '검사기에서 오류가 났습니다. 검사결과 폴더의 "검사기_오류기록.txt"를 담당자에게 보내 주세요.\n\n'
                             + text[-800:])

    sys.excepthook = hook
    w = ProbeWindow(args)
    w.show()
    if args.hwnd and wi.IsWindow(args.hwnd):
        info = wi.window_info(args.hwnd)
        if args.start:
            w.start_checks(info, args.si == 'y', args.capture == 'y', already_admin_try=True)
        else:
            w.p_pick.picker.select_hwnd(args.hwnd)
            w.go_confirm(info)
    return app.exec()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        write_crash(traceback.format_exc())
        raise
