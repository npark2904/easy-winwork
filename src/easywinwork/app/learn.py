"""화면 학습 화면의 코어(S6): 규칙 사전 편집과 화면 지도 편집기. 컨트롤러(ChatController)가 들고 QML에 `learn`으로 노출한다.

- 규칙 사전: 목록·검색·추가·수정·삭제(`knowledge/rules.py`). 출처(누가·언제·어느 대화)를 보여 준다.
- 화면 지도 편집기: 대상 창 캡처 위에 칸 상자를 그리고, 이름 없는 칸을 눌러 이름·종류·위험 표시를 정해 **저장**한다
  (`register_temp` + `persist_temp` → `screenmaps/<앱>/learned/`). 원래 지도 파일은 바뀌지 않는다.
- 안전 판단은 여기가 아니라 워커가 한다(비밀번호 칸 거절, 위험 버튼 기본값, 지도 이름과 겹침 거절).
"""
from __future__ import annotations

import base64
import threading
from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from ..knowledge.rules import KIND_LABEL, RuleError, RuleStore
from .models import DictModel

RULE_ROLES = ["id", "kind", "kindLabel", "summary", "field", "matchText", "to", "note", "source", "app"]
# 편집기에서 고를 수 있는 종류(화면 표시 → 워커 종류)
EDITOR_KINDS = [("입력칸(글자)", "text"), ("숫자 칸", "number"), ("목록(콤보)", "combo"), ("날짜", "date"), ("체크", "check"),
                ("버튼", "button")]


def _source_text(src: dict) -> str:
    by = {"user": "직접 입력", "ai_approved": "AI 제안을 승인"}.get((src or {}).get("by", ""), "")
    conv = (src or {}).get("conversation") or ""
    return " · ".join(x for x in [by, (src or {}).get("when", ""), ("대화: " + conv) if conv else ""] if x)


class LearnController(QObject):
    toast = Signal(str)
    rulesChanged = Signal()
    editorReady = Signal("QVariantMap")  # 편집기 자료(캡처, 후보 칸, 저장된 이름)
    editorMessage = Signal(str)
    _editorData = Signal(object, str)

    def __init__(self, ctl, rules: RuleStore):
        super().__init__(ctl)
        self.ctl = ctl
        self.store = rules
        self._model = DictModel(RULE_ROLES, self)
        self._editorData.connect(self._on_editor_data)
        self._busy = False
        self.refreshRules("")

    def _get_model(self):
        return self._model

    model = Property(QObject, _get_model, constant=True)  # QML(RulesDialog)에서 learn.model로 쓴다

    # ------------------------------------------------------------------ 규칙 사전
    @Slot(str)
    def refreshRules(self, query: str) -> None:
        self.model.clear()
        for r in self.store.search(query or ""):
            self.model.append({"id": r.id, "kind": r.kind, "kindLabel": KIND_LABEL[r.kind], "summary": r.summary(),
                               "field": r.field, "matchText": ", ".join(r.match), "to": r.to, "note": r.note,
                               "source": _source_text(r.source), "app": r.app})
        self.rulesChanged.emit()

    @Slot(str, str, str, str, str, str, result=str)
    def saveRule(self, rid: str, kind: str, field: str, match_csv: str, to: str, note: str) -> str:
        """새 규칙(rid가 빈 글자) 또는 수정. 성공하면 빈 글자, 실패하면 사용자에게 보일 이유."""
        match = [x.strip() for x in match_csv.replace("，", ",").replace("\n", ",").split(",") if x.strip()]
        try:
            if rid:
                self.store.update(rid, kind, match, to, field, "", note)
            elif kind == "howto":  # 새 작업 요령: 지금 쓰는 일반 모드 창의 프로그램(과 버전)으로 저장
                t = next((x for x in self.ctl.session.targets if x.generic and not x.web and not x.excel and x.program), None)
                if t is None:
                    return "작업 요령은 [프로그램별 가이드]에서 프로그램을 골라 쓰세요(창이 연결돼 있지 않아도 됩니다)."
                from ..winpick.wininfo import window_version

                self.store.add(kind, [], note=note, app=t.program, by="user", conversation=self.ctl._title,
                               version=window_version(t.hwnd) if t.hwnd else "")
            else:
                self.store.add(kind, match, to=to, field=field, note=note, by="user", conversation=self.ctl._title)
        except RuleError as e:
            return str(e)
        self.refreshRules("")
        return ""

    # ------------------------------------------------------------------ 프로그램별 가이드(F17)
    @Slot(result="QVariantList")
    def programList(self):
        return self.store.programs()

    @Slot(str, result="QVariantList")
    def guideRules(self, app: str):
        rules = [r for r in self.store.all() if r.kind == "howto" and r.app.casefold() == (app or "").casefold()]
        rules.sort(key=lambda r: r.source.get("when", ""), reverse=True)
        return [{"id": r.id, "note": r.note, "version": r.version, "source": _source_text(r.source)} for r in rules]

    @Slot(str, str, str, result=str)
    def saveGuide(self, rid: str, app: str, note: str) -> str:
        """가이드(작업 요령) 저장. 창이 연결돼 있지 않아도 된다(연결돼 있으면 그 창의 버전을 함께 적음). 실패하면 이유."""
        try:
            if rid:
                self.store.update(rid, "howto", [], note=note, by="user")
            else:
                ver = ""
                t = next((x for x in self.ctl.session.targets
                          if x.hwnd and not x.web and (x.program or "").casefold() == (app or "").casefold()), None)
                if t is not None:
                    try:
                        from ..winpick.wininfo import window_version

                        ver = window_version(t.hwnd)
                    except Exception:  # noqa: BLE001
                        ver = ""
                self.store.add("howto", [], note=note, app=app, by="user", conversation=self.ctl._title, version=ver)
        except RuleError as e:
            return str(e)
        self.refreshRules("")
        return ""

    @Slot(str)
    def deleteRule(self, rid: str) -> None:
        if self.store.delete(rid):
            self.refreshRules("")

    @Slot(result="QVariantList")
    def ruleKinds(self):
        return [{"label": KIND_LABEL[k], "kind": k} for k in ("synonym", "value", "note", "howto")]

    @Slot(result="QVariantList")
    def fieldKinds(self):
        return [{"label": a, "kind": b} for a, b in EDITOR_KINDS]

    # ------------------------------------------------------------------ 화면 지도 편집기
    def _client(self):
        t = next((x for x in self.ctl.session.targets if not x.generic), None)
        return t

    @Slot()
    def openEditor(self) -> None:
        t = self._client()
        if t is None:
            self.toast.emit("화면 지도가 있는 프로그램에 연결한 뒤에 쓸 수 있습니다(일반 모드 프로그램은 칸 이름을 저장하지 않습니다).")
            return
        if self._busy:
            return
        self._busy = True

        def work():
            try:
                found = t.client.request("pick_candidates", query=None, kind="any", with_image=True, max_side=1200, limit=300)
                learned = t.client.request("list_learned")["items"]
                self._editorData.emit({"found": found, "learned": learned, "program": t.name}, "")
            except Exception as e:  # noqa: BLE001
                self._editorData.emit(None, "%s: %s" % (type(e).__name__, e))

        threading.Thread(target=work, daemon=True, name="eww-editor").start()

    def _on_editor_data(self, data: Any, err: str) -> None:
        self._busy = False
        if data is None:
            self.toast.emit("편집기를 열지 못했습니다: %s" % err)
            return
        found, img = data["found"], data["found"].get("image")
        cands = [c for c in found["candidates"] if not c.get("secret")]
        out: dict[str, Any] = {"program": data["program"], "scope": found.get("scope"), "learned": data["learned"],
                               "kinds": self.fieldKinds(),
                               "candidates": [{"id": c["id"], "label": c.get("label") or "", "kind": c.get("kind") or "",
                                               "rect": c["rect"], "mapped": bool(c.get("mapped")), "danger": bool(c.get("danger")),
                                               "temp": bool(c.get("temp")), "value": "" if c.get("value") is None else str(c["value"])[:60]}
                                              for c in cands]}
        if img and img.get("png_base64"):
            out["shot"] = {"id": self.ctl.images.put_png(base64.b64decode(img["png_base64"])), "origin": img["origin"],
                           "src_size": img["src_size"], "shown_size": img["shown_size"]}
        self.editorReady.emit(out)

    @Slot(str, str, str, bool)
    def editorSave(self, cid: str, name: str, kind: str, danger: bool) -> None:
        """후보 칸 하나에 이름을 붙여 저장한다(이미 저장한 칸이면 위험 표시만 바꾼다)."""
        t = self._client()
        if t is None or not cid:
            return

        def work():
            try:
                reg = t.client.request("register_temp", id=cid, name=name, kind=kind or None)
                if not reg.get("ok"):
                    self._editorData.emit(None, "저장 실패: %s" % reg.get("message"))
                    return
                saved = t.client.request("persist_temp", name=reg["name"], danger=bool(danger))
                if not saved.get("ok"):
                    self._editorData.emit(None, "저장 실패: %s" % saved.get("message"))
                    return
                self.editorMessage.emit("'%s' 이름을 저장했습니다." % reg["name"])
            except Exception as e:  # noqa: BLE001
                self._editorData.emit(None, "저장 실패: %s" % e)
                return
            self._busy = False
            self.openEditor()

        threading.Thread(target=work, daemon=True, name="eww-editor-save").start()

    @Slot(str)
    def editorForget(self, name: str) -> None:
        t = self._client()
        if t is None:
            return

        def work():
            try:
                res = t.client.request("forget_learned", name=name)
                self.editorMessage.emit("'%s' 이름을 지웠습니다." % name if res.get("ok") else str(res.get("message")))
            except Exception as e:  # noqa: BLE001
                self._editorData.emit(None, "지우기 실패: %s" % e)
                return
            self._busy = False
            self.openEditor()

        threading.Thread(target=work, daemon=True, name="eww-editor-forget").start()
