"""
🧊 TẠO 3D DESIGN (anh Hiếu 01/12/2026, mig 176) — trang /tao-3d.

Nhập thông số cần thiết → bấm Enter / «Tạo» → máy chủ lắp file 3D Design (HTML offline, chuẩn SVWS-3D-REQ-001) từ một
GÓI MẪU của engine kit → lưu kho tệp + Google Drive tại <DRIVE_3D_DESIGN_FOLDER_ID>/<Mã thiết kế>/:
    <Mã>_Rev<x>.html          file 3D Design (giá trị form đã thành mặc định của bảng thông số)
    <Mã>_Rev<x>.json          dự án — mở lại bằng nút «Mở JSON» trong tool
    <Mã>_Rev<x>_Ghi_chu_AI.md (khi có đọc SOW) tóm tắt SOW, mâu thuẫn, giả định, câu hỏi đề nghị Chủ đầu tư làm rõ
Cách sinh «kết hợp» (anh chọn 01/12/2026): engine kit lắp ngay theo mẫu (vài giây, không tốn API); đính kèm SOW + bật AI
thì Claude đọc SOW điền thêm các thông số SOW nêu rõ (ô người dùng đã nhập luôn được giữ) và soạn ghi chú.
File sinh ra là bản khởi đầu Rev.A theo MẪU — phần công nghệ riêng (chuỗi thiết bị khác mẫu, chữ đặc thù dự án) vẫn
hoàn thiện bằng skill 3D Design trong Claude rồi mới phát hành.

Gói mẫu: zip đóng bằng tools/dong_goi_mau.py của engine kit; CEO / Admin tải lên tại trang (tệp ở kho luu_tru — repo công
khai nên KHÔNG để mã nguồn kit trong repo). Tải lại cùng mã mẫu = bản mới của mẫu (phiên_bản + 1).
Quyền module 'tao_3d': XEM (xem lịch sử, tải file) · THAO_TAC (tạo) · QUAN_TRI (quản lý gói mẫu).
"""
from __future__ import annotations

import json
import os
import threading
import traceback

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import drive_gateway, luu_tru
from .. import tk3d_builder as tb
from ..audit import ghi_audit
from ..database import SessionLocal, get_db
from ..models import NguoiDung, Tk3dLanTao, Tk3dMau
from ..nhac_viec_service import gio_hien_tai
from ..rbac import muc_cua, yeu_cau

router = APIRouter(prefix="/tao-3d", tags=["tao_3d"])
MODULE = "tao_3d"
SOW_TOI_DA = 20 * 1024 * 1024
_TRANG = os.path.join(os.path.dirname(__file__), "..", "..", "static", "tao-3d.html")
_HANG_DOI = threading.BoundedSemaphore(2)          # tối đa 2 lần lắp chạy song song (máy chủ Render nhỏ)
MIME_HTML, MIME_JSON, MIME_MD = "text/html", "application/json", "text/markdown"


# ------------------------------------------------------------------ trang
@router.get("", include_in_schema=False)
@router.get("/", include_in_schema=False)
def trang():
    return FileResponse(_TRANG, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get("/api/cau-hinh")
def cau_hinh(nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")), db: Session = Depends(get_db)):
    goc = drive_gateway.thu_muc_3d()
    return {"drive_bat": bool(goc and drive_gateway.co_khoa()), "drive_thu_muc": drive_gateway.link_thu_muc(goc) if goc else None,
            "service_account": drive_gateway.email_service_account() if goc else None,
            "ai_bat": bool(os.getenv("ANTHROPIC_API_KEY")), "quyen": muc_cua(db, nd.vai_tro_id, MODULE),
            "ho_ten": nd.email}


# ------------------------------------------------------------------ gói mẫu
def _mau_dict(m: Tk3dMau, kem_schema: bool = False) -> dict:
    d = {"id": m.id, "ma": m.ma, "ten": m.ten, "mo_ta": m.mo_ta, "phien_ban": m.phien_ban, "hien": m.hien,
         "kich_thuoc": m.kich_thuoc, "thay_chuoi": m.thay_chuoi or [],
         "so_thong_so": sum(1 for s in (m.schema or []) if "k" in s),
         "dong_goi": (m.meta or {}).get("dong_goi"), "nguon": (m.meta or {}).get("nguon"),
         "cap_nhat_luc": (m.cap_nhat_luc or m.tao_luc).isoformat() if (m.cap_nhat_luc or m.tao_luc) else None}
    if kem_schema:
        d["schema"] = m.schema or []
    return d


@router.get("/api/mau")
def ds_mau(tat_ca: bool = False, nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")), db: Session = Depends(get_db)):
    q = db.query(Tk3dMau)
    if not tat_ca:
        q = q.filter(Tk3dMau.hien.is_(True))
    return [_mau_dict(m) for m in q.order_by(Tk3dMau.ten).all()]


@router.get("/api/mau/{mau_id}")
def xem_mau(mau_id: int, nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")), db: Session = Depends(get_db)):
    m = db.get(Tk3dMau, mau_id)
    if not m:
        raise HTTPException(404, "Không có mẫu này")
    return _mau_dict(m, kem_schema=True)


@router.post("/api/mau")
async def tai_mau(file: UploadFile = File(...), ma: str = Form(""), ten: str = Form(""), mo_ta: str = Form(""),
                  nd: NguoiDung = Depends(yeu_cau(MODULE, "QUAN_TRI")), db: Session = Depends(get_db)):
    data = await file.read()
    try:
        goi = tb.GoiMau(data)
    except tb.LoiGoiMau as e:
        raise HTTPException(400, str(e))
    ma = (ma or goi.meta.get("ma") or "").strip().upper()
    ten = (ten or goi.meta.get("ten") or goi.tieu_de_nguon or ma).strip()
    if not ma or not all(c.isalnum() or c in "-_" for c in ma) or len(ma) > 40:
        raise HTTPException(400, "Mã mẫu chỉ gồm chữ không dấu, số, «-», «_» (≤ 40 ký tự).")
    ref = luu_tru.luu(data, "tk3d_mau", ma, f"{ma}.zip", "application/zip")
    luc = gio_hien_tai()
    m = db.query(Tk3dMau).filter_by(ma=ma).first()
    cu = None
    if m:
        cu = {"phien_ban": m.phien_ban, "duong_dan": m.duong_dan}
        m.phien_ban = (m.phien_ban or 1) + 1
        m.cap_nhat_luc = luc
    else:
        m = Tk3dMau(ma=ma, phien_ban=1, hien=True, nguoi_tao=nd.id, tao_luc=luc)
        db.add(m)
    m.ten, m.mo_ta = ten[:250], (mo_ta or goi.meta.get("mo_ta") or goi.tieu_de_nguon or None)
    m.duong_dan, m.kich_thuoc, m.schema = ref, len(data), goi.schema
    m.thay_chuoi, m.meta = goi.thay_chuoi(), goi.meta
    db.flush()
    ghi_audit(db, nd.id, "CAP_NHAT" if cu else "TAO", "tk3d_mau", m.id, cu=cu,
              moi={"ma": ma, "phien_ban": m.phien_ban, "so_thong_so": len([s for s in goi.schema if "k" in s])})
    db.commit()
    return _mau_dict(m)


@router.put("/api/mau/{mau_id}")
def sua_mau(mau_id: int, payload: dict = Body(...), nd: NguoiDung = Depends(yeu_cau(MODULE, "QUAN_TRI")),
            db: Session = Depends(get_db)):
    m = db.get(Tk3dMau, mau_id)
    if not m:
        raise HTTPException(404, "Không có mẫu này")
    cu = {"ten": m.ten, "hien": m.hien, "thay_chuoi": m.thay_chuoi}
    if "ten" in payload and str(payload["ten"]).strip():
        m.ten = str(payload["ten"]).strip()[:250]
    if "mo_ta" in payload:
        m.mo_ta = (str(payload["mo_ta"] or "").strip() or None)
    if "hien" in payload:
        m.hien = bool(payload["hien"])
    if "thay_chuoi" in payload:
        ds = []
        for t in payload["thay_chuoi"] or []:
            c = str((t or {}).get("cu") or "").strip()
            if c:
                ds.append({"cu": c[:200], "nhan": str(t.get("nhan") or c).strip()[:200]})
        m.thay_chuoi = ds
    m.cap_nhat_luc = gio_hien_tai()
    ghi_audit(db, nd.id, "CAP_NHAT", "tk3d_mau", m.id, cu=cu,
              moi={"ten": m.ten, "hien": m.hien, "thay_chuoi": m.thay_chuoi})
    db.commit()
    return _mau_dict(m)


@router.get("/api/mau/{mau_id}/tai")
def tai_goi_mau(mau_id: int, nd: NguoiDung = Depends(yeu_cau(MODULE, "QUAN_TRI")), db: Session = Depends(get_db)):
    m = db.get(Tk3dMau, mau_id)
    if not m:
        raise HTTPException(404, "Không có mẫu này")
    return luu_tru.phan_hoi_tai(m.duong_dan, f"{m.ma}_v{m.phien_ban}.zip", "application/zip")


# ------------------------------------------------------------------ AI đọc SOW
def _schema_cho_ai(schema: list[dict], bo_qua: set[str]) -> str:
    dong, nhom = [], ""
    for s in schema:
        if "g" in s and "k" not in s:
            nhom = s.get("g") or ""
            dong.append(f"## {nhom}")
            continue
        k = s.get("k")
        if not k or k in bo_qua:
            continue
        ph = [k, s.get("vi") or "", s.get("u") or "", f"mặc định={s.get('def')!r}"]
        if s.get("min") is not None or s.get("max") is not None:
            ph.append(f"khoảng {s.get('min')}…{s.get('max')}")
        if s.get("o"):
            ph.append("chọn một trong: " + " | ".join(map(str, s["o"])))
        dong.append(" · ".join(x for x in ph if x))
    return "\n".join(dong)


_HE_THONG_AI = (
    "Bạn là kỹ sư thiết kế hệ xử lý nước / nước thải / khí thải của Công ty TNHH Giải pháp Kỹ thuật Sóng Việt (SVWS). "
    "Nhiệm vụ: đọc tài liệu yêu cầu của khách (SOW / RFQ / phân tích nước) và điền BẢNG THÔNG SỐ của một mẫu thiết kế "
    "3D Design. Chỉ điền thông số tài liệu NÊU RÕ hoặc suy ra chắc chắn (đổi đơn vị được, vd m³/h × giờ = m³/ngày); "
    "không đoán. Giá trị số phải nằm trong khoảng cho phép; ô chọn phải dùng đúng một chuỗi trong danh sách. "
    "Văn phong tiếng Việt chính quy của doanh nghiệp, câu hỏi gửi khách viết dạng «Đề nghị Quý Chủ đầu tư xác nhận …». "
    "Chỉ trả về MỘT object JSON, không lời dẫn.")


def ai_doc_sow(sow: bytes, sow_ten: str, sow_mime: str, mau: Tk3dMau, nguoi_nhap: dict) -> dict:
    """Claude đọc SOW → {p, nguon, tom_tat, mau_thuan, gia_dinh, cau_hoi, mau_phu_hop, ly_do_mau}. Lỗi → RuntimeError."""
    from svws_registry import registry as rg
    key = os.getenv("ANTHROPIC_API_KEY", "")
    if not key:
        raise RuntimeError("Máy chủ chưa cấu hình ANTHROPIC_API_KEY (Render → Environment) — bỏ chọn «AI đọc SOW» "
                           "để chỉ lắp theo mẫu.")
    try:
        khoi = rg._khoi_file(sow, sow_mime, sow_ten)
    except ValueError as e:
        raise RuntimeError(str(e))
    da_nhap = "\n".join(f"- {k} = {v!r}" for k, v in nguoi_nhap.items()) or "(chưa nhập ô nào)"
    yeu_cau_txt = f"""MẪU THIẾT KẾ: {mau.ten}
Mô tả mẫu: {mau.mo_ta or ''}

THÔNG SỐ NGƯỜI DÙNG ĐÃ NHẬP (giữ nguyên, KHÔNG đề xuất lại):
{da_nhap}

BẢNG THÔNG SỐ CÒN LẠI CỦA MẪU (khoá · nhãn · đơn vị · mặc định · khoảng · lựa chọn):
{_schema_cho_ai(mau.schema or [], set(nguoi_nhap))}

Trả về JSON đúng khuôn:
{{"mau_phu_hop": true/false,
  "ly_do_mau": "một câu: công nghệ trong SOW có khớp chuỗi công nghệ của mẫu không; nếu không thì mẫu nào phù hợp hơn",
  "p": {{"<khoá>": <giá trị>}},
  "nguon": {{"<khoá>": "căn cứ ngắn trong tài liệu (mục / trang / trích ≤ 15 từ)"}},
  "tom_tat": "tóm tắt yêu cầu SOW 5–10 câu",
  "mau_thuan": ["mâu thuẫn / thiếu sót trong tài liệu (lưu lượng, chuẩn xả, công nghệ không đạt mục tiêu…)"],
  "gia_dinh": ["giả định thiết kế SVWS dùng khi tài liệu chưa nêu"],
  "cau_hoi": ["Đề nghị Quý Chủ đầu tư xác nhận …"]}}"""
    try:
        kq = rg._goi_ai_json(key, os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5"),
                             [khoi, {"type": "text", "text": yeu_cau_txt}], 16000, system=_HE_THONG_AI,
                             viec="tao-3d-sow", ma=nguoi_nhap.get("ma", ""))
    except HTTPException as e:
        raise RuntimeError(str(e.detail))
    if not isinstance(kq, dict):
        raise RuntimeError("AI trả lời sai định dạng.")
    kq["p"] = {k: v for k, v in (kq.get("p") or {}).items() if k not in nguoi_nhap}
    return kq


def ghi_chu_md(lan: Tk3dLanTao, mau: Tk3dMau, ai: dict | None, ap_dung: dict, canh_bao: list[str]) -> str:
    def ds(x):
        return "\n".join(f"- {i}" for i in (x or [])) or "- (không có)"
    theo_khoa = {s["k"]: s for s in (mau.schema or []) if "k" in s}
    d = [f"# {lan.ma_thiet_ke} · Rev.{lan.rev} — Ghi chú lập hồ sơ (app Tạo 3D Design)", "",
         f"- Mẫu: **{mau.ten}** (mã {mau.ma}, phiên bản {mau.phien_ban})",
         f"- Tài liệu khách: {lan.sow_ten or '—'}",
         f"- Lập lúc: {lan.tao_luc:%d/%m/%Y %H:%M} (giờ VN)", ""]
    if ai:
        if ai.get("mau_phu_hop") is False:
            d += ["> **CẢNH BÁO: mẫu có thể không phù hợp với SOW.** " + str(ai.get("ly_do_mau") or ""), ""]
        elif ai.get("ly_do_mau"):
            d += [f"Đối chiếu mẫu: {ai.get('ly_do_mau')}", ""]
        d += ["## Tóm tắt yêu cầu", str(ai.get("tom_tat") or "—"), "",
              "## Thông số điền từ tài liệu khách", "| Khoá | Thông số | Giá trị | Căn cứ |", "|---|---|---|---|"]
        for k, v in ap_dung.items():
            s = theo_khoa.get(k, {})
            d.append(f"| {k} | {s.get('vi', '')} | {v} {s.get('u', '') or ''} | {(ai.get('nguon') or {}).get(k, '')} |")
        d += ["", "## Mâu thuẫn / thiếu sót cần lưu ý", ds(ai.get("mau_thuan")), "",
              "## Giả định thiết kế", ds(ai.get("gia_dinh")), "",
              "## Đề nghị Chủ đầu tư làm rõ", ds(ai.get("cau_hoi")), ""]
    if canh_bao:
        d += ["## Cảnh báo khi nhập thông số", ds(canh_bao), ""]
    d += ["---", "File 3D Design lập từ mẫu là bản khởi đầu: rà lại chuỗi công nghệ, Tab 00 (khảo sát) và các nội dung "
          "đặc thù dự án bằng skill 3D Design trước khi phát hành cho Chủ đầu tư."]
    return "\n".join(d)


# ------------------------------------------------------------------ tạo file
def _ghi(db: Session, lan: Tk3dLanTao, **kw):
    for k, v in kw.items():
        setattr(lan, k, v)
    db.commit()


def chay_tao(lan_id: int, sow: bytes | None, sow_mime: str, ghi_de: bool, session_factory=None):
    """Lắp file + lưu. Chạy nền; mọi lỗi ghi vào dòng tk3d_lan_tao (trang_thai = LOI)."""
    db = (session_factory or SessionLocal)()
    lan = None
    try:
        lan = db.get(Tk3dLanTao, lan_id)
        mau = db.get(Tk3dMau, lan.mau_id)
        canh_bao = list(lan.canh_bao or [])
        goc = drive_gateway.thu_muc_3d()
        dung_drive = bool(goc and drive_gateway.co_khoa())
        ten_html = tb.ten_file(lan.ma_thiet_ke, lan.rev)
        thu_muc = None
        if dung_drive:
            _ghi(db, lan, buoc="Kiểm tra thư mục Drive")
            thu_muc = drive_gateway.tim_hoac_tao_thu_muc(lan.ma_thiet_ke, goc)
            if not ghi_de and drive_gateway.tim_tep(ten_html, thu_muc):
                raise RuntimeError(f"Thư mục Drive «{lan.ma_thiet_ke}» đã có {ten_html}. Tăng Rev, hoặc chọn "
                                   f"«Ghi đè nếu đã có Rev này» (Drive giữ bản cũ trong Quản lý phiên bản).")
        else:
            canh_bao.append("Chưa cấu hình DRIVE_3D_DESIGN_FOLDER_ID / Service Account — file chỉ lưu trên app, "
                            "tải về tại lịch sử.")
        _ghi(db, lan, buoc="Mở gói mẫu")
        goi = tb.GoiMau(luu_tru.doc(mau.duong_dan))
        nguoi_nhap = dict(lan.thong_so or {})
        ap_dung_ai: dict = {}
        ai = None
        if lan.dung_ai and sow:
            _ghi(db, lan, buoc="AI đang đọc tài liệu khách (1–3 phút)")
            ai = ai_doc_sow(sow, lan.sow_ten or "sow", sow_mime, mau, nguoi_nhap)
            ap_dung_ai, cb_ai = tb.chuan_hoa_thong_so(goi.schema, ai.get("p") or {})
            canh_bao += [f"AI: {c}" for c in cb_ai]
            if ai.get("mau_phu_hop") is False:
                canh_bao.insert(0, "AI đánh giá mẫu có thể KHÔNG phù hợp SOW: " + str(ai.get("ly_do_mau") or ""))
        p = dict(ap_dung_ai)
        p.update(nguoi_nhap)
        p["ma"], p["rev"] = lan.ma_thiet_ke, lan.rev
        p, _ = tb.chuan_hoa_thong_so(goi.schema, p)
        _ghi(db, lan, buoc="Lắp file 3D Design", ai_ket_qua=ai, canh_bao=canh_bao)
        nguon = {"mau": mau.ma, "phien_ban": mau.phien_ban, "lan_tao": lan.id,
                 "luc": f"{lan.tao_luc:%d/%m/%Y %H:%M}", "ai": bool(ai)}
        html = tb.dung_html(goi, p, None, dict(lan.thay_chuoi or {}), nguon).encode("utf-8")
        day_du = goi.mac_dinh()
        day_du.update(p)
        js = tb.json_du_an(goi, day_du, None).encode("utf-8")
        _ghi(db, lan, buoc="Lưu kho tệp")
        ref_html = luu_tru.luu(html, "tk3d", lan.id, ten_html, MIME_HTML)
        ref_json = luu_tru.luu(js, "tk3d", lan.id, tb.ten_file(lan.ma_thiet_ke, lan.rev, "json"), MIME_JSON)
        _ghi(db, lan, duong_dan_html=ref_html, duong_dan_json=ref_json, kich_thuoc=len(html))
        if dung_drive:
            _ghi(db, lan, buoc="Đẩy lên Google Drive", drive_thu_muc_id=thu_muc)
            mo_ta = f"3D Design {lan.ma_thiet_ke} Rev.{lan.rev} — mẫu {mau.ma} v{mau.phien_ban} — app /tao-3d #{lan.id}"

            def day(data: bytes, ten: str, mime: str) -> str:
                cu = drive_gateway.tim_tep(ten, thu_muc)
                if cu:
                    return drive_gateway.thay_noi_dung(cu, data, mime, mo_ta)
                return drive_gateway.tai_len(data, ten, thu_muc, mime, mo_ta)

            _ghi(db, lan, drive_html_id=day(html, ten_html, MIME_HTML))
            _ghi(db, lan, drive_json_id=day(js, tb.ten_file(lan.ma_thiet_ke, lan.rev, "json"), MIME_JSON))
            if ai:
                md = ghi_chu_md(lan, mau, ai, ap_dung_ai, canh_bao).encode("utf-8")
                _ghi(db, lan, drive_ghi_chu_id=day(md, f"{lan.ma_thiet_ke}_Rev{lan.rev}_Ghi_chu_AI.md", MIME_MD))
        _ghi(db, lan, trang_thai="XONG", buoc="Hoàn tất", canh_bao=canh_bao, xong_luc=gio_hien_tai())
    except Exception as e:                                                   # noqa: BLE001
        msg = str(e) if isinstance(e, (RuntimeError, ValueError, tb.LoiGoiMau, FileNotFoundError)) \
            else f"{type(e).__name__}: {e}"
        print("[TAO_3D]", traceback.format_exc()[-1500:])
        try:
            db.rollback()
            if lan is not None:
                _ghi(db, lan, trang_thai="LOI", loi=msg[:2000], xong_luc=gio_hien_tai())
        except Exception as e2:                                              # noqa: BLE001
            print(f"[TAO_3D] không ghi được lỗi: {e2}")
    finally:
        db.close()


def _chay_nen(*a):
    with _HANG_DOI:
        chay_tao(*a)


def _lan_dict(x: Tk3dLanTao, chi_tiet: bool = False) -> dict:
    lk = drive_gateway.link_tep
    d = {"id": x.id, "ma_thiet_ke": x.ma_thiet_ke, "rev": x.rev, "du_an": x.du_an, "mau_ma": x.mau_ma,
         "mau_phien_ban": x.mau_phien_ban, "dung_ai": x.dung_ai, "sow_ten": x.sow_ten, "trang_thai": x.trang_thai,
         "buoc": x.buoc, "loi": x.loi, "canh_bao": x.canh_bao or [], "kich_thuoc": x.kich_thuoc,
         "co_file": bool(x.duong_dan_html),
         "drive_thu_muc": drive_gateway.link_thu_muc(x.drive_thu_muc_id) if x.drive_thu_muc_id else None,
         "drive_html": lk(x.drive_html_id), "drive_json": lk(x.drive_json_id), "drive_ghi_chu": lk(x.drive_ghi_chu_id),
         "tao_luc": x.tao_luc.isoformat() if x.tao_luc else None,
         "xong_luc": x.xong_luc.isoformat() if x.xong_luc else None, "nguoi_tao": x.nguoi_tao}
    if chi_tiet:
        d.update(thong_so=x.thong_so or {}, thay_chuoi=x.thay_chuoi or {}, ai_ket_qua=x.ai_ket_qua)
    return d


@router.post("/api/tao")
async def tao(mau_id: int = Form(...), thong_so: str = Form("{}"), thay_chuoi: str = Form("{}"),
              dung_ai: bool = Form(False), ghi_de: bool = Form(False), sow: UploadFile | None = File(None),
              nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC")), db: Session = Depends(get_db)):
    mau = db.get(Tk3dMau, mau_id)
    if not mau or not mau.hien:
        raise HTTPException(404, "Không có mẫu này (hoặc mẫu đã ẩn)")
    try:
        vao = json.loads(thong_so or "{}")
        thay = json.loads(thay_chuoi or "{}")
        assert isinstance(vao, dict) and isinstance(thay, dict)
    except (ValueError, AssertionError):
        raise HTTPException(400, "Dữ liệu thông số không hợp lệ")
    p, canh_bao = tb.chuan_hoa_thong_so(mau.schema or [], vao)
    ma = str(p.get("ma") or vao.get("ma") or "").strip()
    rev = str(p.get("rev") or vao.get("rev") or "A").strip().upper()
    try:
        tb.kiem_ma_rev(ma, rev)
    except ValueError as e:
        raise HTTPException(400, str(e))
    p["ma"], p["rev"] = ma, rev
    hop_le = {t["cu"] for t in (mau.thay_chuoi or [])}
    thay = {c: str(m).strip()[:300] for c, m in thay.items() if c in hop_le and str(m or "").strip()}
    sow_data, sow_ten, sow_mime = None, None, ""
    if sow is not None and sow.filename:
        sow_data = await sow.read()
        if len(sow_data) > SOW_TOI_DA:
            raise HTTPException(400, "Tài liệu SOW quá lớn (> 20 MB) — tách bớt trang / nén lại.")
        sow_ten, sow_mime = sow.filename[:250], sow.content_type or ""
    if dung_ai and not sow_data:
        raise HTTPException(400, "Bật «AI đọc SOW» thì phải đính kèm tài liệu của khách.")
    lan = Tk3dLanTao(mau_id=mau.id, mau_ma=mau.ma, mau_phien_ban=mau.phien_ban, ma_thiet_ke=ma, rev=rev,
                     du_an=str(p.get("duAn") or "")[:300] or None, thong_so=p, thay_chuoi=thay,
                     dung_ai=bool(dung_ai and sow_data), sow_ten=sow_ten, canh_bao=canh_bao, trang_thai="DANG_CHAY",
                     buoc="Đang xếp hàng", nguoi_tao=nd.id, tao_luc=gio_hien_tai())
    db.add(lan)
    db.flush()
    ghi_audit(db, nd.id, "TAO", "tk3d_lan_tao", lan.id,
              moi={"ma": ma, "rev": rev, "mau": mau.ma, "ai": lan.dung_ai, "so_thong_so": len(p)})
    db.commit()
    threading.Thread(target=_chay_nen, args=(lan.id, sow_data, sow_mime, bool(ghi_de)), daemon=True).start()
    return _lan_dict(lan)


@router.get("/api/lan")
def lich_su(ma: str = "", gioi_han: int = 50, nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")),
            db: Session = Depends(get_db)):
    q = db.query(Tk3dLanTao)
    if ma.strip():
        q = q.filter(Tk3dLanTao.ma_thiet_ke.ilike(f"%{ma.strip()}%"))
    return [_lan_dict(x) for x in q.order_by(Tk3dLanTao.id.desc()).limit(max(1, min(gioi_han, 200))).all()]


@router.get("/api/lan/{lan_id}")
def xem_lan(lan_id: int, nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")), db: Session = Depends(get_db)):
    x = db.get(Tk3dLanTao, lan_id)
    if not x:
        raise HTTPException(404, "Không có lần tạo này")
    return _lan_dict(x, chi_tiet=True)


@router.get("/api/lan/{lan_id}/{loai}")
def tai_file(lan_id: int, loai: str, nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")), db: Session = Depends(get_db)):
    x = db.get(Tk3dLanTao, lan_id)
    if not x or loai not in ("html", "json"):
        raise HTTPException(404, "Không có tệp này")
    ref = x.duong_dan_html if loai == "html" else x.duong_dan_json
    if not ref:
        raise HTTPException(404, "Lần tạo này chưa có tệp")
    return luu_tru.phan_hoi_tai(ref, tb.ten_file(x.ma_thiet_ke, x.rev, loai), MIME_HTML if loai == "html" else MIME_JSON)
