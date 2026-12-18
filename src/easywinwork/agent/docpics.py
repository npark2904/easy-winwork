"""첨부 문서 속 그림 목록·꺼내기(doc/specs/attachments.md '문서 속 그림 보기').

docx·xlsx·pptx·hwpx(압축 파일 속 XML)와 html·mht(메일·브라우저가 저장한 웹 문서)에서 **그림만** 찾아 위치와 함께 목록으로 만들고,
요청받은 그림의 바이트를 꺼낸다. 오피스가 없는 PC에서도 되고(압축 파일 읽기만) 새 패키지가 없다.

- 도표(chart XML)·SmartArt는 그림이 아니다: 목록에 위치와 읽을 부분 이름만 적는다(값은 `run_python`으로 읽는다).
- 문서 안 EMF·WMF는 Windows GDI+(ctypes, `gdiplus.dll`)로 PNG로 바꾼다(`metafile_to_png`). Qt가 읽는 형식(bmp·tif·ico·svg)은
  앱이 넣어 주는 변환 함수(`attach_store.AttachmentStore.to_png`)가 바꾼다.
- 첨부는 믿을 수 없는 파일이다: 그림 하나 20MB·목록 200개·XML 8MB 상한, 압축 항목은 상한까지만 읽고(헤더의 크기를 믿지 않는다),
  경로 조작('..'·절대 경로)은 무시한다. 압축을 디스크에 풀지 않는다(항목 이름을 파일 이름으로 쓰지 않는다).
"""
from __future__ import annotations

import base64
import html as _html
import posixpath
import re
import struct
import sys
import threading
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, unquote_to_bytes

MAX_PIC_BYTES = 20 * 1024 * 1024   # 그림 하나
MAX_LIST = 200                      # 문서 하나에서 목록에 올리는 그림 수
MAX_TOTAL = 200 * 1024 * 1024       # 한 번의 목록·보기에서 읽는 바이트 합계(그림 머리·XML·꺼낸 그림)
MAX_XML = 8 * 1024 * 1024           # XML 한 부분
MAX_ZIP_ENTRIES = 50_000
HEAD_BYTES = 65536                  # 크기를 알아내려고 읽는 그림 앞부분
MAX_SIBLINGS = 50                   # html 옆 폴더에서 같이 옮기는 그림 파일 수
AI_FORMATS = ("png", "jpeg", "gif", "webp")  # AI가 받는 그림 형식
MIME = {"png": "image/png", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}
EXT_OF = {"png": ".png", "jpeg": ".jpg", "gif": ".gif", "webp": ".webp", "bmp": ".bmp", "tiff": ".tif", "ico": ".ico",
          "svg": ".svg", "emf": ".emf", "wmf": ".wmf"}
FMT_OF_EXT = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".jfif": "jpeg", ".gif": "gif", ".webp": "webp", ".bmp": "bmp",
              ".tif": "tiff", ".tiff": "tiff", ".ico": "ico", ".svg": "svg", ".emf": "emf", ".wmf": "wmf", ".dib": "bmp"}
PIC_EXTS = tuple(FMT_OF_EXT)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PICNS = "{http://schemas.openxmlformats.org/drawingml/2006/picture}"
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
DGM = "{http://schemas.openxmlformats.org/drawingml/2006/diagram}"
V = "{urn:schemas-microsoft-com:vml}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
XDR = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
PIC_TAGS = (PICNS + "pic", P + "pic", XDR + "pic")

DOC_PIC_EXT = {".docx", ".xlsx", ".pptx", ".hwpx", ".html", ".htm", ".mht", ".mhtml"}


class PicError(ValueError):
    """사용자·AI에게 그대로 보여 줄 수 있는 한국어 메시지."""


# ------------------------------------------------------------------------------------------------ 그림 형식·크기
def sniff(b: bytes) -> str | None:
    """그림 바이트의 앞부분으로 형식을 알아낸다(확장자는 믿지 않는다)."""
    h = b[:600]
    if h[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if h[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if h[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if h[:4] == b"RIFF" and h[8:12] == b"WEBP":
        return "webp"
    if h[:2] == b"BM" and len(h) >= 26:
        return "bmp"
    if h[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if h[:4] == b"\x00\x00\x01\x00":
        return "ico"
    if len(h) >= 44 and h[:4] == b"\x01\x00\x00\x00" and h[40:44] == b" EMF":
        return "emf"
    if h[:4] == b"\xd7\xcd\xc6\x9a" or (h[:2] in (b"\x01\x00", b"\x02\x00") and h[2:4] == b"\x09\x00" and len(h) >= 18):
        return "wmf"
    low = h.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if low.startswith(b"<svg") or (low.startswith(b"<?xml") and b"<svg" in h.lower()):
        return "svg"
    return None


def image_size(b: bytes, fmt: str | None = None) -> tuple[int, int] | None:
    """앞부분 바이트로 (가로, 세로)를 읽는다. 모르면 None."""
    fmt = fmt or sniff(b)
    try:
        if fmt == "png" and len(b) >= 24:
            return struct.unpack(">II", b[16:24])
        if fmt == "gif" and len(b) >= 10:
            return struct.unpack("<HH", b[6:10])
        if fmt == "bmp" and len(b) >= 26:
            w, h = struct.unpack("<ii", b[18:26])
            return abs(w), abs(h)
        if fmt == "jpeg":
            i = 2
            while i + 9 < len(b):
                if b[i] != 0xFF:
                    i += 1
                    continue
                m = b[i + 1]
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", b[i + 5:i + 9])
                    return w, h
                i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
            return None
        if fmt == "webp" and len(b) >= 30:
            kind = b[12:16]
            if kind == b"VP8X":
                return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
            if kind == b"VP8 ":
                return struct.unpack("<HH", b[26:30])[0] & 0x3FFF, struct.unpack("<HH", b[26:30])[1] & 0x3FFF
            if kind == b"VP8L":
                v = int.from_bytes(b[21:25], "little")
                return (v & 0x3FFF) + 1, ((v >> 14) & 0x3FFF) + 1
        if fmt == "ico" and len(b) >= 8:
            return (b[6] or 256), (b[7] or 256)
        if fmt == "emf" and len(b) >= 24:
            l, t, r, bt = struct.unpack("<iiii", b[8:24])
            if r > l and bt > t:
                return r - l + 1, bt - t + 1
            fl, ft, fr, fb = struct.unpack("<iiii", b[24:40])  # 0.01mm
            return max(1, round((fr - fl) * 96 / 2540)), max(1, round((fb - ft) * 96 / 2540))
        if fmt == "wmf" and b[:4] == b"\xd7\xcd\xc6\x9a" and len(b) >= 16:
            l, t, r, bt, inch = struct.unpack("<hhhhH", b[6:16])
            if inch:
                return max(1, round((r - l) * 96 / inch)), max(1, round((bt - t) * 96 / inch))
        if fmt == "tiff" and len(b) >= 16:
            le = b[:2] == b"II"
            e = "<" if le else ">"
            off = struct.unpack(e + "I", b[4:8])[0]
            if off + 2 > len(b):
                return None
            n = struct.unpack(e + "H", b[off:off + 2])[0]
            w = h = None
            for k in range(min(n, 64)):
                ent = b[off + 2 + 12 * k:off + 14 + 12 * k]
                if len(ent) < 12:
                    break
                tag, typ = struct.unpack(e + "HH", ent[:4])
                if tag in (256, 257):
                    v = struct.unpack(e + ("H" if typ == 3 else "I"), ent[8:10] if typ == 3 else ent[8:12])[0]
                    if tag == 256:
                        w = v
                    else:
                        h = v
            return (w, h) if w and h else None
    except (struct.error, ValueError, IndexError):
        return None
    return None


# ------------------------------------------------------------------------------------------------ 목록 자료형
@dataclass
class Pic:
    no: int
    fmt: str            # png·jpeg·gif·webp·bmp·tiff·ico·svg·emf·wmf, 모르면 '?'
    name: str           # 문서 안 파일 이름(정리됨)
    size: int           # 바이트(모르면 0)
    where: str          # 위치 설명
    loader: Callable[[], bytes]
    dims: tuple[int, int] | None = None
    note: str = ""      # '인터넷 주소(가져오지 않음)' 등


@dataclass
class Chart:
    where: str
    part: str           # 압축 파일 안 부분 이름(run_python으로 읽는다)
    kind: str = "도표"  # 도표 | SmartArt


@dataclass
class PicList:
    pics: list[Pic] = field(default_factory=list)
    charts: list[Chart] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    truncated: bool = False
    _closer: Callable[[], None] | None = None

    def close(self) -> None:
        if self._closer:
            try:
                self._closer()
            except Exception:  # noqa: BLE001
                pass
            self._closer = None

    def render(self, att_no: int, name: str) -> str:
        if not self.pics and not self.charts:
            return "첨부%d «%s»에는 그림이 없습니다.%s" % (att_no, name, "".join(" " + n for n in self.notes))
        lines = ["첨부%d «%s» 속 그림 %d개%s:" % (att_no, name, len(self.pics), "(최대 %d개까지만 올림)" % MAX_LIST if self.truncated else "")]
        for p in self.pics:
            dim = "%d×%d" % p.dims if p.dims else "크기 모름"
            kb = ("%dKB" % max(1, round(p.size / 1024))) if p.size else "?"
            lines.append("  그림%d %s %s %s %s — %s%s" % (p.no, p.name, p.fmt.upper() if p.fmt != "?" else "형식 모름", dim, kb, p.where,
                                                     " (%s)" % p.note if p.note else ""))
        for c in self.charts:
            lines.append("  %s(그림 아님): %s — 값은 run_python으로 %s에서 읽기" % (c.kind, c.where, c.part))
        lines.extend("  참고: " + n for n in self.notes)
        return "\n".join(lines)


def _clean(s: str, limit: int = 30) -> str:
    s = re.sub(r"[\x00-\x1f\x7f«»]+", " ", s or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def _safe_member(name: str) -> str | None:
    """압축 항목·관계 대상 이름을 정리한다. 경로 조작('..', 절대 경로, 드라이브)이면 None."""
    n = name.replace("\\", "/")
    if n.startswith("/"):
        n = n.lstrip("/")
    n = posixpath.normpath(n)
    if n.startswith("..") or n.startswith("/") or ":" in n or n in (".", ""):
        return None
    return n


def _fmt_from_name(name: str) -> str:
    return FMT_OF_EXT.get(posixpath.splitext(name)[1].lower(), "?")


# ------------------------------------------------------------------------------------------------ 압축 문서(OOXML·hwpx)
class _Pkg:
    def __init__(self, z: zipfile.ZipFile):
        self.z = z
        infos = z.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise PicError("압축 파일 안의 항목이 너무 많아(%d개) 읽지 않습니다." % len(infos))
        self.info = {}
        for i in infos:
            n = _safe_member(i.filename)
            if n is not None and not i.is_dir():
                self.info.setdefault(n, i)
        self.budget = MAX_TOTAL
        self.lst = PicList()
        self.claimed: set[str] = set()   # 어느 위치에서든 목록에 오른 그림 항목
        self.skipped_external = 0

    def read(self, name: str, limit: int) -> bytes:
        info = self.info.get(name)
        if info is None:
            raise PicError("문서 안에 없는 부분입니다: %s" % name)
        with self.z.open(info) as f:
            data = f.read(limit + 1)  # 헤더의 크기를 믿지 않고 상한까지만 읽는다
        if len(data) > limit:
            raise PicError("%s이(가) 상한(%dMB)을 넘어 읽지 않았습니다." % (name, limit // 1048576))
        return data

    def xml(self, name: str):
        if name not in self.info:
            return None
        info = self.info[name]
        if info.file_size > MAX_XML:
            self.lst.notes.append("%s이(가) 너무 커서(%dMB 넘음) 읽지 않았습니다." % (posixpath.basename(name), MAX_XML // 1048576))
            return None
        data = self.read(name, MAX_XML)
        self.budget -= len(data)
        if self.budget < 0:
            raise PicError("문서가 너무 커서(읽은 양 상한 %dMB) 더 읽지 않습니다." % (MAX_TOTAL // 1048576))
        if b"<!DOCTYPE" in data[:3000] or b"<!ENTITY" in data:
            self.lst.notes.append("%s: DTD가 있는 XML은 읽지 않습니다." % posixpath.basename(name))
            return None
        try:
            return ET.fromstring(data)
        except ET.ParseError:
            self.lst.notes.append("%s: XML이 깨져 읽지 못했습니다." % posixpath.basename(name))
            return None

    def rels(self, part: str) -> dict[str, tuple[str | None, str]]:
        """part의 관계: {id: (대상 항목 이름 또는 None(바깥·잘못된 이름), 종류)}."""
        rp = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
        root = self.xml(rp)
        out: dict[str, tuple[str | None, str]] = {}
        if root is None:
            return out
        base = posixpath.dirname(part)
        for r in root.iter(REL + "Relationship"):
            rid, tgt, typ = r.get("Id"), r.get("Target") or "", (r.get("Type") or "").rsplit("/", 1)[-1]
            if not rid:
                continue
            if (r.get("TargetMode") or "").lower() == "external":
                out[rid] = (None, typ)
                continue
            t = tgt.replace("\\", "/")
            full = t.lstrip("/") if t.startswith("/") else posixpath.join(base, t)
            out[rid] = (_safe_member(full), typ)
        return out

    def add_pic(self, member: str, where: str, note: str = "") -> bool:
        """압축 항목을 그림으로 목록에 올린다. 상한이면 False."""
        if len(self.lst.pics) >= MAX_LIST:
            self.lst.truncated = True
            return False
        info = self.info.get(member)
        if info is None:
            self.lst.notes.append("%s: 문서 안에 그림 파일이 없습니다(연결이 끊김)" % posixpath.basename(member))
            return True
        self.claimed.add(member)
        fmt, dims, head = _fmt_from_name(member), None, b""
        try:
            with self.z.open(info) as f:
                head = f.read(HEAD_BYTES)
            fmt = sniff(head) or fmt
            dims = image_size(head, fmt)
        except Exception:  # noqa: BLE001
            pass
        big = info.file_size > MAX_PIC_BYTES
        self.lst.pics.append(Pic(len(self.lst.pics) + 1, fmt, _clean(posixpath.basename(member), 60), info.file_size, where,
                                 lambda m=member: self.read(m, MAX_PIC_BYTES), dims, "20MB가 넘어 볼 수 없음" if big else note))
        return True

    def media_names(self) -> list[str]:
        return sorted(n for n in self.info if re.search(r"(^|/)(media|BinData)/[^/]+$", n) and _fmt_from_name(n) != "?")


def _descr(el) -> str:
    for c in el.iter():
        if c.tag.endswith("}cNvPr") and c.get("descr"):
            return _clean(c.get("descr"), 30)
    return ""


def _scan(pkg: _Pkg, scope, rels: dict, where, fb_ids: set, seen: set, dedupe: set | None = None, charts_seen: set | None = None) -> None:
    """한 부분(또는 한 문단) 안의 그림·도표를 문서 순서로 목록에 올린다. where는 위치 글(함수 또는 글)."""
    def place(extra: str = "", count: bool = True) -> str:
        w = where(count) if callable(where) else where
        return w + (", " + extra if extra else "")

    def add(rid: str | None, extra: str, el) -> None:
        if not rid:
            return
        tgt, _typ = rels.get(rid, (None, ""))
        if rid not in rels:
            return
        if tgt is None:
            pkg.skipped_external += 1
            return
        if dedupe is not None:
            if tgt in dedupe:
                return
            dedupe.add(tgt)
        note = "도표·도형의 대체 그림" if id(el) in fb_ids else ""
        pkg.add_pic(tgt, place(extra), note)

    for el in scope.iter():
        tag = el.tag
        if tag in PIC_TAGS:
            if id(el) in seen:
                continue
            seen.add(id(el))
            d = _descr(el)
            for b in el.iter(A + "blip"):
                seen.add(id(b))
                add(b.get(R + "embed") or b.get(R + "link"), ("설명 «%s»" % d) if d else "", b)
        elif tag == A + "blip":
            if id(el) not in seen:
                seen.add(id(el))
                add(el.get(R + "embed") or el.get(R + "link"), "도형 채우기 그림", el)
        elif tag == V + "imagedata":
            rid = el.get(R + "id") or el.get(R + "pict")
            if rid and id(el) not in seen:
                seen.add(id(el))
                add(rid, "", el)
        elif tag == C + "chart" and el.get(R + "id"):
            tgt, _ = rels.get(el.get(R + "id"), (None, ""))
            if tgt and (charts_seen is None or tgt not in charts_seen):
                if charts_seen is not None:
                    charts_seen.add(tgt)
                pkg.lst.charts.append(Chart(place("", False), tgt, "도표"))
        elif tag == DGM + "relIds" and el.get(R + "dm"):
            tgt, _ = rels.get(el.get(R + "dm"), (None, ""))
            if tgt and (charts_seen is None or tgt not in charts_seen):
                if charts_seen is not None:
                    charts_seen.add(tgt)
                pkg.lst.charts.append(Chart(place("", False), tgt, "SmartArt"))


def _fallback_ids(root) -> set:
    ids: set = set()
    for f in root.iter(MC + "Fallback"):
        ids.update(id(e) for e in f.iter())
    return ids


def _col_letters(n: int) -> str:
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _scan_docx(pkg: _Pkg) -> None:
    parts = ["word/document.xml"] + sorted(n for n in pkg.info if re.fullmatch(r"word/(header|footer)\d*\.xml", n))
    if "word/document.xml" not in pkg.info:
        pkg.lst.notes.append("word/document.xml이 없는 문서입니다.")
        return
    charts_seen: set = set()
    for part in parts:
        root = pkg.xml(part)
        if root is None:
            continue
        rels = pkg.rels(part)
        fb = _fallback_ids(root)
        seen: set = set()
        state = {"n": 0, "prev": ""}
        base_where = "본문" if part == "word/document.xml" else "머리글·바닥글(%s)" % posixpath.basename(part)

        def where(count: bool = True, state=state, base_where=base_where) -> str:
            if count:
                state["n"] += 1
            head = "%s %d번째 그림" % (base_where, state["n"]) if count else base_where
            return "%s, 앞 문단 «%s»" % (head, state["prev"]) if state["prev"] else "%s, 앞에 글 없음" % head

        for p in root.iter(W + "p"):
            _scan(pkg, p, rels, where, fb, seen, charts_seen=charts_seen)
            txt = _clean("".join(t.text or "" for t in p.iter(W + "t")))
            if txt:
                state["prev"] = txt
        _scan(pkg, root, rels, "본문 문단 밖", fb, seen, charts_seen=charts_seen)  # 문단에 못 묶인 그림(드묾)
    for m in pkg.media_names():
        if m not in pkg.claimed and m.startswith("word/"):
            pkg.add_pic(m, "위치 모름")


def _scan_pptx(pkg: _Pkg) -> None:
    pres = pkg.xml("ppt/presentation.xml")
    slides: list[str] = []
    if pres is not None:
        rels = pkg.rels("ppt/presentation.xml")
        for sid in pres.iter(P + "sldId"):
            tgt = rels.get(sid.get(R + "id"), (None, ""))[0]
            if tgt and tgt in pkg.info:
                slides.append(tgt)
    if not slides:
        slides = sorted((n for n in pkg.info if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                        key=lambda x: int(re.search(r"(\d+)\.xml$", x).group(1)))
    charts_seen: set = set()
    for i, part in enumerate(slides, 1):
        root = pkg.xml(part)
        if root is None:
            continue
        _scan(pkg, root, pkg.rels(part), "슬라이드 %d" % i, _fallback_ids(root), set(), charts_seen=charts_seen)
    dedupe: set = set()
    for part in sorted(n for n in pkg.info if re.fullmatch(r"ppt/(slideLayouts|slideMasters)/[^/]+\.xml", n)):
        root = pkg.xml(part)
        if root is not None:
            _scan(pkg, root, pkg.rels(part), "슬라이드 서식(마스터·레이아웃, 여러 슬라이드에 반복될 수 있음)", _fallback_ids(root), set(), dedupe)
    for m in pkg.media_names():
        if m not in pkg.claimed and m.startswith("ppt/"):
            pkg.add_pic(m, "위치 모름")


def _scan_xlsx(pkg: _Pkg) -> None:
    wb = pkg.xml("xl/workbook.xml")
    if wb is None:
        pkg.lst.notes.append("xl/workbook.xml이 없는 문서입니다.")
        return
    wrels = pkg.rels("xl/workbook.xml")
    sheets = wb.find(S + "sheets")
    charts_seen: set = set()
    for s in (list(sheets) if sheets is not None else []):
        sname = _clean(s.get("name") or "", 40)
        part = wrels.get(s.get(R + "id"), (None, ""))[0]
        if not part or part not in pkg.info:
            continue
        srels = pkg.rels(part)
        sroot = pkg.xml(part)
        if sroot is not None:
            bg = sroot.find(S + "picture")
            if bg is not None and bg.get(R + "id") in srels and srels[bg.get(R + "id")][0]:
                pkg.add_pic(srels[bg.get(R + "id")][0], "시트 '%s' 배경 그림" % sname)
        for rid, (tgt, typ) in srels.items():
            if typ != "drawing" or not tgt:
                continue
            droot = pkg.xml(tgt)
            if droot is None:
                continue
            drels = pkg.rels(tgt)
            fb = _fallback_ids(droot)
            seen: set = set()
            for anchor in list(droot):
                frm = anchor.find(XDR + "from")
                cell = "칸 위치 없음"
                if frm is not None:
                    try:
                        cell = "%s%d칸" % (_col_letters(int(frm.find(XDR + "col").text)), int(frm.find(XDR + "row").text) + 1)
                    except (AttributeError, ValueError, TypeError):
                        pass
                _scan(pkg, anchor, drels, "시트 '%s' %s" % (sname, cell), fb, seen, charts_seen=charts_seen)
    for m in pkg.media_names():
        if m not in pkg.claimed and m.startswith("xl/"):
            pkg.add_pic(m, "위치 모름(셀 안 그림일 수 있음)")


def _scan_hwpx(pkg: _Pkg) -> None:
    items: dict[str, str] = {}
    hpf = pkg.xml("Contents/content.hpf")
    if hpf is not None:
        for it in hpf.iter():
            if it.tag.endswith("}item") and it.get("id") and it.get("href"):
                m = _safe_member("Contents/" + it.get("href")) if not it.get("href").startswith(("BinData", "/")) else _safe_member(it.get("href"))
                if m:
                    items[it.get("id")] = m
    n = 0
    for part in sorted((x for x in pkg.info if re.fullmatch(r"Contents/section\d+\.xml", x)), key=lambda x: int(re.search(r"(\d+)\.xml$", x).group(1))):
        root = pkg.xml(part)
        if root is None:
            continue
        for el in root.iter():
            if el.tag.endswith("}img") and el.get("binaryItemIDRef"):
                n += 1
                ref = el.get("binaryItemIDRef")
                tgt = items.get(ref)
                if tgt is None:  # 목록에 없으면 BinData 아래에서 이름으로 찾는다
                    cands = [m for m in pkg.info if m.startswith("BinData/") and posixpath.splitext(posixpath.basename(m))[0] == ref]
                    tgt = cands[0] if cands else None
                if tgt:
                    pkg.add_pic(tgt, "본문 %d번째 그림(%s)" % (n, posixpath.basename(part)))
    for m in pkg.media_names():
        if m not in pkg.claimed and m.startswith("BinData/"):
            pkg.add_pic(m, "위치 모름")


# ------------------------------------------------------------------------------------------------ html·mht
_TAG_RE = re.compile(r"<img\b[^>]*>|<svg\b[\s\S]*?</svg\s*>", re.I)
_ATTR_RE = re.compile(r"""([A-Za-z_:][\w:.-]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
_DATA_RE = re.compile(r"^data:([^;,]*)((?:;[^,]*)*),", re.I | re.S)


def _attrs(tag: str) -> dict:
    return {m.group(1).lower(): _html.unescape(m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4)))
            for m in _ATTR_RE.finditer(tag[:4000])}


def html_items(text: str, limit: int = 1000) -> list[tuple[str, str, str]]:
    """html 글에서 그림 자리를 문서 순서로: (종류 'img'|'svg', src 또는 svg 글, alt)."""
    out = []
    for m in _TAG_RE.finditer(text):
        s = m.group(0)
        if s[:4].lower() == "<svg":
            out.append(("svg", s, ""))
        else:
            a = _attrs(s)
            out.append(("img", (a.get("src") or a.get("data-src") or "").strip(), a.get("alt", "")))
        if len(out) >= limit:
            break
    return out


def _rel_from_src(src: str) -> str | None:
    """html의 상대 경로 그림 주소 → 안전한 상대 경로(없으면 None)."""
    if not src or src.startswith(("#", "//")) or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", src) or src.startswith(("/", "\\")):
        return None
    rel = unquote(re.split(r"[?#]", src, 1)[0]).replace("\\", "/")
    n = posixpath.normpath(rel)
    if n.startswith("..") or n.startswith("/") or ":" in n or n in (".", ""):
        return None
    return n


def decode_data_url(src: str) -> tuple[bytes, str] | None:
    """data: 주소를 (바이트, MIME)으로. 상한을 넘거나 잘못되면 None."""
    m = _DATA_RE.match(src)
    if not m:
        return None
    body = src[m.end():]
    if len(body) > MAX_PIC_BYTES * 4 // 3 + 16:
        raise PicError("20MB가 넘는 그림이라 열지 않습니다.")
    if ";base64" in m.group(2).lower():
        try:
            data = base64.b64decode(re.sub(r"\s+", "", unquote(body)), validate=False)
        except Exception as e:  # noqa: BLE001
            raise PicError("base64 그림이 깨졌습니다.") from e
    else:
        data = unquote_to_bytes(body)
    if len(data) > MAX_PIC_BYTES:
        raise PicError("20MB가 넘는 그림이라 열지 않습니다.")
    return data, (m.group(1) or "").lower()


def _read_bounded(path: Path, limit: int = MAX_PIC_BYTES) -> bytes:
    with open(path, "rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise PicError("20MB가 넘는 그림이라 열지 않습니다.")
    return data


def _remote(src: str) -> bool:
    return bool(re.match(r"^(https?:)?//", src, re.I)) or src.lower().startswith(("ftp:", "file:"))


def _build_html(text: str, resolver: Callable[[str], tuple[str, object]], budget: list) -> PicList:
    """resolver(src) -> ('bytes', 바이트) | ('file', Path) | ('remote', None) | ('missing', None). 문서 순서대로 목록을 만든다."""
    lst = PicList()
    n_img = 0
    for kind, val, alt in html_items(text):
        if len(lst.pics) >= MAX_LIST:
            lst.truncated = True
            break
        n_img += 1
        label = "본문 %d번째 그림" % n_img if kind == "img" else "본문 %d번째(인라인 svg 도형)" % n_img
        if alt:
            label += ", alt «%s»" % _clean(alt)
        no = len(lst.pics) + 1
        if kind == "svg":
            data = val.encode("utf-8", "replace")
            lst.pics.append(Pic(no, "svg", "svg%d" % no, len(data), label, lambda d=data: d, None, "인라인 svg"))
            continue
        try:
            if val.lower().startswith("data:"):
                got = decode_data_url(val)
                if got is None:
                    raise PicError("data 주소를 읽지 못함")
                data = got[0]
                budget[0] -= len(data)
                if budget[0] < 0:
                    lst.notes.append("읽은 양 상한(%dMB)이라 나머지 그림은 올리지 않았습니다." % (MAX_TOTAL // 1048576))
                    break
                fmt = sniff(data[:600]) or "?"
                lst.pics.append(Pic(no, fmt, "data%d%s" % (no, EXT_OF.get(fmt, "")), len(data), label, lambda d=data: d, image_size(data[:HEAD_BYTES], fmt), "문서에 담긴 그림"))
                continue
        except PicError as e:
            lst.pics.append(Pic(no, "?", "data%d" % no, 0, label, _raiser(str(e)), None, str(e)))
            continue
        how, payload = resolver(val)
        if how == "bytes":
            data = payload  # type: ignore[assignment]
            fmt = sniff(data[:600]) or _fmt_from_name(val)
            lst.pics.append(Pic(no, fmt, _clean(posixpath.basename(val.split("?")[0]), 60) or "pic%d" % no, len(data), label, lambda d=data: d,
                                image_size(data[:HEAD_BYTES], fmt)))
        elif how == "file":
            p = Path(payload)  # type: ignore[arg-type]
            try:
                with open(p, "rb") as f:
                    head = f.read(HEAD_BYTES)
                size = p.stat().st_size
            except OSError:
                head, size = b"", 0
            fmt = sniff(head) or _fmt_from_name(p.name)
            lst.pics.append(Pic(no, fmt, _clean(p.name, 60), size, label, lambda q=p: _read_bounded(q), image_size(head, fmt),
                                "20MB가 넘어 볼 수 없음" if size > MAX_PIC_BYTES else ""))
        elif how == "remote":
            lst.pics.append(Pic(no, "?", "인터넷 주소", 0, label, _raiser("인터넷 주소의 그림은 가져오지 않습니다."), None, "인터넷 주소(가져오지 않음)"))
        else:
            lst.pics.append(Pic(no, "?", _clean(val, 40) or "src 없음", 0, label, _raiser("그림 파일이 첨부에 없습니다(문서에 담기지 않았고 옆 폴더에서도 찾지 못함)."), None,
                                "파일 없음(문서에 담기지 않음)"))
    return lst


def _raiser(msg: str) -> Callable[[], bytes]:
    def f() -> bytes:
        raise PicError(msg)
    return f


def _html_resolver(base_dir: Path | None) -> Callable[[str], tuple[str, object]]:
    root = None
    try:
        root = base_dir.resolve() if base_dir is not None and base_dir.is_dir() else None
    except OSError:
        root = None

    def res(src: str):
        if _remote(src):
            return "remote", None
        rel = _rel_from_src(src)
        if rel is None or root is None:
            return "missing", None
        try:
            p = (root / rel).resolve()
            if root not in p.parents or not p.is_file():
                return "missing", None
        except OSError:
            return "missing", None
        return "file", p
    return res


def _decode_html(raw: bytes) -> str:
    from .attachments import _decode

    return _decode(raw)


def _scan_html(path: Path, base_dir: Path | None) -> PicList:
    raw = _read_bounded(path, 24 * 1024 * 1024)
    return _build_html(_decode_html(raw), _html_resolver(base_dir), [MAX_TOTAL])


def _scan_mht(path: Path) -> PicList:
    import email
    import email.policy

    raw = _read_bounded(path, 24 * 1024 * 1024)
    msg = email.message_from_bytes(raw, policy=email.policy.compat32)
    html_text = None
    by_cid: dict[str, bytes] = {}
    by_loc: dict[str, bytes] = {}
    order: list[tuple[str, bytes]] = []
    for i, part in enumerate(msg.walk()):
        if i > 2000:
            break
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        loc = (part.get("Content-Location") or "").strip()
        cid = (part.get("Content-ID") or "").strip().strip("<>")
        if ctype == "text/html" and html_text is None:
            payload = part.get_payload(decode=True) or b""
            cs = part.get_content_charset() or ""
            try:
                html_text = payload.decode(cs or "utf-8", "replace")
            except LookupError:
                html_text = payload.decode("utf-8", "replace")
        elif ctype.startswith("image/") or (_fmt_from_name(loc.split("?")[0]) != "?" and ctype in ("application/octet-stream", "application/x-msmetafile")):
            payload = part.get_payload(decode=True) or b""
            if len(payload) > MAX_PIC_BYTES:
                continue
            if cid:
                by_cid[cid] = payload
            if loc:
                by_loc[loc] = payload
            order.append((loc or cid or "pic", payload))

    used: set[int] = set()

    def res(src: str):
        got = None
        if src.lower().startswith("cid:"):
            got = by_cid.get(unquote(src[4:]).strip("<>"))
        if got is None:
            got = by_loc.get(src)
        if got is None and src:
            bn = posixpath.basename(re.split(r"[?#]", src, 1)[0])
            for k, v in by_loc.items():
                if bn and posixpath.basename(re.split(r"[?#]", k, 1)[0]) == bn:
                    got = v
                    break
        if got is not None:
            used.add(id(got))
            return "bytes", got
        return ("remote", None) if _remote(src) else ("missing", None)

    budget = [MAX_TOTAL]
    lst = _build_html(html_text or "", res, budget) if html_text is not None else PicList()
    for name, data in order:  # 본문이 가리키지 않는 그림 부분도 목록에 올린다
        if id(data) in used or len(lst.pics) >= MAX_LIST:
            continue
        fmt = sniff(data[:600]) or _fmt_from_name(name.split("?")[0])
        lst.pics.append(Pic(len(lst.pics) + 1, fmt, _clean(posixpath.basename(re.split(r"[?#]", name, 1)[0]), 60) or "pic", len(data),
                            "위치 모름(본문이 가리키지 않는 첨부 그림)", lambda d=data: d, image_size(data[:HEAD_BYTES], fmt)))
    return lst


# ------------------------------------------------------------------------------------------------ 바깥에서 쓰는 함수
def open_list(path: Path, base_dir: Path | None = None) -> PicList:
    """문서(docx·xlsx·pptx·hwpx·html·mht) 속 그림 목록. 쓰고 나면 close()를 부른다. 못 읽으면 PicError."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext in (".html", ".htm"):
        return _scan_html(path, base_dir)
    if ext in (".mht", ".mhtml"):
        return _scan_mht(path)
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise PicError("압축 문서를 열지 못했습니다(%s)." % type(e).__name__) from e
    try:
        pkg = _Pkg(z)
        {".docx": _scan_docx, ".pptx": _scan_pptx, ".xlsx": _scan_xlsx, ".hwpx": _scan_hwpx}[ext](pkg)
    except Exception:
        z.close()
        raise
    if pkg.skipped_external:
        pkg.lst.notes.append("바깥 파일·잘못된 경로에 연결된 그림 %d개는 가져오지 않습니다." % pkg.skipped_external)
    pkg.lst._closer = z.close
    return pkg.lst


def count_media(z: zipfile.ZipFile) -> int:
    """목록 정보용: 압축 문서의 media·BinData 아래 그림 파일 수(내용은 읽지 않는다)."""
    n = 0
    for i in z.infolist():
        if re.search(r"(^|/)(media|BinData)/[^/]+$", i.filename) and _fmt_from_name(i.filename) != "?":
            n += 1
    return n


def html_summary(raw: bytes) -> str:
    """목록 정보용: html·mht의 그림 수(내용을 해석하지 않고 글자만 센다)."""
    low = raw.lower()
    n_img = low.count(b"<img")
    n_svg = low.count(b"<svg")
    n_data = low.count(b"data:image/")
    s = "그림 자리 %d개" % n_img
    if n_data:
        s += "(문서에 담긴 것 약 %d개)" % n_data
    if n_svg:
        s += ", 인라인 svg %d개" % n_svg
    return s


def copy_html_siblings(src_html: Path, dest_dir: Path) -> int:
    """첨부 html이 가리키는 **옆 폴더의 그림 파일**을 작업 폴더로 옮긴다(상대 경로 그대로, 그림 확장자·20MB·50개·합계 200MB까지).
    인터넷 주소·드라이브·'..' 경로는 옮기지 않는다. 옮긴 개수."""
    src_html = Path(src_html)
    base = src_html.parent.resolve()
    text = _decode_html(_read_bounded(src_html, 24 * 1024 * 1024))
    n, total = 0, 0
    done: set[str] = set()
    for kind, val, _alt in html_items(text):
        if kind != "img":
            continue
        rel = _rel_from_src(val)
        if not rel or rel in done or posixpath.splitext(rel)[1].lower() not in PIC_EXTS:
            continue
        done.add(rel)
        try:
            p = (base / rel).resolve()
            if base not in p.parents or not p.is_file():
                continue
            size = p.stat().st_size
            if size > MAX_PIC_BYTES or total + size > MAX_TOTAL:
                continue
            dest = dest_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(_read_bounded(p))
        except (OSError, PicError):
            continue
        total += size
        n += 1
        if n >= MAX_SIBLINGS:
            break
    return n


# ------------------------------------------------------------------------------------------------ EMF·WMF → PNG (Windows GDI+)
_gdip_lock = threading.Lock()


def metafile_to_png(data: bytes, max_side: int = 1600) -> bytes:
    """EMF·WMF 바이트를 Windows GDI+로 흰 바탕 PNG로 그린다. 못 하면 PicError(그림 한 장만 실패, 프로그램은 계속)."""
    if sys.platform != "win32":
        raise PicError("EMF·WMF 변환은 Windows에서만 됩니다.")
    if len(data) > MAX_PIC_BYTES or len(data) < 20:
        raise PicError("EMF·WMF 크기가 맞지 않습니다.")
    import ctypes
    from ctypes import byref, c_int, c_uint, c_void_p

    from .attachments import _png

    with _gdip_lock:
        try:
            gdip = ctypes.WinDLL("gdiplus")
            shl = ctypes.WinDLL("shlwapi")
        except OSError as e:
            raise PicError("GDI+를 불러오지 못했습니다.") from e

        class _Startup(ctypes.Structure):
            _fields_ = [("GdiplusVersion", ctypes.c_uint32), ("DebugEventCallback", c_void_p),
                        ("SuppressBackgroundThread", c_int), ("SuppressExternalCodecs", c_int)]

        class _BitmapData(ctypes.Structure):
            _fields_ = [("Width", c_uint), ("Height", c_uint), ("Stride", c_int), ("PixelFormat", c_int),
                        ("Scan0", c_void_p), ("Reserved", c_void_p)]

        class _Rect(ctypes.Structure):
            _fields_ = [("X", c_int), ("Y", c_int), ("Width", c_int), ("Height", c_int)]

        shl.SHCreateMemStream.argtypes = [ctypes.c_char_p, c_uint]
        shl.SHCreateMemStream.restype = c_void_p
        f = gdip
        f.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(_Startup), c_void_p]
        f.GdiplusShutdown.argtypes = [ctypes.c_size_t]
        f.GdipCreateMetafileFromStream.argtypes = [c_void_p, ctypes.POINTER(c_void_p)]
        f.GdipGetImageWidth.argtypes = [c_void_p, ctypes.POINTER(c_uint)]
        f.GdipGetImageHeight.argtypes = [c_void_p, ctypes.POINTER(c_uint)]
        f.GdipCreateBitmapFromScan0.argtypes = [c_int, c_int, c_int, c_int, c_void_p, ctypes.POINTER(c_void_p)]
        f.GdipGetImageGraphicsContext.argtypes = [c_void_p, ctypes.POINTER(c_void_p)]
        f.GdipGraphicsClear.argtypes = [c_void_p, c_uint]
        f.GdipSetSmoothingMode.argtypes = [c_void_p, c_int]
        f.GdipSetTextRenderingHint.argtypes = [c_void_p, c_int]
        f.GdipDrawImageRectI.argtypes = [c_void_p, c_void_p, c_int, c_int, c_int, c_int]
        f.GdipBitmapLockBits.argtypes = [c_void_p, ctypes.POINTER(_Rect), c_uint, c_int, ctypes.POINTER(_BitmapData)]
        f.GdipBitmapUnlockBits.argtypes = [c_void_p, ctypes.POINTER(_BitmapData)]
        f.GdipDeleteGraphics.argtypes = [c_void_p]
        f.GdipDisposeImage.argtypes = [c_void_p]

        token = ctypes.c_size_t()
        si = _Startup(1, None, 0, 0)
        if f.GdiplusStartup(byref(token), byref(si), None) != 0:
            raise PicError("GDI+를 시작하지 못했습니다.")
        stream = mf = bmp = g = None
        try:
            stream = shl.SHCreateMemStream(data, len(data))
            if not stream:
                raise PicError("그림을 메모리에 올리지 못했습니다.")
            h = c_void_p()
            if f.GdipCreateMetafileFromStream(stream, byref(h)) != 0 or not h.value:
                raise PicError("EMF·WMF 형식이 올바르지 않습니다.")
            mf = h
            w, hh = c_uint(), c_uint()
            f.GdipGetImageWidth(mf, byref(w))
            f.GdipGetImageHeight(mf, byref(hh))
            if w.value < 1 or hh.value < 1 or w.value > 100000 or hh.value > 100000:
                raise PicError("EMF·WMF의 크기를 알 수 없습니다.")
            k = min(1.0, max_side / max(w.value, hh.value))
            W, H = max(1, round(w.value * k)), max(1, round(hh.value * k))
            PF24 = 0x00021808
            b = c_void_p()
            if f.GdipCreateBitmapFromScan0(W, H, 0, PF24, None, byref(b)) != 0 or not b.value:
                raise PicError("그림 바탕을 만들지 못했습니다.")
            bmp = b
            gg = c_void_p()
            if f.GdipGetImageGraphicsContext(bmp, byref(gg)) != 0:
                raise PicError("그리기 도구를 만들지 못했습니다.")
            g = gg
            f.GdipGraphicsClear(g, 0xFFFFFFFF)
            f.GdipSetSmoothingMode(g, 4)
            f.GdipSetTextRenderingHint(g, 4)
            if f.GdipDrawImageRectI(g, mf, 0, 0, W, H) != 0:
                raise PicError("EMF·WMF를 그리지 못했습니다.")
            bd = _BitmapData()
            if f.GdipBitmapLockBits(bmp, byref(_Rect(0, 0, W, H)), 1, PF24, byref(bd)) != 0:
                raise PicError("그린 그림을 읽지 못했습니다.")
            try:
                stride = bd.Stride
                buf = ctypes.string_at(bd.Scan0, abs(stride) * H) if stride > 0 else b""
            finally:
                f.GdipBitmapUnlockBits(bmp, byref(bd))
            if not buf:
                raise PicError("그린 그림의 줄 방향을 처리하지 못했습니다.")
            rows = bytearray()
            for y in range(H):
                row = bytearray(buf[y * stride:y * stride + W * 3])
                row[0::3], row[2::3] = row[2::3], row[0::3]  # BGR → RGB
                rows += row
            return _png(W, H, 3, bytes(rows))
        finally:
            if g is not None:
                f.GdipDeleteGraphics(g)
            if bmp is not None:
                f.GdipDisposeImage(bmp)
            if mf is not None:
                f.GdipDisposeImage(mf)
            if stream:
                try:
                    vt = ctypes.cast(ctypes.cast(stream, ctypes.POINTER(c_void_p))[0], ctypes.POINTER(c_void_p))
                    ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)(vt[2])(stream)  # IStream::Release
                except Exception:  # noqa: BLE001
                    pass
            f.GdiplusShutdown(token)
