"""창 고르기(열린 창 목록, 실시간 미리보기, 화면에서 클릭해서 고르기).

검사기(doc/EasyWinProbe, 임베디드 Python)와 본 앱(P4)이 같이 쓴다. 그래서 이 패키지는
표준 라이브러리 + ctypes + PySide6만 쓰고 easywinwork의 다른 모듈을 import하지 않는다.
검사기 배포 zip에는 scripts/build_probe_zip.py가 이 폴더를 그대로 복사해 넣는다.

- wininfo: 창 목록·정보(ctypes만, GUI 없이도 쓸 수 있음)
- picker: PySide6 부품(WindowPicker, ThumbnailView, ClickPicker)
"""
from .wininfo import WinInfo, list_windows, run_as_admin, self_elevated, top_window_at, window_info  # noqa: F401
