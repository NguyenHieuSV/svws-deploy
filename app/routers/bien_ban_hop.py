"""
🎙 BIÊN BẢN HỌP DỰ ÁN (anh Hiếu 04/12/2026, mig 177) — trang điện thoại /hop.

Ghi âm cuộc họp bằng micro điện thoại / máy tính (đăng nhập tài khoản svws-app). Trang tự cắt mỗi ~5 phút một ĐOẠN và gửi
lên ngay (mất sóng thì giữ trên máy, gửi bù); máy chủ lưu đoạn vào kho tệp (B2/R2) và chép lời ở luồng nền
(app/stt_gateway.py, OpenAI). Ghi xong → Claude lập BIÊN BẢN (MOM) + PHÂN TÍCH + KẾ HOẠCH THỰC HIỆN
(app/bien_ban_hop_service.py). Biên bản xem / tải Word / lưu Google Docs vào Shared Drive (DRIVE_BIEN_BAN_FOLDER_ID).
Cũng nhận tệp ghi âm có sẵn (máy ghi âm, điện thoại) — ffmpeg cắt nhỏ trước khi chép lời.

Quyền: dùng chung module du_an — XEM: xem cuộc họp / biên bản / kế hoạch; THAO_TAC: tạo, ghi, sửa, phân tích, lưu Drive;
xóa cuộc họp: người tạo hoặc DUYET trở lên.
"""
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import bien_ban_hop_service as dv, drive_gateway, luu_tru, stt_gateway
from ..audit import ghi_audit
from ..config import settings
from ..database import get_db
from ..models import DuAn, HopCuocHop, HopDoanGhi, HopViec, KhachHang
from ..nhac_viec_service import gio_hien_tai
from ..rbac import THU_BAC, muc_cua, yeu_cau

router = APIRouter(prefix="/hop", tags=["bien_ban_hop"])
MODULE = "du_an"
DOAN_TOI_DA = 200 * 1024 * 1024          # một tệp tải lên (cả buổi họp ghi sẵn) tối đa 200 MB


def _ch(db, ch_id) -> HopCuocHop:
    ch = db.get(HopCuocHop, ch_id)
    if ch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không có cuộc họp này")
    return ch


def _doans(db, ch_id):
    return db.query(HopDoanGhi).filter(HopDoanGhi.cuoc_hop_id == ch_id).order_by(HopDoanGhi.thu_tu).all()


def _viec_cua(db, ch_id):
    return db.query(HopViec).filter(HopViec.cuoc_hop_id == ch_id).order_by(HopViec.id).all()


def _viec_dict(v: HopViec) -> dict:
    return {"id": v.id, "ma_du_an": v.ma_du_an, "cuoc_hop_id": v.cuoc_hop_id, "ma_bien_ban": v.ma_bien_ban,
            "noi_dung": v.noi_dung, "ben": v.ben, "phu_trach": v.phu_trach, "han": v.han.isoformat() if v.han else None,
            "uu_tien": v.uu_tien, "trang_thai": v.trang_thai, "ghi_chu": v.ghi_chu, "can_cu": v.can_cu,
            "qua_han": bool(v.han and v.han < gio_hien_tai().date() and v.trang_thai != "Hoàn thành")}


def _ch_dict(ch: HopCuocHop, doans=None, chi_tiet=False) -> dict:
    d = {"id": ch.id, "ma": ch.ma, "du_an_id": ch.du_an_id, "ma_du_an": ch.ma_du_an, "ten_du_an": ch.ten_du_an,
         "tieu_de": ch.tieu_de, "ngay": ch.ngay.isoformat() if ch.ngay else None, "gio": ch.gio,
         "dia_diem": ch.dia_diem, "chu_tri": ch.chu_tri, "tp_khach_hang": ch.tp_khach_hang, "tp_svws": ch.tp_svws,
         "ten_khach_hang": ch.ten_khach_hang, "trang_thai": ch.trang_thai, "loi_phan_tich": ch.loi_phan_tich,
         "drive_url": drive_gateway.link_google_doc(ch.drive_file_id), "co_phan_tich": bool(ch.phan_tich),
         "drive_thu_muc_url": drive_gateway.link_thu_muc(ch.drive_thu_muc_id),
         "drive_ghi_am_url": drive_gateway.link_tep(ch.drive_ghi_am_id), "drive_ghi_am_doan": ch.drive_ghi_am_doan,
         "drive_loi": ch.drive_loi, "drive_luc": ch.drive_luc.isoformat(timespec="minutes") if ch.drive_luc else None,
         "drive_dang": ch.id in dv._dang_drive}
    if doans is not None:
        d["so_doan"] = len(doans)
        d["thoi_luong_giay"] = sum(int(x.thoi_luong_giay or 0) for x in doans)
    if chi_tiet:
        d["doan"] = [{"id": x.id, "thu_tu": x.thu_tu, "trang_thai": x.trang_thai, "loi": x.loi,
                      "thoi_luong_giay": x.thoi_luong_giay, "kich_thuoc": x.kich_thuoc, "van_ban": x.van_ban,
                      "ten_tep": x.ten_tep} for x in doans]
        d["noi_dung_sua"] = ch.noi_dung_sua
        d["ban_chep_loi"] = dv.ban_chep_loi(ch, doans)
        d["phan_tich"] = ch.phan_tich
    return d


@router.get("/cau-hinh")
def cau_hinh(_nd=Depends(yeu_cau(MODULE, "XEM"))):
    return {"chep_loi": stt_gateway.dang_bat(), "stt_provider": settings.stt_provider, "stt_model": settings.stt_model,
            "phan_tich": bool(settings.anthropic_api_key), "drive": dv.drive_bat(),
            "doan_giay": int(settings.hop_doan_giay or 300), "ffmpeg": stt_gateway.co_ffmpeg()}


@router.get("/du-an")
def ds_du_an(db: Session = Depends(get_db), _nd=Depends(yeu_cau(MODULE, "XEM"))):
    rows = (db.query(DuAn.id, DuAn.ma, DuAn.ten, DuAn.chu_dau_tu, KhachHang.ten)
            .outerjoin(KhachHang, KhachHang.id == DuAn.khach_hang_id)
            .filter(DuAn.ma.isnot(None)).order_by(DuAn.ma).all())
    return [{"id": i, "ma": ma, "ten": ten, "khach_hang": kh or cdt or ""} for i, ma, ten, cdt, kh in rows]


@router.get("/cuoc-hop")
def ds_cuoc_hop(ma_du_an: str | None = None, tu_khoa: str | None = None, trang_thai: str | None = None,
                tu_ngay: date | None = None, den_ngay: date | None = None,
                db: Session = Depends(get_db), _nd=Depends(yeu_cau(MODULE, "XEM"))):
    """📚 Sổ cuộc họp: lọc theo dự án, từ khóa (mã, tiêu đề, khách hàng, dự án, địa điểm, thành phần), trạng thái, khoảng ngày."""
    q = db.query(HopCuocHop)
    if ma_du_an:
        q = q.filter(HopCuocHop.ma_du_an == ma_du_an)
    if trang_thai:
        q = q.filter(HopCuocHop.trang_thai == trang_thai)
    if tu_ngay:
        q = q.filter(HopCuocHop.ngay >= tu_ngay)
    if den_ngay:
        q = q.filter(HopCuocHop.ngay <= den_ngay)
    for tu in (tu_khoa or "").split()[:6]:
        mau = f"%{tu.lower()}%"
        q = q.filter(or_(*[func.lower(func.coalesce(c, "")).like(mau) for c in (
            HopCuocHop.ma, HopCuocHop.tieu_de, HopCuocHop.ten_khach_hang, HopCuocHop.ten_du_an, HopCuocHop.dia_diem,
            HopCuocHop.tp_khach_hang, HopCuocHop.tp_svws, HopCuocHop.chu_tri)]))
    out = []
    for ch in q.order_by(HopCuocHop.ngay.desc(), HopCuocHop.id.desc()).limit(500).all():
        d = _ch_dict(ch, _doans(db, ch.id))
        d["so_viec"] = db.query(func.count(HopViec.id)).filter(HopViec.cuoc_hop_id == ch.id).scalar()
        out.append(d)
    return out


class CuocHopVao(BaseModel):
    du_an_id: int | None = None
    ma_du_an: str | None = None
    ten_du_an: str | None = None
    ten_khach_hang: str | None = None
    tieu_de: str | None = None
    ngay: date | None = None
    gio: str | None = None
    dia_diem: str | None = None
    chu_tri: str | None = None
    tp_khach_hang: str | None = None
    tp_svws: str | None = None


@router.post("/cuoc-hop")
def tao_cuoc_hop(b: CuocHopVao, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ma, ten, kh = (b.ma_du_an or "").strip().upper(), b.ten_du_an, b.ten_khach_hang
    if b.du_an_id:
        da = db.get(DuAn, b.du_an_id)
        if da is None or not da.ma:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Không có dự án này")
        ma, ten = da.ma, ten or da.ten
        if not kh:
            k = db.get(KhachHang, da.khach_hang_id) if da.khach_hang_id else None
            kh = (k.ten if k else None) or da.chu_dau_tu
    if not ma:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chọn dự án hoặc nhập mã dự án")
    stt = (db.query(func.max(HopCuocHop.so_thu_tu)).filter(HopCuocHop.ma_du_an == ma).scalar() or 0) + 1
    luc = gio_hien_tai()
    ch = HopCuocHop(ma=f"{ma}-MOM-{stt:03d}", du_an_id=b.du_an_id, ma_du_an=ma, ten_du_an=ten, so_thu_tu=stt,
                    tieu_de=b.tieu_de, ngay=b.ngay or luc.date(), gio=b.gio or luc.strftime("%H:%M"),
                    dia_diem=b.dia_diem, chu_tri=b.chu_tri, tp_khach_hang=b.tp_khach_hang, tp_svws=b.tp_svws,
                    ten_khach_hang=kh, trang_thai="DANG_GHI", tao_boi=nd.id, tao_luc=luc, cap_nhat_luc=luc)
    db.add(ch)
    db.flush()
    ghi_audit(db, nd.id, "TAO", "hop_cuoc_hop", ch.id, moi={"ma": ch.ma})
    db.commit()
    return _ch_dict(ch, [], chi_tiet=True)


@router.get("/cuoc-hop/{ch_id}")
def chi_tiet(ch_id: int, db: Session = Depends(get_db), _nd=Depends(yeu_cau(MODULE, "XEM"))):
    ch = _ch(db, ch_id)
    d = _ch_dict(ch, _doans(db, ch_id), chi_tiet=True)
    d["viec"] = [_viec_dict(v) for v in _viec_cua(db, ch_id)]
    return d


class CuocHopSua(CuocHopVao):
    noi_dung_sua: str | None = None


@router.patch("/cuoc-hop/{ch_id}")
def sua_cuoc_hop(ch_id: int, b: CuocHopSua, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ch = _ch(db, ch_id)
    du = b.model_dump(exclude_unset=True)
    for k in ("tieu_de", "ngay", "gio", "dia_diem", "chu_tri", "tp_khach_hang", "tp_svws", "ten_khach_hang"):
        if k in du:
            setattr(ch, k, du[k])
    if "noi_dung_sua" in du:                                   # chuỗi rỗng = trở về bản ghép tự động
        ch.noi_dung_sua = (du["noi_dung_sua"] or "").strip() or None
    ch.cap_nhat_luc = gio_hien_tai()
    ghi_audit(db, nd.id, "SUA", "hop_cuoc_hop", ch.id, moi={k: str(v)[:200] for k, v in du.items()})
    db.commit()
    return _ch_dict(ch, _doans(db, ch_id))


@router.delete("/cuoc-hop/{ch_id}")
def xoa_cuoc_hop(ch_id: int, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ch = _ch(db, ch_id)
    if ch.tao_boi != nd.id and THU_BAC.get(muc_cua(db, nd.vai_tro_id, MODULE), 0) < THU_BAC["DUYET"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ người tạo hoặc người duyệt Dự án xóa được cuộc họp")
    for d in _doans(db, ch_id):
        luu_tru.xoa(d.tep)
        db.delete(d)
    db.query(HopViec).filter(HopViec.cuoc_hop_id == ch_id).delete(synchronize_session=False)
    ghi_audit(db, nd.id, "XOA", "hop_cuoc_hop", ch.id, cu={"ma": ch.ma})
    db.delete(ch)
    db.commit()
    return {"ok": True}


@router.post("/cuoc-hop/{ch_id}/doan")
async def gui_doan(ch_id: int, tep: UploadFile = File(...), thu_tu: int | None = Form(None),
                   thoi_luong: int | None = Form(None), db: Session = Depends(get_db),
                   nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """Nhận một đoạn ghi (hoặc cả tệp ghi âm có sẵn). Gửi lại cùng thu_tu (mất sóng, bấm lại) → không tạo trùng."""
    ch = _ch(db, ch_id)
    data = await tep.read()
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đoạn ghi rỗng")
    if len(data) > DOAN_TOI_DA:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Tệp quá 200 MB")
    if thu_tu is not None:
        cu = db.query(HopDoanGhi).filter_by(cuoc_hop_id=ch_id, thu_tu=thu_tu).first()
        if cu is not None:
            return {"id": cu.id, "thu_tu": cu.thu_tu, "trang_thai": cu.trang_thai, "trung": True}
    else:
        thu_tu = (db.query(func.max(HopDoanGhi.thu_tu)).filter(HopDoanGhi.cuoc_hop_id == ch_id).scalar() or 0) + 1
    mime = (tep.content_type or "application/octet-stream")[:80]
    ref = luu_tru.luu(data, "hop", ch_id, tep.filename or f"doan_{thu_tu:03d}.webm", mime)
    d = HopDoanGhi(cuoc_hop_id=ch_id, thu_tu=thu_tu, tep=ref, ten_tep=(tep.filename or "")[:200] or None, mime=mime,
                   kich_thuoc=len(data), thoi_luong_giay=thoi_luong, trang_thai="CHO", so_lan_thu=0,
                   tao_luc=gio_hien_tai())
    db.add(d)
    if ch.trang_thai in ("SAN_SANG", "DA_PHAN_TICH"):
        ch.trang_thai = "CHUYEN_CHU"
    ch.cap_nhat_luc = gio_hien_tai()
    db.commit()
    dv.xep_hang(d.id)
    return {"id": d.id, "thu_tu": d.thu_tu, "trang_thai": d.trang_thai, "trung": False}


@router.post("/cuoc-hop/{ch_id}/ket-thuc-ghi")
def ket_thuc_ghi(ch_id: int, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ch = _ch(db, ch_id)
    if ch.trang_thai == "DANG_GHI":
        ch.trang_thai = "CHUYEN_CHU"
        dv.cap_nhat_trang_thai(db, ch)
        db.commit()
    if dv.can_dong_bo_ghi_am(db, ch):
        dv.xep_drive(ch.id)
    return _ch_dict(ch, _doans(db, ch_id))


@router.post("/cuoc-hop/{ch_id}/chep-lai")
def chep_lai(ch_id: int, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """Chép lại các đoạn bị lỗi (vd vừa điền OPENAI_API_KEY)."""
    ch = _ch(db, ch_id)
    ds = [d for d in _doans(db, ch_id) if d.trang_thai == "LOI"]
    for d in ds:
        d.trang_thai, d.loi = "CHO", None
    if ds and ch.trang_thai in ("SAN_SANG", "DA_PHAN_TICH"):
        ch.trang_thai = "CHUYEN_CHU"
    db.commit()
    for d in ds:
        dv.xep_hang(d.id)
    return {"so_doan": len(ds)}


@router.get("/doan/{doan_id}/tep")
def tai_doan(doan_id: int, db: Session = Depends(get_db), _nd=Depends(yeu_cau(MODULE, "XEM"))):
    d = db.get(HopDoanGhi, doan_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không có đoạn ghi này")
    return luu_tru.phan_hoi_tai(d.tep, d.ten_tep or f"doan_{d.thu_tu:03d}", d.mime)


@router.post("/cuoc-hop/{ch_id}/phan-tich")
def bat_phan_tich(ch_id: int, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ch = _ch(db, ch_id)
    if not settings.anthropic_api_key:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Máy chủ chưa cấu hình ANTHROPIC_API_KEY")
    doans = _doans(db, ch_id)
    if any(d.trang_thai in ("CHO", "DANG") for d in doans):
        raise HTTPException(status.HTTP_409_CONFLICT, "Còn đoạn ghi đang chép lời — chờ xong rồi phân tích")
    if len(dv.ban_chep_loi(ch, doans)) < 40:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chưa có nội dung cuộc họp để phân tích")
    if ch.trang_thai == "DANG_PHAN_TICH" or ch_id in dv._dang_phan_tich:
        raise HTTPException(status.HTTP_409_CONFLICT, "Đang phân tích cuộc họp này")
    ch.trang_thai, ch.loi_phan_tich = "DANG_PHAN_TICH", None
    ghi_audit(db, nd.id, "PHAN_TICH", "hop_cuoc_hop", ch.id)
    db.commit()
    dv.chay_phan_tich_nen(ch_id)
    return {"trang_thai": "DANG_PHAN_TICH"}


@router.get("/cuoc-hop/{ch_id}/bien-ban")
def bien_ban(ch_id: int, dinh_dang: str = "html", db: Session = Depends(get_db), _nd=Depends(yeu_cau(MODULE, "XEM"))):
    ch = _ch(db, ch_id)
    if not ch.phan_tich:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cuộc họp chưa được phân tích")
    viec = _viec_cua(db, ch_id)
    if dinh_dang == "text":
        return {"text": dv.bien_ban_text(ch, viec)}
    html = dv.bien_ban_html(ch, viec)
    if dinh_dang == "doc":
        return Response(html, media_type="application/msword",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(ch.ma)}.doc"})
    return HTMLResponse(html)


@router.post("/cuoc-hop/{ch_id}/drive")
def luu_drive(ch_id: int, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """☁ Đồng bộ ngay lên Drive (chạy nền): thư mục riêng của cuộc họp + tệp ghi âm gộp + biên bản (nếu đã phân tích).
    Bình thường không cần bấm — ghi âm tự lên sau khi chép lời xong, biên bản tự lên sau mỗi lần phân tích."""
    ch = _ch(db, ch_id)
    if not dv.drive_bat():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chưa cấu hình DRIVE_BIEN_BAN_FOLDER_ID / Service Account Drive")
    if ch.trang_thai == "DANG_GHI":
        raise HTTPException(status.HTTP_409_CONFLICT, "Đang ghi âm — dừng ghi rồi mới lưu lên Drive")
    if any(d.trang_thai in ("CHO", "DANG") for d in _doans(db, ch_id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Còn đoạn đang chép lời — ghi âm sẽ tự lên Drive khi xong")
    ch.drive_loi = None
    ghi_audit(db, nd.id, "LUU_DRIVE", "hop_cuoc_hop", ch.id)
    db.commit()
    dv.xep_drive(ch_id, bien_ban=bool(ch.phan_tich))
    return {"dang": True}


# ---------------------------------------------------------------- kế hoạch thực hiện (việc)

@router.get("/viec")
def ds_viec(ma_du_an: str, db: Session = Depends(get_db), _nd=Depends(yeu_cau(MODULE, "XEM"))):
    ds = db.query(HopViec).filter(HopViec.ma_du_an == ma_du_an).all()
    ds.sort(key=lambda v: (v.trang_thai == "Hoàn thành", v.han or date(9999, 1, 1), v.id))
    return [_viec_dict(v) for v in ds]


class ViecVao(BaseModel):
    ma_du_an: str | None = None
    noi_dung: str | None = None
    ben: str | None = None
    phu_trach: str | None = None
    han: date | None = None
    uu_tien: str | None = None
    trang_thai: str | None = None
    ghi_chu: str | None = None


def _kiem_viec(du: dict):
    if "ben" in du and du["ben"] not in dv.BEN:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bên phải là SVWS, Khách hàng hoặc Hai bên")
    if "uu_tien" in du and du["uu_tien"] not in dv.UU_TIEN:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ưu tiên không hợp lệ")
    if "trang_thai" in du and du["trang_thai"] not in dv.TRANG_THAI_VIEC:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Trạng thái không hợp lệ")


@router.post("/viec")
def tao_viec(b: ViecVao, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    du = b.model_dump(exclude_none=True)
    _kiem_viec(du)
    if not (b.ma_du_an or "").strip() or not (b.noi_dung or "").strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cần mã dự án và nội dung công việc")
    luc = gio_hien_tai()
    v = HopViec(ma_du_an=b.ma_du_an.strip(), noi_dung=b.noi_dung.strip(), ben=b.ben or "SVWS", phu_trach=b.phu_trach,
                han=b.han, uu_tien=b.uu_tien or "Trung bình", trang_thai=b.trang_thai or "Chưa làm",
                ghi_chu=b.ghi_chu, tao_luc=luc, cap_nhat_luc=luc)
    db.add(v)
    db.flush()
    ghi_audit(db, nd.id, "TAO", "hop_viec", v.id, moi={"noi_dung": v.noi_dung[:200]})
    db.commit()
    return _viec_dict(v)


@router.patch("/viec/{viec_id}")
def sua_viec(viec_id: int, b: ViecVao, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    v = db.get(HopViec, viec_id)
    if v is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không có việc này")
    du = b.model_dump(exclude_unset=True)
    du.pop("ma_du_an", None)
    _kiem_viec({k: x for k, x in du.items() if x is not None})
    cu = {k: str(getattr(v, k)) for k in du}
    for k, x in du.items():
        if k == "noi_dung" and not (x or "").strip():
            continue
        if k in ("ben", "uu_tien", "trang_thai") and x is None:
            continue
        setattr(v, k, x)
    v.cap_nhat_luc = gio_hien_tai()
    ghi_audit(db, nd.id, "SUA", "hop_viec", v.id, cu=cu, moi={k: str(x) for k, x in du.items()})
    db.commit()
    return _viec_dict(v)


@router.delete("/viec/{viec_id}")
def xoa_viec(viec_id: int, db: Session = Depends(get_db), nd=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    v = db.get(HopViec, viec_id)
    if v is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không có việc này")
    ghi_audit(db, nd.id, "XOA", "hop_viec", v.id, cu={"noi_dung": v.noi_dung[:200]})
    db.delete(v)
    db.commit()
    return {"ok": True}
