"""
⏱ CHẤM CÔNG THEO TÁC VỤ BẰNG ẢNH (anh Hiếu 29/11/2026, mig 173) — trang điện thoại /cham-cong.

Nhân viên đăng nhập bằng tài khoản svws-app (KHÔNG cần tài khoản Claude), thấy các việc đã được giao (bảng giao_viec,
CEO / Admin giao), chụp ảnh lúc BẮT ĐẦU và KẾT THÚC từng phiên làm việc.
  • Giờ do MÁY CHỦ chốt (giờ VN) ngay khi nhận ảnh — đổi đồng hồ điện thoại không đổi được giờ công.
  • Ảnh được đóng dấu giờ + họ tên + tên việc PHÍA MÁY CHỦ (app/dong_dau_anh.py), lưu kho tệp luu_tru (B2/R2).
  • Kèm GPS nếu điện thoại cho phép; «tuổi ảnh» (lúc gửi − lúc chụp, theo chính điện thoại): quá 5 phút → cảnh báo,
    quá 30 phút → TỪ CHỐI (chỉ nhận ảnh chụp trực tiếp; 30' chừa cho công trường sóng yếu).
  • ☁ GOOGLE DRIVE (anh Hiếu 30/11/2026): B2 vẫn là kho chính; mỗi ảnh được CHÉP THÊM lên Drive (app/drive_gateway.py)
    theo thư mục «Tháng › Ngày › Nhân viên», chạy nền sau khi chấm công — Drive lỗi không chặn chấm công, ảnh chưa chép
    được đẩy bù ở lần chấm công kế tiếp hoặc bằng nút «Đẩy ảnh còn thiếu lên Drive» (CEO / Admin).
  • Mỗi người chỉ 1 phiên đang mở; một việc làm nhiều ngày = nhiều phiên.
Quyền:
  • Mọi tài khoản có hồ sơ nhân viên: chấm công cho việc của CHÍNH MÌNH, xem ảnh của mình.
  • Quản lý (CEO / ADMIN hoặc mức DUYET trở lên ở module nhan_su): xem bảng chấm công mọi người, ảnh, xuất Excel.
  • CEO / ADMIN: hủy một phiên (để nhân viên chụp lại). Giao việc dùng sẵn POST /nhan-su/giao-viec.
  • NHÂN VIÊN TỰ NHẬP VIỆC (anh Hiếu 29/11/2026): POST /cham-cong-anh/viec tạo dòng giao_viec giao cho CHÍNH MÌNH
    (nguoi_giao = tài khoản của mình → nhãn «Tự nhập» ở bảng chấm công / Excel). Việc tự nhập dùng chung mọi nơi như việc
    được giao (báo cáo ngày, % tiến độ…); không nhắn Chat cho chính mình. Xóa được khi CHƯA chấm phiên nào.
  • NHÂN VIÊN TỰ ĐĂNG KÝ (anh Hiếu 29/11/2026): POST /cham-cong-anh/dang-ky (không cần đăng nhập) — họ tên, EMAIL, mật khẩu,
    mã NV, chức danh, SĐT → bảng dang_ky_nhan_vien chờ duyệt. CEO / Admin duyệt (chọn vai trò; gắn hồ sơ nhân viên có sẵn
    hoặc tạo mới) → mới có tài khoản đăng nhập. Mật khẩu chỉ lưu dạng băm bcrypt.
  • KẾ HOẠCH & BÁO CÁO TRONG NGÀY (anh Hiếu 01/12/2026, mig 174): chụp BẮT ĐẦU kèm mục tiêu + giờ dự kiến từ… đến…;
    chụp KẾT THÚC kèm % hoàn thành mục tiêu trong ngày + tự đánh giá; quản lý chấm sao 1–5 + nhận xét
    (POST /cham-cong-anh/{id}/danh-gia). Hôm sau làm tiếp = phiên mới, báo cáo lại từ đầu.
  • 🔗 NỐI APP CHÍNH (anh Hiếu 01/12/2026, mig 175 — app/cham_cong_anh_cong.py): mỗi lần chụp tự ghi giờ vào / ra sang
    bảng cham_cong và tăng ca (ngoài 8–17h thứ 2–7 / Chủ nhật / ngày lễ) sang Working time ở trạng thái CHỜ DUYỆT.
    Ngày lễ quản lý ở bảng ngay_le (GET/POST/DELETE /cham-cong-anh/ngay-le).
"""
import io
import time as _time
from datetime import date, datetime, time, timedelta

import threading

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session
from pydantic import BaseModel

from .. import cham_cong_anh_cong as cong, drive_gateway, luu_tru
from ..audit import ghi_audit
from ..database import get_db
from ..deps import lay_nguoi_dung_hien_tai, nhan_vien_id_cua
from ..dong_dau_anh import dong_dau
from ..models import BaoCaoNgay, ChamCong, ChamCongAnh, DangKyNhanVien, GiaoViec, NgayLe, NguoiDung, NhanVien, VaiTro
from ..security import bam_mat_khau
from ..nhac_viec_service import gio_hien_tai
from ..rbac import THU_BAC, muc_cua

router = APIRouter(prefix="/cham-cong-anh", tags=["cham_cong_anh"])
MODULE = "nhan_su"
ANH_TOI_DA = 15 * 1024 * 1024
TUOI_ANH_CANH_BAO = 300          # giây: ảnh chụp trước lúc gửi quá 5 phút → cảnh báo «không chụp tức thời»
TUOI_ANH_TOI_DA = 1800           # giây: quá 30 phút → TỪ CHỐI (anh Hiếu 29/11/2026: chừa 30' cho công trường sóng yếu)
TUOI_ANH_LUI_GIO = 60            # giây: ảnh gửi trễ từ 1 phút (mất sóng, app giữ ảnh chờ gửi) → giờ ghi nhận lùi về lúc chụp
GPS_KEM = 200                    # mét


def _ma_vt(nd) -> str:
    return (nd.vai_tro.ma if getattr(nd, "vai_tro", None) else "").upper()


def _la_quan_ly(db: Session, nd) -> bool:
    if _ma_vt(nd) in ("CEO", "ADMIN"):
        return True
    return THU_BAC.get(muc_cua(db, nd.vai_tro_id, MODULE), 0) >= THU_BAC["DUYET"]


def _can_quan_ly(db, nd):
    if not _la_quan_ly(db, nd):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ quản lý (CEO / Admin / duyệt Nhân sự) xem được bảng chấm công")


def _nv_cua(db: Session, nd) -> NhanVien | None:
    nv_id = nhan_vien_id_cua(db, nd.id)
    return db.get(NhanVien, nv_id) if nv_id else None


def _nv_bat_buoc(db, nd) -> NhanVien:
    nv = _nv_cua(db, nd)
    if nv is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tài khoản chưa gắn hồ sơ nhân viên — báo CEO / Admin gắn trước")
    return nv


def _gps(vi_do, kinh_do, sai_so):
    try:
        la, lo = (float(vi_do), float(kinh_do)) if vi_do not in (None, "") and kinh_do not in (None, "") else (None, None)
    except (TypeError, ValueError):
        la = lo = None
    if la is None or not (-90 <= la <= 90 and -180 <= lo <= 180):
        return None, None, None
    try:
        ss = int(round(float(sai_so))) if sai_so not in (None, "") else None
    except (TypeError, ValueError):
        ss = None
    return la, lo, ss


def _tuoi(v):
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _kiem_tuoi_anh(v) -> int | None:
    """Ảnh phải chụp trong vòng 30 phút trước lúc gửi (theo chính điện thoại: lúc gửi − lúc chụp), quá thì từ chối."""
    t = _tuoi(v)
    if t is not None and t > TUOI_ANH_TOI_DA:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Ảnh chụp cách đây {round(t / 60)} phút — chỉ nhận ảnh chụp trực tiếp trong vòng "
                            f"{TUOI_ANH_TOI_DA // 60} phút. Chụp lại ảnh mới.")
    return t


async def _doc_anh(anh: UploadFile) -> bytes:
    ct = (anh.content_type or "").lower()
    if ct and not ct.startswith("image/"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ nhận tệp ảnh")
    data = await anh.read()
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ảnh trống — chụp lại")
    if len(data) > ANH_TOI_DA:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ảnh quá 15 MB")
    return data


def _luc_chup(nhan: datetime, tuoi: int | None, san: datetime | None = None) -> datetime:
    """Giờ ghi nhận = giờ MÁY CHỦ nhận ảnh. Ảnh gửi trễ ≥ 1 phút (mất sóng, app giữ ảnh chờ gửi) → lùi về lúc chụp
    = lúc nhận − tuổi ảnh (tuổi đo bằng chính đồng hồ điện thoại: lúc gửi − lúc chụp, nên chỉnh giờ máy không lệch).
    Không lùi quá 30 phút và không lùi trước mốc `san` (vd giờ bắt đầu phiên / giờ kết thúc phiên trước)."""
    if tuoi is None or tuoi < TUOI_ANH_LUI_GIO:
        return nhan
    luc = nhan - timedelta(seconds=min(tuoi, TUOI_ANH_TOI_DA))
    return max(luc, san) if san is not None else luc


def _dong_dau(data: bytes, loai: str, luc: datetime, nv: NhanVien, ten_viec: str, gps, them: str | None = None,
              nhan: datetime | None = None) -> bytes:
    dong = [f"{'BẮT ĐẦU' if loai == 'bd' else 'KẾT THÚC'}  {luc:%d/%m/%Y %H:%M:%S} (GMT+7)",
            f"{nv.ho_ten}{' · ' + nv.ma if nv.ma else ''} — {ten_viec}",
            *([them] if them else []),
            *([f"Mất sóng: máy chủ nhận lúc {nhan:%H:%M:%S}, gửi trễ {round((nhan - luc).total_seconds() / 60)} phút"]
              if nhan is not None and nhan != luc else []),
            "SVWS · giờ máy chủ" + (f" · GPS {gps[0]:.5f}, {gps[1]:.5f}" + (f" ±{gps[2]} m" if gps[2] is not None else "")
                                    if gps[0] is not None else " · không có GPS")]
    try:
        return dong_dau(data, dong, (255, 122, 122) if loai == "bd" else (111, 216, 246))
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


def _gio(v, ten) -> str:
    s = (v or "").strip()
    try:
        hh, mm = s.split(":")[:2]
        hh, mm = int(hh), int(mm)
        assert 0 <= hh <= 23 and 0 <= mm <= 59
    except Exception:                                         # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Nhập {ten} (giờ:phút)")
    return f"{hh:02d}:{mm:02d}"


def _ke_hoach(muc_tieu, gio_tu, gio_den) -> tuple[str, str, str]:
    mt = (muc_tieu or "").strip()[:1000]
    if len(mt) < 3:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập mục tiêu hoàn thành công việc hôm nay")
    tu, den = _gio(gio_tu, "giờ dự kiến bắt đầu"), _gio(gio_den, "giờ dự kiến kết thúc")
    if den == tu:                                          # đến < từ = ca qua đêm (vd 22:00 → 06:00 hôm sau)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Giờ dự kiến kết thúc phải khác giờ bắt đầu")
    return mt, tu, den


def _phan_tram(v) -> int:
    try:
        p = int(round(float(v)))
    except (TypeError, ValueError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập % hoàn thành mục tiêu trong ngày (0–100)")
    if not 0 <= p <= 100:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "% hoàn thành phải từ 0 đến 100")
    return p


def _canh_bao(r: ChamCongAnh) -> list[str]:
    cb = []
    for nhan, tuoi, la, ss in (("bắt đầu", r.bd_tuoi_anh, r.bd_vi_do, r.bd_sai_so),
                               ("kết thúc", r.kt_tuoi_anh, r.kt_vi_do, r.kt_sai_so)):
        if nhan == "kết thúc" and r.ket_thuc_luc is None:
            continue
        if tuoi is not None and tuoi > TUOI_ANH_CANH_BAO:
            cb.append(f"Ảnh {nhan} chụp trước khi gửi {round(tuoi / 60)} phút — giờ tính theo lúc chụp")
        if la is None:
            cb.append(f"Không có GPS lúc {nhan}")
        elif ss is not None and ss > GPS_KEM:
            cb.append(f"GPS lúc {nhan} kém chính xác (±{ss} m)")
    return cb


def _phut(r: ChamCongAnh):
    return round((r.ket_thuc_luc - r.bat_dau_luc).total_seconds() / 60) if r.ket_thuc_luc else None


def _tc_cua(r, tcm):
    """tcm: {id phiên NV làm theo ca: kết quả tang_ca_theo_ca} → trả map dùng cho cong.ot_phien (None = NV thường)."""
    return tcm if tcm is not None and r.id in tcm else None


def _tang_ca(r: ChamCongAnh, le, tcm: dict | None = None) -> list[dict]:
    """Giờ tăng ca ĐƯỢC TÍNH của phiên (chỉ phần trong khung giờ đã đăng ký), làm tròn khối 15 phút."""
    t = cong.phut_tang_ca_phien(r, le or (), _tc_cua(r, tcm))
    return [{"loai": k, "ten": cong.TEN_OT[k], "gio": cong._gio_tron(v)} for k, v in t.items() if cong._gio_tron(v) > 0]


def _khong_dk(r: ChamCongAnh, le, tcm: dict | None = None) -> int:
    """Phút tăng ca thực tế NGOÀI khung giờ dự kiến đã khai (dưới 15 phút bỏ qua)."""
    if not r.ket_thuc_luc:
        return 0
    ph = cong.phut_khong_dk_phien(r, le or (), _tc_cua(r, tcm))
    return int(round(ph)) if ph >= cong.KHOI_PHUT else 0


def _tc_map(db: Session, rows) -> dict[int, tuple | None]:
    """Phiên của NV LÀM THEO CA → {id phiên: (phút, đầu, cuối, loại) | None} — thứ 2–7 phần vượt 8h (OT_THUONG, tính
    cùng các phiên khác bắt đầu cùng ngày); vào ca Chủ nhật / lễ → cả phiên OT_CUOI_TUAN / OT_LE.
    Phiên của NV thường không có trong map → _tang_ca dùng quy tắc 8:00–17:00 / CN / lễ."""
    rows = [r for r in rows if r is not None]
    nv_ids = {r.nhan_vien_id for r in rows}
    if not nv_ids:
        return {}
    theo_ca = {i for (i,) in db.query(NhanVien.id).filter(NhanVien.id.in_(nv_ids), NhanVien.lam_theo_ca.is_(True)).all()}
    rows = [r for r in rows if r.nhan_vien_id in theo_ca]
    if not rows:
        return {}
    d1 = min(r.bat_dau_luc.date() for r in rows)
    d2 = max(r.bat_dau_luc.date() for r in rows)
    cung_ngay = (db.query(ChamCongAnh).filter(ChamCongAnh.nhan_vien_id.in_(theo_ca),
                                              ChamCongAnh.bat_dau_luc >= datetime.combine(d1, time.min),
                                              ChamCongAnh.bat_dau_luc < datetime.combine(d2 + timedelta(days=1), time.min))
                 .all())
    tc = cong.tang_ca_theo_ca(cung_ngay, cong.ngay_le_trong(db, d1, d2))
    return {r.id: tc.get(r.id) for r in rows}


def _ra(r: ChamCongAnh, ho_ten=None, ma_nv=None, tu_nhap=False, le=None, tcm=None) -> dict:
    gps = lambda la, lo, ss: {"vi_do": la, "kinh_do": lo, "sai_so": ss} if la is not None else None
    return {"id": r.id, "giao_viec_id": r.giao_viec_id, "nhan_vien_id": r.nhan_vien_id, "ho_ten": ho_ten, "ma_nv": ma_nv,
            "ten_cong_viec": r.ten_cong_viec, "ma_du_an": r.ma_du_an,
            "bat_dau_luc": r.bat_dau_luc.isoformat(timespec="seconds"),
            "ket_thuc_luc": r.ket_thuc_luc.isoformat(timespec="seconds") if r.ket_thuc_luc else None,
            "so_phut": _phut(r), "gps_bat_dau": gps(r.bd_vi_do, r.bd_kinh_do, r.bd_sai_so),
            "gps_ket_thuc": gps(r.kt_vi_do, r.kt_kinh_do, r.kt_sai_so),
            "co_anh_ket_thuc": bool(r.anh_ket_thuc), "canh_bao": _canh_bao(r), "ghi_chu": r.ghi_chu, "tu_nhap": bool(tu_nhap),
            "drive_bat_dau": drive_gateway.link_tep(r.drive_bd_id), "drive_ket_thuc": drive_gateway.link_tep(r.drive_kt_id),
            "muc_tieu": r.muc_tieu, "gio_du_kien_tu": r.gio_du_kien_tu, "gio_du_kien_den": r.gio_du_kien_den,
            "phan_tram": r.phan_tram, "tu_danh_gia": r.tu_danh_gia, "ql_sao": r.ql_sao, "ql_nhan_xet": r.ql_nhan_xet,
            "ql_danh_gia_luc": r.ql_danh_gia_luc.isoformat(timespec="minutes") if r.ql_danh_gia_luc else None,
            "tang_ca": _tang_ca(r, le, tcm),
            # ⏱ phiên đăng ký tăng ca + nội dung
            "la_tang_ca": bool(r.la_tang_ca), "noi_dung_tang_ca": r.noi_dung_tang_ca,
            # ⚠ làm ngoài giờ mà không đăng ký tăng ca (không tính tăng ca) → cần báo cáo / giải trình
            "ot_khong_dk_phut": _khong_dk(r, le, tcm), "giai_trinh": r.giai_trinh,
            "giai_trinh_luc": r.giai_trinh_luc.isoformat(timespec="minutes") if r.giai_trinh_luc else None}


@router.get("/gio")
def gio_may_chu():
    """Đồng hồ trên trang lấy theo máy chủ (không theo điện thoại)."""
    return {"epoch_ms": int(_time.time() * 1000), "gio_vn": gio_hien_tai().isoformat(timespec="seconds")}


@router.get("/cua-toi")
def cua_toi(db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Việc được giao còn mở + phiên đang mở + 20 phiên gần nhất của chính mình."""
    nv = _nv_cua(db, nd)
    out = {"email": nd.email, "quan_ly": _la_quan_ly(db, nd), "giao_viec": _ma_vt(nd) in ("CEO", "ADMIN"),
           "nhan_vien": None, "viec": [], "dang_mo": None, "gan_day": []}
    if nv is None:
        return out
    out["nhan_vien"] = {"id": nv.id, "ho_ten": nv.ho_ten, "ma": nv.ma}
    hom_nay = gio_hien_tai().date()
    gv = (db.query(GiaoViec).filter(GiaoViec.nhan_vien_id == nv.id, GiaoViec.hoan_thanh_luc.is_(None),
                                    (GiaoViec.ket_thuc.is_(None)) | (GiaoViec.ket_thuc >= hom_nay - timedelta(days=30)))
          .order_by(GiaoViec.id.desc()).limit(60).all())
    tong = dict(db.query(ChamCongAnh.giao_viec_id, func.count(ChamCongAnh.id))
                .filter(ChamCongAnh.nhan_vien_id == nv.id).group_by(ChamCongAnh.giao_viec_id).all())
    phien = db.query(ChamCongAnh).filter(ChamCongAnh.nhan_vien_id == nv.id).order_by(ChamCongAnh.bat_dau_luc.desc())
    phut = {}
    for r in phien.filter(ChamCongAnh.ket_thuc_luc.isnot(None)).all():
        phut[r.giao_viec_id] = phut.get(r.giao_viec_id, 0) + (_phut(r) or 0)
    tu = {g.id for g in gv if g.nguoi_giao == nd.id}
    out["viec"] = [{"id": g.id, "ten_cong_viec": g.ten_cong_viec, "ma_du_an": g.ma_du_an, "tu_nhap": g.id in tu,
                    "bat_dau": str(g.bat_dau) if g.bat_dau else None, "ket_thuc": str(g.ket_thuc) if g.ket_thuc else None,
                    "so_phien": tong.get(g.id, 0), "tong_phut": phut.get(g.id, 0)} for g in gv]
    mo = phien.filter(ChamCongAnh.ket_thuc_luc.is_(None)).first()
    tu_all = _tu_nhap_map(db, [r.giao_viec_id for r in phien.limit(20).all()] + ([mo.giao_viec_id] if mo else []))
    gan = phien.limit(20).all()
    le = _le_cua(db, gan + ([mo] if mo else []))
    tcm = _tc_map(db, gan)
    out["nhan_vien"]["lam_theo_ca"] = bool(nv.lam_theo_ca)
    out["dang_mo"] = _ra(mo, nv.ho_ten, nv.ma, tu_all.get(mo.giao_viec_id) == nd.id, le) if mo else None
    out["gan_day"] = [_ra(r, nv.ho_ten, nv.ma, tu_all.get(r.giao_viec_id) == nd.id, le, tcm) for r in gan]
    return out


def _tu_nhap_map(db, ids) -> dict:
    """{giao_viec_id: nguoi_giao} — so với nguoi_dung_id của người làm để biết việc «Tự nhập»."""
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict(db.query(GiaoViec.id, GiaoViec.nguoi_giao).filter(GiaoViec.id.in_(ids)).all())


class ViecTuNhapVao(BaseModel):
    ten_cong_viec: str
    ma_du_an: str | None = None
    bat_dau: str | None = None
    ket_thuc: str | None = None
    ghi_chu: str | None = None


VIEC_TU_NHAP_MO_TOI_DA = 30


@router.post("/viec", status_code=201)
def tu_nhap_viec(data: ViecTuNhapVao, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Nhân viên tự thêm việc mình làm (không cần CEO giao) — ghi vào giao_viec, người giao = chính mình."""
    nv = _nv_bat_buoc(db, nd)
    ten = (data.ten_cong_viec or "").strip()[:250]
    if not ten:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập tên công việc")
    # anh Hiếu 01/12/2026: việc tự nhập phải đủ thông tin mới lưu — tên, mã dự án, từ ngày, đến ngày
    thieu = [n for n, v in (("Mã dự án", data.ma_du_an), ("Từ ngày", data.bat_dau), ("Đến ngày", data.ket_thuc))
             if not (v or "").strip()]
    if thieu:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập đủ thông tin: " + ", ".join(thieu))
    try:
        bd = date.fromisoformat(data.bat_dau.strip())
        kt = date.fromisoformat(data.ket_thuc.strip())
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày không hợp lệ (YYYY-MM-DD)")
    if kt and kt < bd:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "«Đến ngày» phải sau hoặc cùng «Từ ngày»")
    so_mo = (db.query(func.count(GiaoViec.id))
             .filter(GiaoViec.nhan_vien_id == nv.id, GiaoViec.nguoi_giao == nd.id, GiaoViec.hoan_thanh_luc.is_(None)).scalar() or 0)
    if so_mo >= VIEC_TU_NHAP_MO_TOI_DA:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Bạn đã có {so_mo} việc tự nhập chưa xong — xóa bớt việc không dùng trước khi thêm")
    luc = gio_hien_tai()
    g = GiaoViec(nhan_vien_id=nv.id, email=(nd.email or "").lower() or None, ten_cong_viec=ten, bat_dau=bd, ket_thuc=kt,
                 ma_du_an=(data.ma_du_an or "").strip().upper()[:40] or None, nguoi_giao=nd.id, tao_luc=luc)
    db.add(g); db.flush()
    ghi_audit(db, nd.id, "TAO", "giao_viec", g.id, moi={"nv": nv.id, "ten": ten, "tu_nhap": True,
                                                         "bat_dau": str(bd), "ket_thuc": str(kt)})
    db.commit()
    return {"id": g.id, "ten_cong_viec": g.ten_cong_viec, "ma_du_an": g.ma_du_an, "tu_nhap": True,
            "bat_dau": str(bd), "ket_thuc": str(kt) if kt else None, "so_phien": 0, "tong_phut": 0}


@router.delete("/viec/{gv_id}")
def xoa_viec_tu_nhap(gv_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Xóa việc MÌNH tự nhập khi chưa chấm phiên nào (nhập nhầm). Việc CEO giao thì chỉ CEO / Admin xóa ở app chính."""
    nv = _nv_bat_buoc(db, nd)
    g = db.get(GiaoViec, gv_id)
    if g is None or g.nhan_vien_id != nv.id or g.nguoi_giao != nd.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy việc tự nhập của bạn")
    if db.query(ChamCongAnh.id).filter(ChamCongAnh.giao_viec_id == g.id).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Việc đã có giờ chấm công — không xóa được (báo quản lý nếu cần)")
    for r in db.query(BaoCaoNgay).filter(BaoCaoNgay.giao_viec_id == g.id).all():
        r.giao_viec_id = None
    ghi_audit(db, nd.id, "XOA", "giao_viec", g.id, cu={"nv": g.nhan_vien_id, "ten": g.ten_cong_viec, "tu_nhap": True})
    db.delete(g); db.commit()
    return {"ok": True}


def _danh_dau_xong(db: Session, g: GiaoViec, nv: NhanVien, nd: NguoiDung, bg=None, nguon: str = "nut") -> dict:
    """✔ Đánh dấu việc XONG HẲN (anh Hiếu 09/12/2026 — NV chụp nhiều đoạn xong mà việc vẫn nằm trong «Việc của tôi»):
    tiến độ 100% + hoan_thanh_luc → ẩn khỏi danh sách (lịch sử vẫn giữ). Việc người khác giao → nhắn người giao như khi
    báo cáo ngày đạt 100% (tien_do_service.thong_bao_hoan_thanh). Gọi trước db.commit()."""
    from decimal import Decimal
    luc = gio_hien_tai().replace(microsecond=0)
    if g.hoan_thanh_luc is not None:
        return {"da_xong": True, "moi": False}
    g.tien_do, g.hoan_thanh_luc = Decimal("100"), luc
    ghi_audit(db, nd.id, "SUA", "giao_viec", g.id, cu={"hoan_thanh_luc": None},
              moi={"tien_do": 100, "hoan_thanh_luc": str(luc), "nguon": f"cham_cong_anh:{nguon}"})
    if g.nguoi_giao and g.nguoi_giao != nd.id:                 # việc được giao → báo người giao
        from ..tien_do_service import thong_bao_hoan_thanh
        if bg is not None:
            bg.add_task(_bao_xong_nen, g.id, nv.id, luc.date())
        else:
            try:
                thong_bao_hoan_thanh(db, g, nv, luc.date())
            except Exception as e:                            # noqa: BLE001
                print(f"[CHAM_CONG_ANH] Báo hoàn thành lỗi: {type(e).__name__}: {e}")
    return {"da_xong": True, "moi": True}


def _bao_xong_nen(gv_id: int, nv_id: int, ngay) -> None:
    """Nhắn người giao việc ở nền (sau khi đã commit) — phiên DB riêng, nuốt lỗi."""
    from ..database import SessionLocal
    from ..tien_do_service import thong_bao_hoan_thanh
    db = SessionLocal()
    try:
        g, nv = db.get(GiaoViec, gv_id), db.get(NhanVien, nv_id)
        if g is not None and nv is not None:
            thong_bao_hoan_thanh(db, g, nv, ngay)
    except Exception as e:                                    # noqa: BLE001
        print(f"[CHAM_CONG_ANH] Báo hoàn thành lỗi: {type(e).__name__}: {e}")
    finally:
        db.close()


@router.post("/viec/{gv_id}/xong")
def xong_viec(gv_id: int, bg: BackgroundTasks, db: Session = Depends(get_db),
              nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """NV bấm «✔ Xong việc» → việc ẩn khỏi «Việc của tôi». Đang có phiên mở của việc này → phải chụp KẾT THÚC trước."""
    nv = _nv_bat_buoc(db, nd)
    g = db.get(GiaoViec, gv_id)
    if g is None or g.nhan_vien_id != nv.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy việc của bạn")
    if db.query(ChamCongAnh.id).filter(ChamCongAnh.giao_viec_id == g.id, ChamCongAnh.ket_thuc_luc.is_(None)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Việc đang làm dở — chụp ảnh KẾT THÚC trước rồi mới bấm Xong việc")
    kq = _danh_dau_xong(db, g, nv, nd, bg, "nut")
    db.commit()
    return {"id": g.id, "ten_cong_viec": g.ten_cong_viec, **kq}


@router.post("/bat-dau", status_code=201)
async def bat_dau(giao_viec_id: int = Form(...), anh: UploadFile = File(...),
                  tuoi_anh: str | None = Form(None), vi_do: str | None = Form(None), kinh_do: str | None = Form(None),
                  sai_so: str | None = Form(None), ghi_chu: str | None = Form(None),
                  muc_tieu: str | None = Form(None), gio_tu: str | None = Form(None), gio_den: str | None = Form(None),
                  tang_ca: str | None = Form(None), noi_dung_tang_ca: str | None = Form(None),
                  bg: BackgroundTasks = None,
                  db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    nhan = gio_hien_tai().replace(microsecond=0)           # chốt giờ MÁY CHỦ ngay khi nhận ảnh
    # ⏱ ĐĂNG KÝ TĂNG CA (anh Hiếu 08/12/2026): bắt buộc nêu nội dung công việc khi tăng ca; ảnh bắt đầu = ảnh này,
    #    ảnh kết quả = ảnh kết thúc phiên. Không cần duyệt trước — giờ tăng ca vào Working time chờ duyệt như cũ.
    tang_ca = tang_ca if isinstance(tang_ca, str) else None              # gọi thẳng hàm (test) → mặc định Form()
    noi_dung_tang_ca = noi_dung_tang_ca if isinstance(noi_dung_tang_ca, str) else None
    la_tc = (tang_ca or "").strip().lower() in ("1", "true", "co", "on")
    nd_tc = (noi_dung_tang_ca or "").strip()[:2000] if la_tc else None
    if la_tc and len(nd_tc) < 10:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đăng ký tăng ca: nêu nội dung công việc khi tăng ca (ít nhất 10 ký tự)")
    if la_tc and not (muc_tieu or "").strip():
        muc_tieu = nd_tc
    nv = _nv_bat_buoc(db, nd)
    g = db.get(GiaoViec, giao_viec_id)
    if g is None or g.nhan_vien_id != nv.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy việc này trong danh sách giao cho bạn")
    mo = db.query(ChamCongAnh).filter(ChamCongAnh.nhan_vien_id == nv.id, ChamCongAnh.ket_thuc_luc.is_(None)).first()
    if mo is not None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Bạn đang làm «{mo.ten_cong_viec}» từ {mo.bat_dau_luc:%H:%M %d/%m} — chụp ảnh KẾT THÚC việc đó trước")
    mt, gtu, gden = _ke_hoach(muc_tieu, gio_tu, gio_den)
    tuoi = _kiem_tuoi_anh(tuoi_anh)
    data = await _doc_anh(anh)
    gps = _gps(vi_do, kinh_do, sai_so)
    kt_truoc = db.query(func.max(ChamCongAnh.ket_thuc_luc)).filter(ChamCongAnh.nhan_vien_id == nv.id).scalar()
    luc = _luc_chup(nhan, tuoi, kt_truoc)                  # gửi trễ (mất sóng) → lúc chụp, không chồng phiên trước
    anh_dau = _dong_dau(data, "bd", luc, nv, g.ten_cong_viec, gps,
                        f"⏱ TĂNG CA ({gtu}–{gden}): {nd_tc}" if la_tc else f"Mục tiêu ({gtu}–{gden}): {mt}", nhan)
    r = ChamCongAnh(giao_viec_id=g.id, nhan_vien_id=nv.id, ten_cong_viec=g.ten_cong_viec, ma_du_an=g.ma_du_an,
                    muc_tieu=mt, gio_du_kien_tu=gtu, gio_du_kien_den=gden, la_tang_ca=la_tc, noi_dung_tang_ca=nd_tc,
                    bat_dau_luc=luc, anh_bat_dau="", bd_vi_do=gps[0], bd_kinh_do=gps[1], bd_sai_so=gps[2],
                    bd_tuoi_anh=tuoi, ghi_chu=(ghi_chu or "").strip()[:1000] or None, tao_luc=nhan)
    db.add(r); db.flush()
    r.anh_bat_dau = luu_tru.luu(anh_dau, "cham_cong_anh", r.id, f"bat-dau_{luc:%Y%m%d-%H%M%S}.jpg", "image/jpeg")
    ghi_audit(db, nd.id, "TAO", "cham_cong_anh", r.id, moi={"giao_viec": g.id, "bat_dau": str(luc), "gps": gps[0] is not None,
                                                             **({"dang_ky_tang_ca": nd_tc} if la_tc else {}),
                                                             **({"may_chu_nhan": str(nhan)} if nhan != luc else {})})
    _noi_app_chinh(db, nv.id, [luc.date()])
    db.commit()
    _hen_dong_bo(bg)
    return _ra(r, nv.ho_ten, nv.ma, g.nguoi_giao == nd.id)


@router.post("/{cc_id}/ket-thuc")
async def ket_thuc(cc_id: int, anh: UploadFile = File(...),
                   tuoi_anh: str | None = Form(None), vi_do: str | None = Form(None), kinh_do: str | None = Form(None),
                   sai_so: str | None = Form(None), ghi_chu: str | None = Form(None),
                   phan_tram: str | None = Form(None), tu_danh_gia: str | None = Form(None),
                   xong_viec: str | None = Form(None),
                   bg: BackgroundTasks = None,
                   db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    nhan = gio_hien_tai().replace(microsecond=0)
    xong_viec = xong_viec if isinstance(xong_viec, str) else None      # gọi thẳng hàm (test) → mặc định Form()
    nv = _nv_bat_buoc(db, nd)
    r = db.get(ChamCongAnh, cc_id)
    if r is None or r.nhan_vien_id != nv.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiên làm việc của bạn")
    if r.ket_thuc_luc is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Phiên này đã kết thúc lúc {r.ket_thuc_luc:%H:%M %d/%m}")
    pt = _phan_tram(phan_tram)
    tdg = (tu_danh_gia or "").strip()[:2000]
    if len(tdg) < 3:                                       # anh Hiếu 01/12/2026: bắt buộc tự đánh giá khi kết thúc
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập tự đánh giá (kết quả, khó khăn, việc còn lại)")
    tuoi = _kiem_tuoi_anh(tuoi_anh)
    data = await _doc_anh(anh)
    gps = _gps(vi_do, kinh_do, sai_so)
    luc = _luc_chup(nhan, tuoi, r.bat_dau_luc)             # gửi trễ (mất sóng) → lúc chụp, không trước giờ bắt đầu
    anh_dau = _dong_dau(data, "kt", luc, nv, r.ten_cong_viec, gps,
                        f"⏱ KẾT QUẢ TĂNG CA — hoàn thành {pt}%" if r.la_tang_ca else f"Hoàn thành {pt}% mục tiêu trong ngày", nhan)
    r.phan_tram, r.tu_danh_gia = pt, tdg
    r.ket_thuc_luc, r.kt_vi_do, r.kt_kinh_do, r.kt_sai_so, r.kt_tuoi_anh = luc, gps[0], gps[1], gps[2], tuoi
    r.anh_ket_thuc = luu_tru.luu(anh_dau, "cham_cong_anh", r.id, f"ket-thuc_{luc:%Y%m%d-%H%M%S}.jpg", "image/jpeg")
    gc = (ghi_chu or "").strip()[:1000]
    if gc:
        r.ghi_chu = ((r.ghi_chu + "\n") if r.ghi_chu else "") + gc
    ghi_audit(db, nd.id, "SUA", "cham_cong_anh", r.id, moi={"ket_thuc": str(luc), "phut": _phut(r), "phan_tram": pt,
                                                             **({"may_chu_nhan": str(nhan)} if nhan != luc else {})})
    kq_ot: dict = {}
    bo_qua = _noi_app_chinh(db, nv.id, cong.cac_ngay_cua(r), ket_qua=kq_ot)
    xong = None
    if (xong_viec or "").strip().lower() in ("1", "true", "co", "on"):  # ✔ NV tích «việc này đã xong hẳn»
        g = db.get(GiaoViec, r.giao_viec_id)
        if g is not None and g.nhan_vien_id == nv.id:
            xong = _danh_dau_xong(db, g, nv, nd, bg, "ket_thuc")
    db.commit()
    _hen_dong_bo(bg)
    tham_so = (nv.ho_ten, kq_ot.get("moi", []), r.ten_cong_viec, r.phan_tram, r.muc_tieu)
    if not tham_so[1]:
        chat = None
    elif bg is not None:                                      # gửi nền sau khi trả kết quả — không làm chậm điện thoại
        bg.add_task(_bao_nhom_tang_ca, *tham_so)
        chat = {"hen_gui": True}
    else:
        chat = _bao_nhom_tang_ca(*tham_so)
    out = _ra(r, nv.ho_ten, nv.ma, _tu_nhap_map(db, [r.giao_viec_id]).get(r.giao_viec_id) == nd.id, _le_cua(db, [r]),
              _tc_map(db, [r]))
    out["canh_bao_cong"] = bo_qua
    out["chat_tang_ca"] = chat
    out["xong_viec"] = bool(xong)
    # ⚠ làm ngoài giờ dự kiến đã khai → không tính tăng ca + nhắn RIÊNG NV yêu cầu báo cáo / giải trình (mỗi phiên nhắn 1 lần)
    if out["ot_khong_dk_phut"] and not r.nhac_giai_trinh_luc:
        r.nhac_giai_trinh_luc = gio_hien_tai().replace(microsecond=0)
        db.commit()
        noi_dung = cong.tin_giai_trinh(nv.ho_ten, r, out["ot_khong_dk_phut"])
        if bg is not None:
            bg.add_task(_nhac_giai_trinh, nd.email, noi_dung)
            out["chat_giai_trinh"] = {"hen_gui": True}
        else:
            out["chat_giai_trinh"] = _nhac_giai_trinh(nd.email, noi_dung)
    return out


class GiaiTrinhVao(BaseModel):
    noi_dung: str


@router.post("/{cc_id}/giai-trinh")
def giai_trinh(cc_id: int, data: GiaiTrinhVao, db: Session = Depends(get_db),
               nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """NV báo cáo / giải trình phần tăng ca ngoài giờ dự kiến đã khai. Giải trình để lưu hồ sơ — không đổi cách tính."""
    r = db.get(ChamCongAnh, cc_id)
    nv = _nv_cua(db, nd)
    if r is None or nv is None or r.nhan_vien_id != nv.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiên chấm công của bạn")
    nd_gt = (data.noi_dung or "").strip()[:2000]
    if len(nd_gt) < 5:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập nội dung báo cáo / giải trình (lý do làm thêm giờ)")
    cu = r.giai_trinh
    r.giai_trinh, r.giai_trinh_luc = nd_gt, gio_hien_tai().replace(microsecond=0)
    ghi_audit(db, nd.id, "SUA", "cham_cong_anh", r.id, cu={"giai_trinh": cu}, moi={"giai_trinh": nd_gt})
    db.commit()
    return _ra(r, nv.ho_ten, nv.ma, False, _le_cua(db, [r]), _tc_map(db, [r]))


class DanhGiaVao(BaseModel):
    sao: int
    nhan_xet: str | None = None


@router.post("/{cc_id}/danh-gia")
def danh_gia(cc_id: int, data: DanhGiaVao, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Quản lý chấm sao 1–5 + nhận xét cho một lần làm việc ĐÃ KẾT THÚC (chấm lại được — ghi đè, có audit)."""
    _can_quan_ly(db, nd)
    r = db.get(ChamCongAnh, cc_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiên làm việc")
    if r.ket_thuc_luc is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhân viên chưa chụp KẾT THÚC — đánh giá sau khi xong việc")
    if not 1 <= int(data.sao) <= 5:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chấm từ 1 đến 5 sao")
    cu = {"sao": r.ql_sao, "nhan_xet": r.ql_nhan_xet}
    r.ql_sao, r.ql_nhan_xet = int(data.sao), (data.nhan_xet or "").strip()[:2000] or None
    r.ql_danh_gia_boi, r.ql_danh_gia_luc = nd.id, gio_hien_tai().replace(microsecond=0)
    ghi_audit(db, nd.id, "SUA", "cham_cong_anh", r.id, cu=cu, moi={"sao": r.ql_sao, "nhan_xet": r.ql_nhan_xet})
    db.commit()
    nv = db.get(NhanVien, r.nhan_vien_id)
    return _ra(r, nv.ho_ten if nv else None, nv.ma if nv else None)


@router.get("/{cc_id}/anh/{loai}")
def xem_anh(cc_id: int, loai: str, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """loai = bat-dau | ket-thuc. Người chấm công hoặc quản lý mới xem được."""
    r = db.get(ChamCongAnh, cc_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiên làm việc")
    if r.nhan_vien_id != nhan_vien_id_cua(db, nd.id) and not _la_quan_ly(db, nd):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Không có quyền xem ảnh này")
    ref = {"bat-dau": r.anh_bat_dau, "ket-thuc": r.anh_ket_thuc}.get(loai)
    if not ref:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chưa có ảnh")
    return luu_tru.phan_hoi_tai(ref, f"cham-cong-{r.id}-{loai}.jpg", "image/jpeg")


def _khoang(tu, den):
    hom_nay = gio_hien_tai().date()
    try:
        d1 = date.fromisoformat(tu) if tu else hom_nay.replace(day=1)
        d2 = date.fromisoformat(den) if den else hom_nay
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày không hợp lệ (YYYY-MM-DD)")
    if d2 < d1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "«Đến ngày» phải sau «Từ ngày»")
    if (d2 - d1).days > 370:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Khoảng ngày tối đa 1 năm")
    return d1, d2


def _phien_khoang(db, d1, d2, nhan_vien_id):
    q = (db.query(ChamCongAnh, NhanVien).join(NhanVien, NhanVien.id == ChamCongAnh.nhan_vien_id)
         .filter(ChamCongAnh.bat_dau_luc >= datetime.combine(d1, time.min),
                 ChamCongAnh.bat_dau_luc < datetime.combine(d2 + timedelta(days=1), time.min)))
    if nhan_vien_id:
        q = q.filter(ChamCongAnh.nhan_vien_id == nhan_vien_id)
    return q.order_by(ChamCongAnh.bat_dau_luc.desc()).all()


@router.get("/danh-sach")
def danh_sach(tu: str | None = None, den: str | None = None, nhan_vien_id: int | None = None,
              db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Bảng chấm công mọi người trong khoảng ngày (theo ngày BẮT ĐẦU phiên) + tổng giờ từng người."""
    _can_quan_ly(db, nd)
    d1, d2 = _khoang(tu, den)
    rows = _phien_khoang(db, d1, d2, nhan_vien_id)
    tu = _tu_nhap_map(db, [r.giao_viec_id for r, _ in rows])
    le = cong.ngay_le_trong(db, d1 - timedelta(days=1), d2 + timedelta(days=1))
    tcm = _tc_map(db, [r for r, _ in rows])
    tong = {}
    for r, nv in rows:
        t = tong.setdefault(nv.id, {"nhan_vien_id": nv.id, "ho_ten": nv.ho_ten, "ma_nv": nv.ma,
                                    "so_phien": 0, "dang_mo": 0, "tong_phut": 0, "canh_bao": 0})
        t["so_phien"] += 1
        t["dang_mo"] += r.ket_thuc_luc is None
        t["tong_phut"] += _phut(r) or 0
        t["canh_bao"] += bool(_canh_bao(r))
        t["lam_theo_ca"] = bool(nv.lam_theo_ca)
        t["gio_tang_ca"] = round(t.get("gio_tang_ca", 0) + sum(x["gio"] for x in _tang_ca(r, le, tcm)), 2)
        if r.phan_tram is not None:
            t.setdefault("_pt", []).append(r.phan_tram)
        if r.ql_sao:
            t.setdefault("_sao", []).append(r.ql_sao)
    for t in tong.values():                                   # % hoàn thành TB và sao TB của người đó trong kỳ
        pt, sao = t.pop("_pt", []), t.pop("_sao", [])
        t["phan_tram_tb"] = round(sum(pt) / len(pt)) if pt else None
        t["sao_tb"] = round(sum(sao) / len(sao), 1) if sao else None
        t["cho_danh_gia"] = 0
    for t in tong.values():
        t["ot_khong_dk_phien"] = 0; t["chua_giai_trinh"] = 0
    for r, nv in rows:
        if r.ket_thuc_luc and not r.ql_sao:
            tong[nv.id]["cho_danh_gia"] += 1
        if _khong_dk(r, le, tcm):                              # ⚠ làm ngoài giờ đã khai (không tính tăng ca)
            tong[nv.id]["ot_khong_dk_phien"] += 1
            if not r.giai_trinh:
                tong[nv.id]["chua_giai_trinh"] += 1
    return {"tu": str(d1), "den": str(d2),
            "phien": [_ra(r, nv.ho_ten, nv.ma, tu.get(r.giao_viec_id) is not None and tu.get(r.giao_viec_id) == nv.nguoi_dung_id,
                          le, tcm) for r, nv in rows[:500]],
            "tong": sorted(tong.values(), key=lambda x: x["ho_ten"]), "so_phien": len(rows)}


@router.get("/xuat-excel")
def xuat_excel(tu: str | None = None, den: str | None = None, nhan_vien_id: int | None = None,
               db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    _can_quan_ly(db, nd)
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    d1, d2 = _khoang(tu, den)
    rows = _phien_khoang(db, d1, d2, nhan_vien_id)
    tu = _tu_nhap_map(db, [r.giao_viec_id for r, _ in rows])
    le = cong.ngay_le_trong(db, d1 - timedelta(days=1), d2 + timedelta(days=1))
    tcm = _tc_map(db, [r for r, _ in rows])
    wb = Workbook(); ws = wb.active; ws.title = "Cham cong tac vu"
    ws.append([f"BẢNG CHẤM CÔNG THEO TÁC VỤ — {d1:%d/%m/%Y} đến {d2:%d/%m/%Y} (giờ máy chủ, GMT+7)"])
    ws["A1"].font = Font(bold=True, size=13)
    tieu_de = ["Ngày", "Mã NV", "Họ tên", "Công việc", "Nguồn việc", "Mã dự án", "Bắt đầu", "Kết thúc", "Thời lượng (phút)",
               "Thời lượng (giờ)", "GPS bắt đầu", "GPS kết thúc", "Cảnh báo", "Ghi chú", "Ảnh BĐ (Drive)", "Ảnh KT (Drive)",
               "Mục tiêu trong ngày", "Giờ dự kiến", "% hoàn thành", "Tự đánh giá", "Quản lý (sao)", "Nhận xét quản lý",
               "Tăng ca (giờ)", "Loại tăng ca", "Ngoài giờ đăng ký (phút, không tính OT)", "Giải trình"]
    ws.append(tieu_de)
    for c in ws[2]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="12304F")
    g = lambda la, lo: f"{la:.5f}, {lo:.5f}" if la is not None else ""
    for r, nv in sorted(rows, key=lambda x: (x[0].bat_dau_luc, x[1].ho_ten)):
        p = _phut(r)
        nguon = "Tự nhập" if (tu.get(r.giao_viec_id) is not None and tu.get(r.giao_viec_id) == nv.nguoi_dung_id) else "Được giao"
        ws.append([r.bat_dau_luc.date(), nv.ma or "", nv.ho_ten, r.ten_cong_viec, nguon, r.ma_du_an or "",
                   r.bat_dau_luc.strftime("%H:%M:%S"), r.ket_thuc_luc.strftime("%H:%M:%S %d/%m") if r.ket_thuc_luc else "Đang làm",
                   p, round(p / 60, 2) if p is not None else None, g(r.bd_vi_do, r.bd_kinh_do), g(r.kt_vi_do, r.kt_kinh_do),
                   "; ".join(_canh_bao(r)), r.ghi_chu or "",
                   "Mở ảnh" if r.drive_bd_id else "", "Mở ảnh" if r.drive_kt_id else "",
                   r.muc_tieu or "", f"{r.gio_du_kien_tu}–{r.gio_du_kien_den}" if r.gio_du_kien_tu else "",
                   r.phan_tram, r.tu_danh_gia or "", r.ql_sao, r.ql_nhan_xet or "",
                   sum(x["gio"] for x in _tang_ca(r, le, tcm)) or None,
                   ", ".join(f'{x["gio"]:g}h {x["ten"]}' + (" (theo ca, vượt 8h)" if r.id in tcm and x["loai"] == "OT_THUONG" else "")
                             for x in _tang_ca(r, le, tcm)),
                   _khong_dk(r, le, tcm) or None, r.giai_trinh or ""])
        for cot, fid in ((15, r.drive_bd_id), (16, r.drive_kt_id)):
            if fid:
                ws.cell(ws.max_row, cot).hyperlink = drive_gateway.link_tep(fid)
                ws.cell(ws.max_row, cot).font = Font(color="0B6BA8", underline="single")
        ws.cell(ws.max_row, 1).number_format = "DD/MM/YYYY"
        ws.cell(ws.max_row, 9).number_format = "#,##0"
        ws.cell(ws.max_row, 10).number_format = "#,##0.00"
    for i, w in enumerate((12, 10, 24, 40, 11, 14, 11, 16, 12, 12, 22, 22, 40, 30, 14, 14, 40, 13, 12, 40, 12, 40, 12, 22, 16, 40), start=1):
        ws.column_dimensions[ws.cell(2, i).column_letter].width = w
    for row in ws.iter_rows(min_row=3):
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=c.column in (4, 13, 14, 17, 20, 22))
    ws.freeze_panes = "A3"
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    ten = f"cham-cong-tac-vu_{d1:%Y%m%d}-{d2:%Y%m%d}.xlsx"
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{ten}"'})


@router.get("/nhan-vien")
def ds_nhan_vien(db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Danh sách nhân viên đang làm cho ô «Người thực hiện» (email = email tài khoản, rơi về email hồ sơ)."""
    _can_quan_ly(db, nd)
    rows = (db.query(NhanVien, NguoiDung.email).outerjoin(NguoiDung, NguoiDung.id == NhanVien.nguoi_dung_id)
            .filter(NhanVien.trang_thai == "DANG_LAM").order_by(NhanVien.ho_ten).all())
    return [{"id": nv.id, "ho_ten": nv.ho_ten, "ma": nv.ma, "chuc_danh": nv.chuc_danh,
             "email": (em or nv.email or "").lower() or None, "co_tai_khoan": bool(nv.nguoi_dung_id),
             "lam_theo_ca": bool(nv.lam_theo_ca)} for nv, em in rows]


class LamTheoCaVao(BaseModel):
    lam_theo_ca: bool


@router.put("/nhan-vien/{nv_id}/lam-theo-ca")
def dat_lam_theo_ca(nv_id: int, data: LamTheoCaVao, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """👷 CEO / Admin bật / tắt «làm theo ca» cho NV (anh Hiếu 02/12/2026): theo ca → tăng ca = phần vượt 8h/ngày,
    CN / lễ vẫn tính tăng ca cả ca như mọi người. Đổi xong tính lại tăng ca các ngày có chấm công ảnh từ đầu THÁNG TRƯỚC tới nay."""
    if _ma_vt(nd) not in ("CEO", "ADMIN"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ CEO / Admin đổi chế độ làm theo ca")
    nv = db.get(NhanVien, nv_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    cu = bool(nv.lam_theo_ca)
    nv.lam_theo_ca = data.lam_theo_ca
    db.flush()
    hom_nay = gio_hien_tai().date()
    tu = (hom_nay.replace(day=1) - timedelta(days=1)).replace(day=1)
    ngay = set()
    for r in db.query(ChamCongAnh).filter(ChamCongAnh.nhan_vien_id == nv_id,
                                          ChamCongAnh.bat_dau_luc >= datetime.combine(tu, time.min)).all():
        ngay.update(cong.cac_ngay_cua(r))
    bo_qua = _noi_app_chinh(db, nv_id, ngay) if (ngay and cu != data.lam_theo_ca) else []
    ghi_audit(db, nd.id, "SUA", "nhan_vien", nv_id, cu={"lam_theo_ca": cu},
              moi={"lam_theo_ca": data.lam_theo_ca, "tinh_lai_ngay": len(ngay)})
    db.commit()
    return {"id": nv_id, "ho_ten": nv.ho_ten, "lam_theo_ca": bool(nv.lam_theo_ca),
            "tinh_lai_ngay": len(ngay) if cu != data.lam_theo_ca else 0, "bo_qua": bo_qua}


@router.delete("/{cc_id}")
def huy_phien(cc_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """CEO / Admin hủy một phiên (chụp nhầm việc…) để nhân viên chụp lại. Ghi audit kèm giờ cũ."""
    if _ma_vt(nd) not in ("CEO", "ADMIN"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ CEO / Admin hủy được phiên chấm công")
    r = db.get(ChamCongAnh, cc_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiên làm việc")
    refs = [x for x in (r.anh_bat_dau, r.anh_ket_thuc) if x]
    drive_ids = [x for x in (r.drive_bd_id, r.drive_kt_id) if x]
    ghi_audit(db, nd.id, "XOA", "cham_cong_anh", r.id,
              cu={"nv": r.nhan_vien_id, "viec": r.ten_cong_viec, "bat_dau": str(r.bat_dau_luc), "ket_thuc": str(r.ket_thuc_luc)})
    nv_huy, ngay_huy = r.nhan_vien_id, cong.cac_ngay_cua(r)
    vao_huy, ra_huy = r.bat_dau_luc.time(), (r.ket_thuc_luc.time() if r.ket_thuc_luc else None)
    db.delete(r); db.flush()
    _noi_app_chinh(db, nv_huy, ngay_huy, gop=False)
    for d in ngay_huy:                                        # ngày không còn ảnh nào → bỏ giờ vào/ra do phiên hủy ghi
        if not db.query(ChamCongAnh.id).filter(ChamCongAnh.nhan_vien_id == nv_huy,
                                               func.date(ChamCongAnh.bat_dau_luc) == d).first():
            cc_ = db.query(ChamCong).filter_by(nhan_vien_id=nv_huy, ngay=d).first()
            if cc_ is not None:
                if cc_.gio_vao == vao_huy:
                    cc_.gio_vao = None
                if ra_huy is not None and cc_.gio_ra == ra_huy:
                    cc_.gio_ra = None
    db.commit()
    for x in refs:
        try:
            luu_tru.xoa(x)
        except Exception as e:
            print(f"[CHAM_CONG_ANH] Không xóa được ảnh {x}: {type(e).__name__}: {e}")
    for fid in drive_ids:                                     # bản sao Drive → Thùng rác (khôi phục được 30 ngày)
        try:
            drive_gateway.bo_vao_thung_rac(fid)
        except Exception as e:                                # noqa: BLE001
            print(f"[CHAM_CONG_ANH] Không bỏ được ảnh Drive {fid} vào thùng rác: {type(e).__name__}: {e}")
    return {"ok": True}


# ---------------- ☁ CHÉP ẢNH LÊN GOOGLE DRIVE (bản sao; B2 vẫn là kho chính) ----------------
DRIVE_MOI_LAN = 20                # số phiên tối đa mỗi lượt đẩy nền
_drive_khoa = threading.Lock()    # các lượt đẩy chạy lần lượt → không chép trùng một ảnh
_drive_tt = {"loi": None, "luc": None, "da_day": 0}


def _vi_tri_drive(r: ChamCongAnh, nv: NhanVien, loai: str) -> tuple[list[str], str]:
    """Thư mục «Tháng › Ngày › Nhân viên» theo NGÀY CHỤP; tên tệp «HHMMSS_BAT-DAU_<tên việc>.jpg»."""
    luc = r.bat_dau_luc if loai == "bd" else r.ket_thuc_luc
    nguoi = nv.ho_ten + (f" - {nv.ma}" if nv.ma else "")
    return ([f"{luc:%Y-%m}", f"{luc:%d-%m-%Y}", nguoi],
            f"{luc:%H%M%S}_{'BAT-DAU' if loai == 'bd' else 'KET-THUC'}_{r.ten_cong_viec}.jpg")


def dong_bo_drive(db: Session | None = None, gioi_han: int = DRIVE_MOI_LAN) -> dict:
    """Chép các ảnh CHƯA có trên Drive (cũ trước). Lỗi → dừng lượt, ghi lỗi, lần sau đẩy bù. Không bao giờ raise."""
    if not drive_gateway.dang_bat():
        return {"bat": False, "da_day": 0, "loi": None}
    tu_mo = db is None
    with _drive_khoa:
        if tu_mo:
            from ..database import SessionLocal
            db = SessionLocal()
        da, loi = 0, None
        try:
            goc = drive_gateway.thu_muc_goc()
            rows = (db.query(ChamCongAnh, NhanVien).join(NhanVien, NhanVien.id == ChamCongAnh.nhan_vien_id)
                    .filter(or_(ChamCongAnh.drive_bd_id.is_(None),
                                and_(ChamCongAnh.anh_ket_thuc.isnot(None), ChamCongAnh.drive_kt_id.is_(None))))
                    .order_by(ChamCongAnh.id).limit(gioi_han).all())
            for r, nv in rows:
                for loai, ref, cot in (("bd", r.anh_bat_dau, "drive_bd_id"), ("kt", r.anh_ket_thuc, "drive_kt_id")):
                    if not ref or getattr(r, cot):
                        continue
                    thu_muc, ten = _vi_tri_drive(r, nv, loai)
                    cha = goc
                    for t in thu_muc:
                        cha = drive_gateway.tim_hoac_tao_thu_muc(t, cha)
                    mo_ta = f"{nv.ho_ten} · {r.ten_cong_viec}" + (f" · {r.ma_du_an}" if r.ma_du_an else "") + \
                            f" · phiên #{r.id} · giờ máy chủ GMT+7"
                    setattr(r, cot, drive_gateway.tai_len(luu_tru.doc(ref), ten, cha, mo_ta=mo_ta))
                    db.commit()
                    da += 1
        except Exception as e:                                # noqa: BLE001
            db.rollback()
            loi = f"{type(e).__name__}: {e}"[:400]
            print(f"[CHAM_CONG_ANH] Đẩy Drive lỗi: {loi}")
        finally:
            if tu_mo:
                db.close()
        _drive_tt.update(loi=loi, luc=gio_hien_tai().isoformat(timespec="seconds"), da_day=da)
        return {"bat": True, "da_day": da, "loi": loi}


def _noi_app_chinh(db: Session, nv_id: int, cac_ngay, gop: bool = True, ket_qua: dict | None = None) -> list[str]:
    """Ghi giờ vào/ra + tăng ca sang app chính trong SAVEPOINT — lỗi ở đây không chặn chấm công.
    ket_qua (nếu truyền) nhận thêm "moi" = các dòng tăng ca vừa tạo / đổi giờ (để báo nhóm Chat)."""
    sp = db.begin_nested()
    try:
        ket = cong.dong_bo_ngay(db, nv_id, cac_ngay, gop=gop)
        sp.commit()
        if ket_qua is not None:
            ket_qua["moi"] = ket.get("moi", [])
        return ket["bo_qua"]
    except Exception as e:                                    # noqa: BLE001
        sp.rollback()
        print(f"[CHAM_CONG_ANH] Nối app chính lỗi: {type(e).__name__}: {e}")
        return []


def _nhac_giai_trinh(email: str | None, noi_dung: str) -> dict | None:
    """Nhắn RIÊNG NV yêu cầu báo cáo / giải trình tăng ca không đăng ký — nuốt lỗi, không ảnh hưởng chấm công."""
    try:
        from ..chat_gateway import dang_bat, lay_chat_provider
        if not dang_bat() or not email:
            return None
        return lay_chat_provider().gui_ca_nhan(email, noi_dung)
    except Exception as e:                                    # noqa: BLE001
        print(f"[CHAM_CONG_ANH] Không gửi được tin yêu cầu giải trình: {type(e).__name__}: {e}")
        return {"loi": "gui_chat_hong"}


def _bao_nhom_tang_ca(ho_ten: str, moi: list, ten_viec=None, phan_tram=None, muc_tieu=None) -> dict | None:
    """Báo lên NHÓM Google Chat như khi NV tự đăng ký tăng ca trước đây — nuốt lỗi, không ảnh hưởng chấm công."""
    if not moi:
        return None
    try:
        from ..chat_gateway import dang_bat, lay_chat_provider
        if not dang_bat():
            return None
        lay_chat_provider().gui_phong(cong.tin_tang_ca(ho_ten, moi, ten_viec, phan_tram, muc_tieu))
        return {"ok": True}
    except Exception as e:                                    # noqa: BLE001
        print(f"[CHAM_CONG_ANH] Không gửi được tin tăng ca: {type(e).__name__}: {e}")
        return {"loi": "gui_chat_hong"}


def _le_cua(db, rows) -> dict:
    ds = [r.bat_dau_luc.date() for r in rows if r] + [r.ket_thuc_luc.date() for r in rows if r and r.ket_thuc_luc]
    return cong.ngay_le_trong(db, min(ds), max(ds)) if ds else {}


def _hen_dong_bo(bg):
    if bg is not None and drive_gateway.dang_bat():
        bg.add_task(dong_bo_drive)


@router.get("/drive")
def trang_thai_drive(db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Quản lý: Drive đã bật chưa, link thư mục, số ảnh còn chờ chép, lỗi lần gần nhất."""
    _can_quan_ly(db, nd)
    cho = (db.query(func.count(ChamCongAnh.id)).filter(ChamCongAnh.drive_bd_id.is_(None)).scalar() or 0) + \
          (db.query(func.count(ChamCongAnh.id)).filter(ChamCongAnh.anh_ket_thuc.isnot(None),
                                                       ChamCongAnh.drive_kt_id.is_(None)).scalar() or 0)
    return {"bat": drive_gateway.dang_bat(), "thu_muc_url": drive_gateway.link_thu_muc(drive_gateway.thu_muc_goc()),
            "service_account": drive_gateway.email_service_account(), "anh_cho_chep": cho,
            "loi_gan_nhat": _drive_tt["loi"], "luc": _drive_tt["luc"]}


@router.post("/drive/dong-bo")
def day_bu_drive(db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """CEO / Admin: đẩy ngay tối đa 100 phiên còn thiếu ảnh trên Drive."""
    _chi_ceo(nd)
    if not drive_gateway.dang_bat():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chưa cấu hình Drive (DRIVE_CHAM_CONG_FOLDER_ID + Service Account)")
    return dong_bo_drive(gioi_han=100)


# ---------------- 📅 NGÀY LỄ — làm việc ngày lễ tính tăng ca OT_LE ----------------
class NgayLeVao(BaseModel):
    ngay: date
    ten: str


def _tinh_lai_ngay(db: Session, d: date):
    """Thêm / bỏ ngày lễ → tính lại tăng ca của mọi NV có chấm công ảnh chạm ngày đó."""
    nvs = {nv for (nv,) in db.query(ChamCongAnh.nhan_vien_id).filter(
        ChamCongAnh.bat_dau_luc < datetime.combine(d + timedelta(days=1), time.min),
        ChamCongAnh.bat_dau_luc >= datetime.combine(d - timedelta(days=2), time.min)).distinct().all()}
    for nv in nvs:
        _noi_app_chinh(db, nv, [d])
    return len(nvs)


@router.get("/ngay-le")
def ds_ngay_le(nam: int | None = None, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    _can_quan_ly(db, nd)
    nam = nam or gio_hien_tai().year
    rows = db.query(NgayLe).filter(NgayLe.ngay >= date(nam, 1, 1), NgayLe.ngay <= date(nam, 12, 31)).order_by(NgayLe.ngay).all()
    return {"nam": nam, "ngay_le": [{"ngay": str(r.ngay), "ten": r.ten} for r in rows]}


@router.post("/ngay-le", status_code=201)
def them_ngay_le(data: NgayLeVao, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    _chi_ceo(nd)
    ten = " ".join((data.ten or "").split())[:120]
    if not ten:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập tên ngày lễ")
    r = db.get(NgayLe, data.ngay)
    cu = {"ten": r.ten} if r else None
    if r is None:
        r = NgayLe(ngay=data.ngay, ten=ten, tao_luc=gio_hien_tai()); db.add(r)
    else:
        r.ten = ten
    db.flush()
    so_nv = _tinh_lai_ngay(db, data.ngay)
    ghi_audit(db, nd.id, "SUA" if cu else "TAO", "ngay_le", None, cu=cu, moi={"ngay": str(data.ngay), "ten": ten})
    db.commit()
    return {"ngay": str(data.ngay), "ten": ten, "tinh_lai_nv": so_nv}


@router.delete("/ngay-le/{ngay}")
def xoa_ngay_le(ngay: date, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    _chi_ceo(nd)
    r = db.get(NgayLe, ngay)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không có ngày lễ này")
    ghi_audit(db, nd.id, "XOA", "ngay_le", None, cu={"ngay": str(ngay), "ten": r.ten})
    db.delete(r); db.flush()
    so_nv = _tinh_lai_ngay(db, ngay)
    db.commit()
    return {"ok": True, "tinh_lai_nv": so_nv}


# ---------------- 📝 NHÂN VIÊN TỰ ĐĂNG KÝ — chờ CEO / Admin duyệt ----------------
DANG_KY_CHO_TOI_DA = 100          # chặn spam: tối đa ngần này đăng ký đang chờ duyệt cùng lúc
_EMAIL_RE = __import__("re").compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class DangKyVao(BaseModel):
    ho_ten: str
    email: str
    mat_khau: str
    ma_nv: str | None = None
    chuc_danh: str | None = None
    so_dien_thoai: str | None = None
    website: str | None = None        # bẫy bot: ô ẩn, người thật để trống


def _chi_ceo(nd):
    if _ma_vt(nd) not in ("CEO", "ADMIN"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ CEO / Admin duyệt đăng ký nhân viên")


def _dk_ra(r: DangKyNhanVien) -> dict:
    return {"id": r.id, "ho_ten": r.ho_ten, "email": r.email, "ma_nv": r.ma_nv, "chuc_danh": r.chuc_danh,
            "so_dien_thoai": r.so_dien_thoai, "trang_thai": r.trang_thai, "ly_do_tu_choi": r.ly_do_tu_choi,
            "tao_luc": r.tao_luc.isoformat(timespec="minutes") if r.tao_luc else None,
            "duyet_luc": r.duyet_luc.isoformat(timespec="minutes") if r.duyet_luc else None}


@router.post("/dang-ky", status_code=201)
def dang_ky(data: DangKyVao, db: Session = Depends(get_db)):
    """Công khai (chưa có tài khoản). Không tạo tài khoản ngay — chỉ ghi đăng ký chờ duyệt."""
    if (data.website or "").strip():
        return {"ok": True}                                   # bot điền ô ẩn → bỏ qua lặng lẽ
    ten = " ".join((data.ho_ten or "").split())[:120]
    email = (data.email or "").strip().lower()
    if len(ten) < 2:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập họ và tên")
    if len(email) > 150 or not _EMAIL_RE.match(email):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Email không hợp lệ")
    if len(data.mat_khau or "") < 6:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Mật khẩu tối thiểu 6 ký tự")
    if db.query(NguoiDung.id).filter(func.lower(NguoiDung.email) == email).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email này đã có tài khoản — đăng nhập, hoặc nhờ CEO / Admin đặt lại mật khẩu")
    if db.query(DangKyNhanVien.id).filter(func.lower(DangKyNhanVien.email) == email,
                                         DangKyNhanVien.trang_thai == "CHO_DUYET").first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email này đã đăng ký và đang chờ duyệt")
    if (db.query(func.count(DangKyNhanVien.id)).filter(DangKyNhanVien.trang_thai == "CHO_DUYET").scalar() or 0) >= DANG_KY_CHO_TOI_DA:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Đang có quá nhiều đăng ký chờ duyệt — báo quản lý")
    sdt = "".join(c for c in (data.so_dien_thoai or "") if c.isdigit() or c == "+")[:20] or None
    r = DangKyNhanVien(ho_ten=ten, email=email, mat_khau_hash=bam_mat_khau(data.mat_khau),
                       ma_nv=(data.ma_nv or "").strip().upper()[:20] or None,
                       chuc_danh=(data.chuc_danh or "").strip()[:120] or None, so_dien_thoai=sdt,
                       trang_thai="CHO_DUYET", tao_luc=gio_hien_tai())
    db.add(r); db.flush()
    ghi_audit(db, None, "TAO", "dang_ky_nhan_vien", r.id, moi={"email": email, "ho_ten": ten})
    db.commit()
    try:                                                      # nhắn riêng CEO / Admin (nếu bật Chat) — lỗi không chặn đăng ký
        from ..chat_gateway import dang_bat, lay_chat_provider
        if dang_bat():
            cp = lay_chat_provider()
            tin = f"📝 Nhân viên đăng ký tài khoản chấm công: {ten} ({email}) — duyệt ở /cham-cong › Quản lý"
            for (em,) in (db.query(NguoiDung.email).join(VaiTro, VaiTro.id == NguoiDung.vai_tro_id)
                          .filter(VaiTro.ma.in_(("CEO", "ADMIN")), NguoiDung.trang_thai == "HOAT_DONG").all()):
                cp.gui_ca_nhan(em, tin)
    except Exception as e:                                    # noqa: BLE001
        print(f"[DANG_KY] Không nhắn được CEO: {type(e).__name__}: {e}")
    return {"ok": True}


@router.get("/dang-ky")
def ds_dang_ky(db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """CEO / Admin: đăng ký chờ duyệt + 20 đăng ký đã xử lý gần nhất + vai trò + hồ sơ NV chưa có tài khoản (để gắn)."""
    _chi_ceo(nd)
    cho = db.query(DangKyNhanVien).filter(DangKyNhanVien.trang_thai == "CHO_DUYET").order_by(DangKyNhanVien.tao_luc).all()
    xong = (db.query(DangKyNhanVien).filter(DangKyNhanVien.trang_thai != "CHO_DUYET")
            .order_by(DangKyNhanVien.duyet_luc.desc()).limit(20).all())
    vt = [{"ma": v.ma, "ten": v.ten} for v in db.query(VaiTro).order_by(VaiTro.ten).all() if (v.ma or "").upper() != "CEO"]
    hs = db.query(NhanVien).filter(NhanVien.trang_thai == "DANG_LAM", NhanVien.nguoi_dung_id.is_(None)).order_by(NhanVien.ho_ten).all()
    ho_so = [{"id": n.id, "ho_ten": n.ho_ten, "ma": n.ma, "email": (n.email or "").lower() or None} for n in hs]

    def goi_y(r):                                             # hồ sơ có sẵn khớp email → mã NV → họ tên
        for k in (lambda n: n["email"] and n["email"] == r.email, lambda n: r.ma_nv and (n["ma"] or "").upper() == r.ma_nv,
                  lambda n: n["ho_ten"].strip().lower() == r.ho_ten.lower()):
            for n in ho_so:
                if k(n):
                    return n["id"]
        return None
    return {"cho_duyet": [dict(_dk_ra(r), goi_y_nhan_vien_id=goi_y(r)) for r in cho],
            "da_xu_ly": [_dk_ra(r) for r in xong], "vai_tro": vt, "ho_so_chua_tk": ho_so}


class DuyetDangKyVao(BaseModel):
    vai_tro: str
    nhan_vien_id: int | None = None      # gắn vào hồ sơ có sẵn (chưa có tài khoản); None → tạo hồ sơ mới


@router.post("/dang-ky/{dk_id}/duyet")
def duyet_dang_ky(dk_id: int, data: DuyetDangKyVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    _chi_ceo(nd)
    r = db.get(DangKyNhanVien, dk_id)
    if r is None or r.trang_thai != "CHO_DUYET":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đăng ký đang chờ duyệt")
    if (data.vai_tro or "").upper() == "CEO":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không cấp vai trò CEO qua đăng ký")
    vt = db.query(VaiTro).filter_by(ma=data.vai_tro).first()
    if vt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy vị trí / vai trò")
    if db.query(NguoiDung.id).filter(func.lower(NguoiDung.email) == r.email.lower()).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"Email {r.email} đã có tài khoản — từ chối đăng ký này")
    if data.nhan_vien_id:
        nv = db.get(NhanVien, data.nhan_vien_id)
        if nv is None or nv.nguoi_dung_id is not None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Hồ sơ nhân viên không tồn tại hoặc đã gắn tài khoản khác")
    else:
        nv = None
    u = NguoiDung(email=r.email.lower(), mat_khau_hash=r.mat_khau_hash, vai_tro_id=vt.id, trang_thai="HOAT_DONG")
    db.add(u); db.flush()
    if nv is None:
        nv = NhanVien(ho_ten=r.ho_ten, ma=r.ma_nv, chuc_danh=r.chuc_danh, email=r.email.lower(),
                      trang_thai="DANG_LAM", nguoi_dung_id=u.id, ngay_vao_lam=gio_hien_tai().date())
        db.add(nv); db.flush()
    else:
        nv.nguoi_dung_id = u.id
        nv.email = nv.email or r.email.lower()
        nv.ma = nv.ma or r.ma_nv
        nv.chuc_danh = nv.chuc_danh or r.chuc_danh
    r.trang_thai, r.nguoi_dung_id, r.nhan_vien_id = "DA_DUYET", u.id, nv.id
    r.duyet_boi, r.duyet_luc = nd.id, gio_hien_tai()
    ghi_audit(db, nd.id, "DUYET", "dang_ky_nhan_vien", r.id,
              moi={"email": u.email, "vai_tro": vt.ma, "nguoi_dung": u.id, "nhan_vien": nv.id})
    db.commit()
    return dict(_dk_ra(r), nguoi_dung_id=u.id, nhan_vien_id=nv.id, vai_tro=vt.ma)


class TuChoiDangKyVao(BaseModel):
    ly_do: str | None = None


@router.post("/dang-ky/{dk_id}/tu-choi")
def tu_choi_dang_ky(dk_id: int, data: TuChoiDangKyVao, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    _chi_ceo(nd)
    r = db.get(DangKyNhanVien, dk_id)
    if r is None or r.trang_thai != "CHO_DUYET":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đăng ký đang chờ duyệt")
    r.trang_thai, r.ly_do_tu_choi = "TU_CHOI", (data.ly_do or "").strip()[:300] or None
    r.duyet_boi, r.duyet_luc = nd.id, gio_hien_tai()
    ghi_audit(db, nd.id, "TU_CHOI", "dang_ky_nhan_vien", r.id, moi={"email": r.email, "ly_do": r.ly_do_tu_choi})
    db.commit()
    return _dk_ra(r)
