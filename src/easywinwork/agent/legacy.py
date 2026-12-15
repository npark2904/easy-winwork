"""옛 형식 첨부 바꾸기(T3·T7): .xls·.doc·.ppt·.hwp 첨부를 그 PC의 엑셀·워드·파워포인트·한글로 새 형식(xlsx·docx·pptx·hwpx)으로 바꾼다.

- 원본이 아니라 **임시 폴더의 사본**을 연다(읽기 전용). 사용자가 열어 둔 창과 섞이지 않게 **따로 띄운 숨은 인스턴스**(DispatchEx)를 쓰고,
  매크로는 강제로 끈다(AutomationSecurity=3), 외부 연결 갱신·경고 창도 끈다. 암호가 걸린 파일은 풀지 않고 실패로 알린다.
- 별도 프로세스(`python -m easywinwork.agent.legacy`)에서 돌려 시간 제한(120초)을 건다. 시간을 넘기면 그 프로세스를 끝내지만,
  오피스가 멈춰 있으면 숨은 인스턴스가 남을 수 있다(작업 관리자에서 닫도록 안내, WORKLOG 함정).
- 그 프로그램이 없는 PC에서는 바꾸지 못한다고 안내만 한다(xlrd 같은 새 의존성은 넣지 않는다, 사용자 결정).
- **이 PC에는 오피스·한글이 없어 실제 변환은 확인하지 못했다**(가짜 객체로 순서만 시험, USER_CHECKLIST).
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT = 120.0
NO_PASSWORD = "__eww_no_password__"  # 암호 칸에 넣는 가짜 값: 암호 없는 파일은 무시되고, 암호 파일은 묻지 않고 실패한다

# 확장자 → (프로그램 이름, 새 확장자, 종류)
LEGACY = {".xls": ("엑셀", ".xlsx", "sheet"), ".doc": ("워드", ".docx", "doc"), ".ppt": ("파워포인트", ".pptx", "doc"),
          ".hwp": ("한글", ".hwpx", "doc")}


class ConvertError(RuntimeError):
    """사용자에게 그대로 보여 줄 한국어 메시지."""


def convert_file(src: str, dst: str, dispatch=None) -> None:
    """src(사본)를 dst로 바꾼다. 이 프로세스 안에서 COM을 부른다(보통은 convert()가 별도 프로세스로 부름)."""
    ext = Path(src).suffix.lower()
    if dispatch is None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        dispatch = win32com.client.DispatchEx
    if ext == ".xls":
        app = dispatch("Excel.Application")
        try:
            app.Visible = False
            app.DisplayAlerts = False
            app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable: 매크로 강제 끔
            app.EnableEvents = False
            wb = app.Workbooks.Open(src, 0, True, None, NO_PASSWORD, NO_PASSWORD, True, None, None, False, False, None, False)
            try:
                wb.SaveAs(dst, 51)  # xlOpenXMLWorkbook
            finally:
                wb.Close(False)
        finally:
            app.Quit()
    elif ext == ".doc":
        app = dispatch("Word.Application")
        try:
            app.Visible = False
            app.DisplayAlerts = 0
            app.AutomationSecurity = 3
            doc = app.Documents.Open(src, False, True, False, NO_PASSWORD, "", False, NO_PASSWORD, "", 0, None, False)
            try:
                doc.SaveAs2(dst, 16)  # wdFormatDocumentDefault
            finally:
                doc.Close(0)
        finally:
            app.Quit(0)
    elif ext == ".ppt":
        app = dispatch("PowerPoint.Application")
        try:
            app.AutomationSecurity = 3
            app.DisplayAlerts = 1  # ppAlertsNone
            pres = app.Presentations.Open(src + "::" + NO_PASSWORD, True, False, False)  # 읽기 전용, 창 없이
            try:
                pres.SaveAs(dst, 24)  # ppSaveAsOpenXMLPresentation
            finally:
                pres.Close()
        finally:
            app.Quit()
    elif ext == ".hwp":
        app = dispatch("HWPFrame.HwpObject")
        try:
            # 한글의 파일 접근 보안 승인 창은 우회하지 않는다(사용자가 그 창에서 허용). 보안 모듈 등록(RegisterModule)도 하지 않는다.
            if not app.Open(src, "HWP", "forceopen:true;versionwarning:false;suspendpassword:true"):
                raise ConvertError("한글이 파일을 열지 못했습니다(암호가 걸렸거나 보안 승인 창에서 막혔을 수 있음).")
            if not app.SaveAs(dst, "HWPX", ""):
                raise ConvertError("한글이 hwpx로 저장하지 못했습니다.")
        finally:
            app.Quit()
    else:
        raise ConvertError("바꿀 수 없는 형식입니다: %s" % ext)
    if not Path(dst).is_file():
        raise ConvertError("새 형식 파일이 만들어지지 않았습니다.")


def convert(path: str, runner=None) -> tuple[str, str]:
    """옛 형식 파일을 새 형식으로 바꾼 임시 파일 경로와 알림 글을 돌려준다. 실패하면 ConvertError."""
    src = Path(path)
    ext = src.suffix.lower()
    if ext not in LEGACY:
        raise ConvertError("바꿀 수 없는 형식입니다: %s" % ext)
    prog, new_ext, _ = LEGACY[ext]
    _sweep()
    work = Path(tempfile.mkdtemp(prefix="eww-legacy-"))
    copy = work / ("src" + ext)
    shutil.copyfile(src, copy)  # 원본은 열지 않는다
    out = work / (src.stem + new_ext)
    run = runner or _run_subprocess
    err = run(str(copy), str(out))
    with_note = "옛 형식(%s)이라 이 PC의 %s로 %s로 바꿔 읽습니다(매크로는 끈 채로, 원본은 그대로)." % (ext, prog, new_ext)
    if err:
        shutil.rmtree(work, ignore_errors=True)
        if "Invalid class string" in err or "잘못된 클래스 문자열" in err or "-2147221005" in err:
            raise ConvertError("이 PC에 %s이(가) 없어 %s 파일을 바꿀 수 없습니다. %s이(가) 있는 PC에서 %s로 저장해 첨부하세요."
                               % (prog, ext, prog, new_ext))
        if "timeout" in err:
            raise ConvertError("%s 변환이 %d초 안에 끝나지 않아 멈췄습니다. 작업 관리자에 숨은 %s이(가) 남아 있으면 닫아 주세요."
                               % (prog, int(TIMEOUT), prog))
        raise ConvertError("%s 파일을 바꾸지 못했습니다(암호가 걸린 파일이면 풀어서 저장한 뒤 첨부하세요): %s" % (ext, err[-200:]))
    try:
        copy.unlink()
    except OSError:
        pass
    return str(out), with_note


def _sweep(hours: float = 24.0) -> None:
    """하루 지난 변환 임시 폴더를 지운다(첨부는 대화 작업 폴더로 복사된 뒤라 필요 없음)."""
    import time

    for d in Path(tempfile.gettempdir()).glob("eww-legacy-*"):
        try:
            if time.time() - d.stat().st_mtime > hours * 3600:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _run_subprocess(src: str, dst: str) -> str:
    try:
        p = subprocess.run([sys.executable, "-m", "easywinwork.agent.legacy", src, dst], capture_output=True, timeout=TIMEOUT,
                           encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return "timeout"
    return "" if p.returncode == 0 else (p.stderr or p.stdout or "실패(%d)" % p.returncode).strip()


if __name__ == "__main__":
    try:
        convert_file(sys.argv[1], sys.argv[2])
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("%s: %s" % (type(e).__name__, e))
        sys.exit(1)
