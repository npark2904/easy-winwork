"""시험용 PDF를 직접 만든다(글자 쪽, 스캔 그림 쪽: jpeg/rgb/gray). 외부 라이브러리 없음."""
import zlib, io, sys
def build_pdf(pages):
    """pages: list of dict(text=str|None, image=(kind, w, h, data)) ; kind 'jpeg'|'rgb'|'gray'"""
    objs = []  # index from 1
    def add(b): objs.append(b); return len(objs)
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []; page_ids=[]
    pages_id = len(objs) + 1 + sum(3 for _ in pages) + 0  # placeholder; recomputed below
    # build page objects first, then pages tree
    pending=[]
    for p in pages:
        content=b""; xobj=b""
        if p.get("image"):
            kind,w,h,data = p["image"]
            if kind=="jpeg":
                img = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n"%(w,h,len(data))+data+b"\nendstream")
            else:
                cs = b"/DeviceRGB" if kind=="rgb" else b"/DeviceGray"
                comp = zlib.compress(data)
                img = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s /BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n"%(w,h,cs,len(comp))+comp+b"\nendstream")
            content += b"q 500 0 0 700 50 50 cm /Im0 Do Q\n"
            xobj = b"/XObject << /Im0 %d 0 R >>" % img
        if p.get("text"):
            content += b"BT /F1 18 Tf 72 720 Td (%s) Tj ET\n" % p["text"].encode("latin-1")
        c = add(b"<< /Length %d >>\nstream\n"%len(content)+content+b"endstream")
        pending.append((c,xobj))
    pid_start = len(objs)+1
    n=len(pending)
    pages_id = pid_start + n
    for c,xobj in pending:
        page_ids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Contents %d 0 R /Resources << /Font << /F1 %d 0 R >> %s >> >>"%(pages_id,c,font,xobj)))
    assert len(objs)+1==pages_id
    add(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R"%i for i in page_ids), n))
    cat = add(b"<< /Type /Catalog /Pages %d 0 R >>"%pages_id)
    out=io.BytesIO(); out.write(b"%PDF-1.4\n"); offs=[]
    for i,o in enumerate(objs,1):
        offs.append(out.tell()); out.write(b"%d 0 obj\n"%i+o+b"\nendobj\n")
    x=out.tell(); out.write(b"xref\n0 %d\n0000000000 65535 f \n"%(len(objs)+1))
    for o in offs: out.write(b"%010d 00000 n \n"%o)
    out.write(b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"%(len(objs)+1,cat,x))
    return out.getvalue()
