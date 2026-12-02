"""
Module NHÂN SỰ / LƯƠNG — lát cắt dọc thứ sáu.
Điểm mới: QUY TRÌNH DUYỆT TUẦN TỰ (không theo hạn mức tiền):
  NV_HCNS lập lương -> KTT duyệt + hạch toán -> CEO ký cuối.
Dùng primitive chi_vai_tro(...) cho các bước gắn đúng vai trò.
Tính lương (BHXH/TNCN) tách trong luong_service; bút toán trong hach_toan.
"""
from decimal import Decimal
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from sqlalchemy.orm import Session
from sqlalchemy import func
from ..database import get_db
from ..rbac import yeu_cau, chi_vai_tro, muc_cua, THU_BAC
from ..deps import nhan_vien_id_cua, lay_nguoi_dung_hien_tai
from ..audit import ghi_audit
from ..luong_service import tinh_luong
from ..hach_toan import hach_toan_luong
from ..models import (NguoiDung, NhanVien, ChamCong, NghiPhep, BangLuong, KyLuong, ThamSoLuong,
                      NgayNghiOt, BaoCaoNgay, ButToan, NhacViec)
from ..schemas import (NhanVienRa, ChamCongVao, NghiPhepVao, TinhLuongVao, BangLuongRa,
                        HoSoLuongVao, KyLuongVao, ChamCongLuongVao, ThamSoLuongVao, ChamCongImportVao,
                        NgayNghiOtVao, DangKyOtVao, TuChoiOtVao)
import json as _json
from datetime import date, datetime, timedelta
from ..email_gateway import lay_email_provider
from ..config import settings
from decimal import Decimal as _Dec

router = APIRouter(prefix="/nhan-su", tags=["nhan_su"])
MODULE = "nhan_su"
MODULE_WT = "working_time"   # quyền riêng cho Working time & Report (mig 74)


@router.get("/nhan-vien", response_model=list[NhanVienRa])
def ds_nhan_vien(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    return db.query(NhanVien).order_by(NhanVien.id).all()


from pydantic import BaseModel as _NVBase


class NhanVienMoiVao(_NVBase):
    ho_ten: str
    ma: str | None = None
    chuc_danh: str | None = None
    luong_co_ban: float = 0
    luong_dong_bh: float = 0
    so_phu_thuoc: int = 0
    email: str | None = None
    so_tai_khoan: str | None = None
    ngan_hang: str | None = None
    tk_chi_phi: str = "642"


@router.post("/nhan-vien", status_code=201)
def tao_nhan_vien(data: NhanVienMoiVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """Thêm nhân viên mới vào hồ sơ lương (kỳ lương tạo sau sẽ tự gồm người này)."""
    if not data.ho_ten.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Họ tên là bắt buộc")
    if data.ma:
        trung = db.query(NhanVien).filter_by(ma=data.ma).first()
        if trung:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Mã NV '{data.ma}' đã tồn tại")
    nv = NhanVien(ma=data.ma, ho_ten=data.ho_ten.strip(), chuc_danh=data.chuc_danh,
                  luong_co_ban=data.luong_co_ban, luong_dong_bh=data.luong_dong_bh,
                  so_phu_thuoc=data.so_phu_thuoc, email=data.email,
                  so_tai_khoan=data.so_tai_khoan, ngan_hang=data.ngan_hang,
                  tk_chi_phi=data.tk_chi_phi or "642", trang_thai="DANG_LAM")
    db.add(nv); db.flush()
    ghi_audit(db, nd.id, "TAO", "nhan_vien", nv.id, moi={"ho_ten": nv.ho_ten, "chuc_danh": nv.chuc_danh})
    db.commit(); db.refresh(nv)
    return {"id": nv.id, "ma": nv.ma, "ho_ten": nv.ho_ten, "chuc_danh": nv.chuc_danh}


# ----- DUYET: xóa nhân viên (chỉ khi chưa có bảng lương/chấm công) -----
@router.delete("/nhan-vien/{nv_id}")
def xoa_nhan_vien(nv_id: int, ep: bool = False, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Xóa nhân viên thêm nhầm. Chặn khi đã có bảng lương, chấm công, nghỉ phép
    hoặc được tham chiếu trong chứng từ khác (người tạo/duyệt) — khi đó nên
    chuyển trạng thái NGHỈ VIỆC thay vì xóa."""
    from sqlalchemy import text as _sql
    from sqlalchemy.exc import IntegrityError
    nv = db.get(NhanVien, nv_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    refs = [("bảng lương", "bang_luong"), ("chấm công", "cham_cong"),
            ("nghỉ phép", "nghi_phep")]
    ban = []
    for ten_ref, bang in refs:
        try:
            n = db.execute(_sql(f"SELECT COUNT(*) FROM {bang} WHERE nhan_vien_id = :i"),
                           {"i": nv_id}).scalar() or 0
        except Exception:
            n = 0
        if n:
            ban.append(f"{n} {ten_ref}")
    if ban and not ep:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Nhân viên '{nv.ho_ten}' đang gắn với {', '.join(ban)} — không thể xóa. "
            "Hãy dùng trạng thái NGHỈ VIỆC để giữ hồ sơ; hồ sơ TRÙNG TÊN thì CEO/ADMIN có thể ÉP XÓA.")
    if ep:
        # ÉP XÓA hồ sơ trùng: gỡ dữ liệu cá nhân đi kèm. Phiếu lương chỉ gỡ được khi
        # kỳ CHƯA chốt, phiếu chưa duyệt và chưa ghi sổ — vướng thì vẫn chặn (giữ vết kế toán).
        for bl in db.query(BangLuong).filter_by(nhan_vien_id=nv_id).all():
            ky = db.get(KyLuong, bl.thang)
            if (ky is not None and ky.trang_thai == "DA_CHOT") or bl.trang_thai == "DA_DUYET" or _bt_luong_cua(db, [bl.id]):
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"Phiếu lương tháng {bl.thang} của '{nv.ho_ten}' đã chốt/duyệt/ghi sổ — "
                    "không thể ép xóa hồ sơ này (giữ vết kế toán).")
            db.delete(bl); db.flush()
            if ky is not None:
                _cap_nhat_tong_ky(db, ky)
        db.query(ChamCong).filter_by(nhan_vien_id=nv_id).delete(synchronize_session=False)
        db.query(NghiPhep).filter_by(nhan_vien_id=nv_id).delete(synchronize_session=False)
        db.flush()
        # Quét MỌI khóa ngoại trỏ tới nhan_vien: cột cho phép NULL → gỡ tham chiếu
        # (giữ nguyên chứng từ); cột bắt buộc → xóa dòng dữ liệu cá nhân đi kèm.
        fks = db.execute(_sql(
            "SELECT kcu.table_name, kcu.column_name,"
            " (SELECT c.is_nullable FROM information_schema.columns c"
            "   WHERE c.table_name = kcu.table_name AND c.column_name = kcu.column_name LIMIT 1)"
            " FROM information_schema.table_constraints tc"
            " JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name"
            " JOIN information_schema.constraint_column_usage ccu ON tc.constraint_name = ccu.constraint_name"
            " WHERE tc.constraint_type = 'FOREIGN KEY'"
            "   AND ccu.table_name = 'nhan_vien' AND ccu.column_name = 'id'")).all()
        for bang, cot, nullable in fks:
            try:
                with db.begin_nested():
                    if nullable == "YES":
                        db.execute(_sql(f'UPDATE "{bang}" SET "{cot}" = NULL WHERE "{cot}" = :i'),
                                   {"i": nv_id})
                    else:
                        db.execute(_sql(f'DELETE FROM "{bang}" WHERE "{cot}" = :i'), {"i": nv_id})
            except Exception:
                pass
        db.flush()
    ten_cu, ma_cu = nv.ho_ten, nv.ma
    # Dọn tham chiếu mềm — MỖI CÂU 1 SAVEPOINT riêng: câu hỏng không làm độc transaction
    # (bài học: raw SQL fail làm PostgreSQL abort cả transaction → lệnh sau nổ 500)
    for cau in ("UPDATE nguoi_dung SET nhan_vien_id = NULL WHERE nhan_vien_id = :i",
                "UPDATE danh_gia_ky SET nguoi_danh_gia = NULL WHERE nguoi_danh_gia = :i",
                "UPDATE nhac_viec SET nguoi_ho_tro_id = NULL WHERE nguoi_ho_tro_id = :i",
                "UPDATE ngay_nghi_ot SET nguoi_tao = NULL WHERE nguoi_tao = :i",
                "UPDATE ngay_nghi_ot SET nguoi_duyet = NULL WHERE nguoi_duyet = :i",
                "DELETE FROM nhac_viec WHERE nguoi_tao = :i"):
        try:
            with db.begin_nested():
                db.execute(_sql(cau), {"i": nv_id})
        except Exception:
            pass
    try:
        db.delete(nv)
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Nhân viên '{ten_cu}' được tham chiếu trong chứng từ khác (người tạo/duyệt/phụ trách) "
            "— không thể xóa. Hãy dùng trạng thái NGHỈ VIỆC để giữ hồ sơ.")
    ghi_audit(db, nd.id, "XOA", "nhan_vien", nv_id,
              cu={"ma": ma_cu, "ho_ten": ten_cu, "ep_xoa": bool(ep), "da_gan": ban})
    db.commit()
    return {"ok": True, "ho_ten": ten_cu}


# ----- Chấm công -----
@router.post("/cham-cong", status_code=201)
def cham_cong(data: ChamCongVao, db: Session = Depends(get_db),
              nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    cc = db.query(ChamCong).filter_by(nhan_vien_id=data.nhan_vien_id, ngay=data.ngay).first()
    if cc is None:
        cc = ChamCong(nhan_vien_id=data.nhan_vien_id, ngay=data.ngay)
        db.add(cc)
    cc.gio_vao = data.gio_vao or cc.gio_vao
    cc.gio_ra = data.gio_ra or cc.gio_ra
    db.flush()
    from ..audit import ghi_audit
    ghi_audit(db, nd.id, "CHAM_CONG", "cham_cong", cc.id or 0,
              moi={"nhan_vien_id": data.nhan_vien_id, "ngay": str(data.ngay),
                   "gio_vao": str(cc.gio_vao) if cc.gio_vao else None,
                   "gio_ra": str(cc.gio_ra) if cc.gio_ra else None})
    db.commit()
    return {"nhan_vien_id": data.nhan_vien_id, "ngay": str(data.ngay), "trang_thai": "DA_GHI"}


# ----- Nghỉ phép -----
@router.post("/nghi-phep", status_code=201)
def xin_nghi(data: NghiPhepVao, db: Session = Depends(get_db),
             nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    np = NghiPhep(nhan_vien_id=data.nhan_vien_id, tu_ngay=data.tu_ngay,
                  den_ngay=data.den_ngay, loai=data.loai, trang_thai="CHO_DUYET")
    db.add(np); db.flush()
    ghi_audit(db, nd.id, "TAO", "nghi_phep", np.id, moi={"loai": data.loai})
    db.commit()
    return {"id": np.id, "trang_thai": "CHO_DUYET"}


@router.post("/nghi-phep/{np_id}/duyet")
def duyet_nghi(np_id: int, db: Session = Depends(get_db),
               nd: NguoiDung = Depends(yeu_cau(MODULE, "DUYET"))):
    np = db.get(NghiPhep, np_id)
    if np is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đơn")
    if np.trang_thai == "DA_DUYET":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đơn này đã duyệt rồi")
    nv_duyet = nhan_vien_id_cua(db, nd.id)
    if nv_duyet and np.nhan_vien_id == nv_duyet and nd.vai_tro not in ("CEO", "ADMIN"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Không thể tự duyệt đơn nghỉ của chính mình — cần cấp trên duyệt")
    np.trang_thai = "DA_DUYET"
    np.nguoi_duyet = nv_duyet
    from ..audit import ghi_audit
    ghi_audit(db, nd.id, "DUYET", "nghi_phep", np.id,
              moi={"nhan_vien_id": np.nhan_vien_id,
                   "tu_ngay": str(np.tu_ngay), "den_ngay": str(np.den_ngay), "loai": np.loai})
    db.commit()
    return {"id": np.id, "trang_thai": "DA_DUYET"}


# ----- Tính lương cả tháng (NV_HCNS) -> trạng thái CHO_DUYET -----
@router.post("/tinh-luong")
def tinh_luong_thang(data: TinhLuongVao, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    nvs = db.query(NhanVien).filter_by(trang_thai="DANG_LAM").all()
    tong = Decimal(0)
    n = 0
    for nv in nvs:
        bl = db.query(BangLuong).filter_by(nhan_vien_id=nv.id, thang=data.thang).first()
        if bl and bl.trang_thai == "DA_DUYET":
            continue  # đã chốt, không tính lại
        if bl is None:
            bl = BangLuong(nhan_vien_id=nv.id, thang=data.thang)
            # PHÂN BỔ mặc định theo hồ sơ NV (mẫu): thưởng chuyên cần + PC độc hại
            bl.thuong_chuyen_can = getattr(nv, "thuong_chuyen_can", 0) or 0
            bl.pc_doc_hai = getattr(nv, "pc_doc_hai", 0) or 0
            db.add(bl)
        kq = _ap_dung_tinh(db, nv, bl)
        bl.trang_thai = "CHO_DUYET"
        bl.nguoi_duyet_ktt = None
        bl.nguoi_ky_ceo = None
        tong += kq["thuc_linh"]; n += 1
    ghi_audit(db, nd.id, "TAO", "bang_luong", None, moi={"thang": data.thang, "so_nv": n})
    db.commit()
    return {"thang": data.thang, "so_bang_luong": n, "tong_thuc_linh": float(tong)}


@router.get("/bang-luong", response_model=list[BangLuongRa])
def ds_bang_luong(thang: str | None = None, db: Session = Depends(get_db),
                  _=Depends(yeu_cau(MODULE, "XEM"))):
    q = db.query(BangLuong)
    if thang:
        q = q.filter_by(thang=thang)
    return q.order_by(BangLuong.id).all()


# ----- KTT duyệt + hạch toán (bước 1, chỉ KTT/CEO) -----
@router.post("/bang-luong/{thang}/duyet-ktt")
def ktt_duyet(thang: str, db: Session = Depends(get_db),
              nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")),
              __: NguoiDung = Depends(chi_vai_tro("KTT", "CEO"))):
    rows = db.query(BangLuong).filter_by(thang=thang, trang_thai="CHO_DUYET").all()
    chua = [r for r in rows if r.nguoi_duyet_ktt is None]
    if not chua:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không có bảng lương chờ KTT duyệt")
    me = nhan_vien_id_cua(db, nd.id)
    so_bt = 0
    for bl in chua:
        bl.nguoi_duyet_ktt = me
        so_bt += len(hach_toan_luong(db, bl))
    ghi_audit(db, nd.id, "DUYET", "bang_luong", None,
              moi={"thang": thang, "so_bang": len(chua), "so_but_toan": so_bt})
    db.commit()
    return {"thang": thang, "so_bang_ktt_duyet": len(chua), "so_but_toan_luong": so_bt,
            "buoc_tiep": "CEO ký"}


# ----- CEO ký cuối (bước 2, chỉ CEO; yêu cầu KTT đã duyệt) -----
@router.post("/bang-luong/{thang}/ky-ceo")
def ceo_ky(thang: str, db: Session = Depends(get_db),
           nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")),
           __: NguoiDung = Depends(chi_vai_tro("CEO"))):
    rows = db.query(BangLuong).filter_by(thang=thang, trang_thai="CHO_DUYET").all()
    if not rows:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không có bảng lương chờ ký")
    chua_ktt = [r for r in rows if r.nguoi_duyet_ktt is None]
    if chua_ktt:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Còn {len(chua_ktt)} bảng chưa được KTT duyệt — chưa thể ký.")
    me = nhan_vien_id_cua(db, nd.id)
    for bl in rows:
        bl.trang_thai = "DA_DUYET"
        bl.nguoi_ky_ceo = me
    ghi_audit(db, nd.id, "DUYET", "bang_luong", None, moi={"thang": thang, "ky": len(rows)})
    db.commit()
    return {"thang": thang, "so_bang_da_ky": len(rows), "trang_thai": "DA_DUYET"}


# ====================== QUY TRÌNH LƯƠNG ĐẦY ĐỦ ======================
def _f(x):
    return float(x or 0)


def _lay_tham_so_luong(db):
    ts = db.get(ThamSoLuong, 1)
    if ts is None:
        ts = ThamSoLuong(id=1); db.add(ts); db.commit(); db.refresh(ts)
    return ts


def _cfg_luong(db):
    ts = _lay_tham_so_luong(db)
    try:
        bac = _json.loads(ts.bac_thue) if ts.bac_thue else None
    except Exception:
        bac = None
    return {
        "tl_bhxh_nv": ts.tl_bhxh_nv, "tl_bhyt_nv": ts.tl_bhyt_nv, "tl_bhtn_nv": ts.tl_bhtn_nv,
        "tl_bhxh_dn": ts.tl_bhxh_dn, "tl_bhyt_dn": ts.tl_bhyt_dn, "tl_bhtn_dn": ts.tl_bhtn_dn,
        "tl_kpcd_dn": ts.tl_kpcd_dn,
        "tran_bhxh_bhyt": ts.tran_bhxh_bhyt, "tran_bhtn": ts.tran_bhtn,
        "giam_tru_ban_than": ts.giam_tru_ban_than, "giam_tru_phu_thuoc": ts.giam_tru_phu_thuoc,
        "mien_thue_an": ts.mien_thue_an, "hs_ot_thuong": ts.hs_ot_thuong,
        "hs_ot_cuoi_tuan": ts.hs_ot_cuoi_tuan, "hs_ot_le": ts.hs_ot_le,
        "tru_bh_nv": bool(getattr(ts, "tru_bh_nv", False) or False),
        "bac_thue": bac,
    }


def _ap_dung_tinh(db, nv: NhanVien, bl: BangLuong, cfg=None):
    cfg = cfg if cfg is not None else _cfg_luong(db)
    kq = tinh_luong(nv.luong_co_ban, nv.luong_dong_bh, bl.cong_chuan, bl.cong_thuc_te,
                    bl.gio_ot_thuong, bl.gio_ot_cuoi_tuan, bl.gio_ot_le,
                    nv.phu_cap_an, nv.phu_cap_di_lai, nv.phu_cap_dien_thoai, nv.phu_cap_trach_nhiem,
                    nv.so_phu_thuoc, bl.tam_ung,
                    (bl.phu_cap_khac or 0) + (bl.thuong_kpi or 0), bl.ngay_nghi_kpep, bl.so_phut_di_tre, bl.khau_tru_khac,
                    nv.loai_hop_dong, bool(nv.cam_ket_08),
                    thuong_chuyen_can=bl.thuong_chuyen_can or 0, pc_doc_hai=bl.pc_doc_hai or 0,
                    pc_cong_tac=bl.pc_cong_tac or 0, thuong_htcv=bl.thuong_htcv or 0,
                    loai_luong=getattr(nv, "loai_luong", "THANG") or "THANG", cfg=cfg)
    bl.luong_co_ban = nv.luong_co_ban
    for k in ("luong_thuc_te", "ot", "phu_cap", "bhxh", "bhyt", "bhtn",
              "bhxh_dn", "bhyt_dn", "bhtn_dn", "kpcd_dn", "thu_nhap_chiu_thue",
              "thue_tncn", "khau_tru", "thuc_linh", "chi_phi_dn",
              "khau_tru_nghi", "khau_tru_tre", "mien_thue", "giam_tru_gia_canh"):
        setattr(bl, k, kq[k])
    bl.so_phu_thuoc_tinh = kq["so_phu_thuoc"]      # snapshot để phiếu diễn giải đúng số đã dùng
    return kq


def _pl_dict(db, bl: BangLuong, nv: NhanVien = None):
    nv = nv or db.get(NhanVien, bl.nhan_vien_id)
    tong_thu_nhap = (_f(bl.luong_thuc_te) + _f(bl.phu_cap) + _f(bl.ot)
                     + _f(getattr(bl, "thuong_chuyen_can", 0)) + _f(getattr(bl, "pc_doc_hai", 0))
                     + _f(getattr(bl, "pc_cong_tac", 0)) + _f(getattr(bl, "thuong_htcv", 0)))
    return {
        "id": bl.id, "nhan_vien_id": bl.nhan_vien_id, "ho_ten": nv.ho_ten if nv else "",
        "chuc_danh": nv.chuc_danh if nv else "", "thang": bl.thang,
        "ma_so_thue": nv.ma_so_thue if nv else None,
        "so_tai_khoan": nv.so_tai_khoan if nv else None, "ngan_hang": nv.ngan_hang if nv else None,
        "email": (nv.email if nv and nv.email else None),
        "cong_chuan": _f(bl.cong_chuan), "cong_thuc_te": _f(bl.cong_thuc_te),
        "gio_ot_thuong": _f(bl.gio_ot_thuong), "gio_ot_cuoi_tuan": _f(bl.gio_ot_cuoi_tuan),
        "gio_ot_le": _f(bl.gio_ot_le),
        "luong_co_ban": _f(bl.luong_co_ban), "luong_thuc_te": _f(bl.luong_thuc_te),
        "nghi_huong_luong": _f(getattr(bl, "nghi_huong_luong", 0)),
        "thuong_chuyen_can": _f(getattr(bl, "thuong_chuyen_can", 0)),
        "pc_doc_hai": _f(getattr(bl, "pc_doc_hai", 0)), "pc_cong_tac": _f(getattr(bl, "pc_cong_tac", 0)),
        "thuong_htcv": _f(getattr(bl, "thuong_htcv", 0)),
        "loai_luong": getattr(nv, "loai_luong", "THANG") if nv else "THANG",
        "pc_an": _f(nv.phu_cap_an) if nv else 0, "pc_di_lai": _f(nv.phu_cap_di_lai) if nv else 0,
        "pc_dien_thoai": _f(nv.phu_cap_dien_thoai) if nv else 0,
        "pc_trach_nhiem": _f(nv.phu_cap_trach_nhiem) if nv else 0,
        "phu_cap": _f(bl.phu_cap), "phu_cap_khac": _f(bl.phu_cap_khac), "thuong_kpi": _f(bl.thuong_kpi), "ot": _f(bl.ot),
        "ngay_nghi_kpep": _f(bl.ngay_nghi_kpep), "so_phut_di_tre": int(bl.so_phut_di_tre or 0),
        "khau_tru_nghi": _f(bl.khau_tru_nghi), "khau_tru_tre": _f(bl.khau_tru_tre),
        "khau_tru_khac": _f(bl.khau_tru_khac), "tong_thu_nhap": tong_thu_nhap,
        "bhxh": _f(bl.bhxh), "bhyt": _f(bl.bhyt), "bhtn": _f(bl.bhtn),
        "bhxh_dn": _f(bl.bhxh_dn), "bhyt_dn": _f(bl.bhyt_dn), "bhtn_dn": _f(bl.bhtn_dn),
        "kpcd_dn": _f(bl.kpcd_dn), "loai_hop_dong": ((nv.loai_hop_dong or "CHINH_THUC") if nv else None),
        "thu_nhap_chiu_thue": _f(bl.thu_nhap_chiu_thue), "thue_tncn": _f(bl.thue_tncn),
        "mien_thue": _f(getattr(bl, "mien_thue", 0)),
        "giam_tru_gia_canh": _f(getattr(bl, "giam_tru_gia_canh", 0)),
        "so_phu_thuoc_tinh": int(getattr(bl, "so_phu_thuoc_tinh", 0) or 0),
        "tam_ung": _f(bl.tam_ung), "khau_tru": _f(bl.khau_tru), "thuc_linh": _f(bl.thuc_linh),
        "chi_phi_dn": _f(bl.chi_phi_dn), "trang_thai": bl.trang_thai,
        "email_sent": bool(bl.email_sent),
    }


def _cap_nhat_tong_ky(db, ky: KyLuong):
    rows = db.query(BangLuong).filter_by(thang=ky.thang).all()
    ky.tong_thu_nhap = sum((_Dec(str(_f(r.luong_thuc_te) + _f(r.phu_cap) + _f(r.ot))) for r in rows), _Dec(0))
    ky.tong_thuc_linh = sum((_Dec(str(_f(r.thuc_linh))) for r in rows), _Dec(0))
    ky.tong_chi_phi_dn = sum((_Dec(str(_f(r.chi_phi_dn))) for r in rows), _Dec(0))


# ----- Tham số lương theo luật -----
@router.get("/tham-so-luong")
def lay_tham_so_luong_ep(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    ts = _lay_tham_so_luong(db)
    try:
        bac = _json.loads(ts.bac_thue) if ts.bac_thue else []
    except Exception:
        bac = []
    return {k: _f(getattr(ts, k)) for k in (
        "tl_bhxh_nv", "tl_bhyt_nv", "tl_bhtn_nv", "tl_bhxh_dn", "tl_bhyt_dn", "tl_bhtn_dn", "tl_kpcd_dn",
        "tran_bhxh_bhyt", "tran_bhtn", "giam_tru_ban_than", "giam_tru_phu_thuoc",
        "mien_thue_an", "hs_ot_thuong", "hs_ot_cuoi_tuan", "hs_ot_le",
        "luong_co_so", "luong_toi_thieu_vung",
        "tn_nguong_khau_tru", "tn_tl_thue_cu_tru", "tn_tl_thue_khong_cu_tru", "tn_nguong_khong_tien_mat")} | {
        "bac_thue": bac, "tru_bh_nv": bool(ts.tru_bh_nv)}


@router.put("/tham-so-luong")
def cap_nhat_tham_so_luong(data: ThamSoLuongVao, db: Session = Depends(get_db),
                           nd: NguoiDung = Depends(yeu_cau(MODULE, "DUYET"))):
    ts = _lay_tham_so_luong(db)
    for k in ("tl_bhxh_nv", "tl_bhyt_nv", "tl_bhtn_nv", "tl_bhxh_dn", "tl_bhyt_dn", "tl_bhtn_dn", "tl_kpcd_dn",
              "tran_bhxh_bhyt", "tran_bhtn", "giam_tru_ban_than", "giam_tru_phu_thuoc",
              "mien_thue_an", "hs_ot_thuong", "hs_ot_cuoi_tuan", "hs_ot_le",
              "luong_co_so", "luong_toi_thieu_vung",
              "tn_nguong_khau_tru", "tn_tl_thue_cu_tru", "tn_tl_thue_khong_cu_tru", "tn_nguong_khong_tien_mat"):
        v = getattr(data, k)
        if v is not None:
            setattr(ts, k, v)
    if data.bac_thue is not None:
        ts.bac_thue = _json.dumps(data.bac_thue)
    if data.tru_bh_nv is not None:
        # Công tắc CHÍNH SÁCH: chỉ đổi khi người dùng chủ động lưu từ màn Tham số lương.
        ts.tru_bh_nv = bool(data.tru_bh_nv)
    ghi_audit(db, nd.id, "CAP_NHAT", "tham_so_luong", 1, moi={"cap_nhat": True})
    db.commit()
    return lay_tham_so_luong_ep(db)


# ----- Nhận dữ liệu chấm công từ app chấm công (đẩy theo kỳ) -----
@router.post("/ky-luong/{thang}/cham-cong-import")
def import_cham_cong(thang: str, data: ChamCongImportVao, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ky = db.get(KyLuong, thang)
    if ky is None or ky.trang_thai == "DA_CHOT":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Kỳ chưa tạo hoặc đã chốt — không thể nhập chấm công.")
    cfg = _cfg_luong(db)
    cap_nhat, khong_thay = 0, []
    for rec in data.ban_ghi:
        nv = None
        if rec.nhan_vien_id:
            nv = db.get(NhanVien, rec.nhan_vien_id)
        elif rec.ma:
            nv = db.query(NhanVien).filter_by(ma=rec.ma).first()
        if nv is None:
            khong_thay.append(rec.ma or rec.nhan_vien_id); continue
        bl = db.query(BangLuong).filter_by(nhan_vien_id=nv.id, thang=thang).first()
        if bl is None:
            khong_thay.append(nv.ma or nv.id); continue
        for k in ("cong_thuc_te", "gio_ot_thuong", "gio_ot_cuoi_tuan", "gio_ot_le",
                  "ngay_nghi_kpep", "so_phut_di_tre"):
            v = getattr(rec, k)
            if v is not None:
                setattr(bl, k, v)
        _ap_dung_tinh(db, nv, bl, cfg)
        cap_nhat += 1
    _cap_nhat_tong_ky(db, ky)
    ghi_audit(db, nd.id, "IMPORT", "cham_cong", None, moi={"thang": thang, "so_ban_ghi": cap_nhat})
    db.commit()
    return {"thang": thang, "cap_nhat": cap_nhat, "khong_tim_thay": khong_thay}


# ===================== WORKING TIME & OVERTIME (BLLĐ 2019) =====================
_WT_NHAN_ANH = "[Chấm công ảnh]"          # ghi chú dòng tăng ca do app chấm công ảnh tự ghi (app/cham_cong_anh_cong.py)
_WT_TU_DONG = ("Tăng ca và giờ vào / ra được ghi TỰ ĐỘNG khi chụp ảnh bắt đầu / kết thúc ở app Chấm công tác vụ "
               "(/cham-cong). Nhân viên chỉ đăng ký nghỉ phép ở đây; cần điều chỉnh tăng ca thì báo quản lý / HR.")
_WT_OT = ("OT_THUONG", "OT_CUOI_TUAN", "OT_LE")
_WT_NGHI = ("NGHI_PHEP", "KHONG_PHEP", "NGHI_LE",
            "VIEC_RIENG_CO_LUONG", "VIEC_RIENG_KHONG_LUONG", "NGHI_BU",
            "NGHI_OM_BHXH", "NGHI_THAI_SAN")   # ốm đau/thai sản: quỹ BHXH chi trả — ghi vết làm hồ sơ chế độ
# Trần luật: Đ105 (8h/ngày), Đ107 (OT ≤50%/ngày = 4h, ≤40h/tháng, ≤200h/năm — đặc thù 300h),
# Đ113 (phép năm 12 ngày), Đ125 (không phép ≥5 ngày/tháng hoặc ≥20 ngày/năm → căn cứ sa thải)
_WT_OT_NGAY, _WT_OT_THANG, _WT_OT_NAM, _WT_PHEP_NAM = 4, 40, 200, 12


def _wt_canh_bao(db, nv_id: int, ngay):
    """Cảnh báo vượt trần luật cho 1 NV tính đến tháng của `ngay`."""
    from datetime import date as _d
    y, m = ngay.year, ngay.month
    dau_thang = _d(y, m, 1)
    cuoi_thang = _d(y + 1, 1, 1) if m == 12 else _d(y, m + 1, 1)
    rows = db.query(NgayNghiOt).filter(NgayNghiOt.nhan_vien_id == nv_id,
                                       NgayNghiOt.trang_thai == "DA_DUYET",
                                       NgayNghiOt.ngay >= _d(y, 1, 1),
                                       NgayNghiOt.ngay <= _d(y, 12, 31)).all()
    cb = []
    ot_ngay = sum(float(r.so_gio or 0) for r in rows if r.loai in _WT_OT and r.ngay == ngay)
    ot_thang = sum(float(r.so_gio or 0) for r in rows
                   if r.loai in _WT_OT and dau_thang <= r.ngay < cuoi_thang)
    ot_nam = sum(float(r.so_gio or 0) for r in rows if r.loai in _WT_OT)
    phep_nam = sum(float(r.so_ngay or 0) for r in rows if r.loai == "NGHI_PHEP")
    kp_thang = sum(float(r.so_ngay or 0) for r in rows
                   if r.loai == "KHONG_PHEP" and dau_thang <= r.ngay < cuoi_thang)
    kp_nam = sum(float(r.so_ngay or 0) for r in rows if r.loai == "KHONG_PHEP")
    if ot_ngay > _WT_OT_NGAY:
        cb.append(f"OT {ot_ngay:g}h trong ngày {ngay:%d/%m} — vượt 50% giờ làm bình thường (tối đa 4h/ngày, Đ107)")
    if ot_thang > _WT_OT_THANG:
        cb.append(f"OT tháng {m:02d} đã {ot_thang:g}h — vượt trần 40h/tháng (Đ107)")
    if ot_nam > 300:
        cb.append(f"OT năm {y} đã {ot_nam:g}h — vượt cả trần 300h/năm ngành đặc thù (Đ107)")
    elif ot_nam > _WT_OT_NAM:
        cb.append(f"OT năm {y} đã {ot_nam:g}h — vượt trần 200h/năm (Đ107; tối đa 300h ngành đặc thù có thông báo)")
    if phep_nam > _WT_PHEP_NAM:
        cb.append(f"Đã nghỉ phép {phep_nam:g} ngày trong năm — vượt 12 ngày chuẩn (Đ113; kiểm tra thâm niên +1 ngày/5 năm, Đ114)")
    if kp_thang >= 5:
        cb.append(f"Nghỉ không phép {kp_thang:g} ngày trong tháng — đủ căn cứ xử lý kỷ luật sa thải (≥5 ngày cộng dồn/30 ngày, Đ125)")
    elif kp_nam >= 20:
        cb.append(f"Nghỉ không phép {kp_nam:g} ngày trong năm — đủ căn cứ xử lý kỷ luật sa thải (≥20 ngày cộng dồn/365 ngày, Đ125)")
    return cb


def _wt_so_lieu_luong(db, nv_id: int, thang: str):
    """Gom số liệu WT ĐÃ DUYỆT của 1 NV cho 1 tháng lương: giờ OT theo loại +
    ngày nghỉ bị khấu trừ (không phép, việc riêng không lương, phép vượt 12 ngày/năm).
    Trả None nếu tháng đó NV không có bản ghi WT nào (giữ nguyên chấm công tay)."""
    from datetime import date as _d
    y, m = int(thang[:4]), int(thang[5:7])
    dau_thang = _d(y, m, 1)
    cuoi_thang = _d(y + 1, 1, 1) if m == 12 else _d(y, m + 1, 1)
    rows = db.query(NgayNghiOt).filter(NgayNghiOt.nhan_vien_id == nv_id,
                                       NgayNghiOt.trang_thai == "DA_DUYET",
                                       NgayNghiOt.ngay >= _d(y, 1, 1),
                                       NgayNghiOt.ngay < cuoi_thang).all()
    thang_rs = [r for r in rows if r.ngay >= dau_thang]
    if not thang_rs:
        return None
    gio = lambda lo: sum(float(r.so_gio or 0) for r in thang_rs if r.loai == lo)
    ngay_ = lambda lo: sum(float(r.so_ngay or 0) for r in thang_rs if r.loai == lo)
    # phép vượt quota 12 ngày/năm PHÁT SINH trong tháng này → ngày không lương (Đ113)
    phep_truoc = sum(float(r.so_ngay or 0) for r in rows
                     if r.loai == "NGHI_PHEP" and r.ngay < dau_thang)
    phep_vuot = (max(0.0, phep_truoc + ngay_("NGHI_PHEP") - _WT_PHEP_NAM)
                 - max(0.0, phep_truoc - _WT_PHEP_NAM))
    khong_luong = ngay_("KHONG_PHEP") + ngay_("VIEC_RIENG_KHONG_LUONG") + phep_vuot
    return {"gio_ot_thuong": gio("OT_THUONG"), "gio_ot_cuoi_tuan": gio("OT_CUOI_TUAN"),
            "gio_ot_le": gio("OT_LE"), "ngay_nghi_kpep": round(khong_luong, 1)}


def _wt_dong_bo_luong(db, nv_id: int, ngay) -> bool:
    """Đồng bộ WT tháng chứa `ngay` vào bảng lương của NV (nếu kỳ đã sinh & chưa chốt).
    Gọi sau khi duyệt / HR ghi / xóa bản ghi WT — cột tăng ca & khấu trừ tự cập nhật."""
    thang = f"{ngay.year:04d}-{ngay.month:02d}"
    ky = db.get(KyLuong, thang)
    if ky is None or ky.trang_thai == "DA_CHOT":
        return False
    bl = db.query(BangLuong).filter_by(nhan_vien_id=nv_id, thang=thang).first()
    nv = db.get(NhanVien, nv_id)
    if bl is None or nv is None:
        return False
    wt = _wt_so_lieu_luong(db, nv_id, thang) or \
        {"gio_ot_thuong": 0, "gio_ot_cuoi_tuan": 0, "gio_ot_le": 0, "ngay_nghi_kpep": 0}
    bl.gio_ot_thuong = wt["gio_ot_thuong"]
    bl.gio_ot_cuoi_tuan = wt["gio_ot_cuoi_tuan"]
    bl.gio_ot_le = wt["gio_ot_le"]
    bl.ngay_nghi_kpep = wt["ngay_nghi_kpep"]
    _ap_dung_tinh(db, nv, bl)
    _cap_nhat_tong_ky(db, ky)
    return True


@router.get("/working-time")
def ds_working_time(thang: str | None = None, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(yeu_cau(MODULE_WT, "XEM"))):
    """Bảng kiểm soát Working time & Overtime: chi tiết tháng + tổng hợp năm/tháng
    từng NV kèm cảnh báo vượt trần Bộ luật Lao động 2019."""
    from datetime import date as _d
    thang = thang or _d.today().strftime("%Y-%m")
    try:
        y, m = int(thang[:4]), int(thang[5:7])
        dau_thang = _d(y, m, 1)
    except (ValueError, IndexError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tháng không hợp lệ (YYYY-MM)")
    cuoi_thang = _d(y + 1, 1, 1) if m == 12 else _d(y, m + 1, 1)
    rows_ca = db.query(NgayNghiOt).filter(NgayNghiOt.ngay >= _d(y, 1, 1),
                                          NgayNghiOt.ngay <= _d(y, 12, 31)).all()
    rows_nam = [r for r in rows_ca if r.trang_thai == "DA_DUYET"]
    nvs = [v for v in db.query(NhanVien).order_by(NhanVien.id).all()
           if (v.trang_thai or "DANG_LAM") == "DANG_LAM"]
    ten = {v.id: v for v in nvs}
    danh_sach = [{"id": r.id, "nhan_vien_id": r.nhan_vien_id,
                  "ma": ten[r.nhan_vien_id].ma if r.nhan_vien_id in ten else None,
                  "ho_ten": ten[r.nhan_vien_id].ho_ten if r.nhan_vien_id in ten else f"NV #{r.nhan_vien_id}",
                  "ngay": str(r.ngay), "loai": r.loai, "so_gio": _f(r.so_gio),
                  "so_ngay": _f(r.so_ngay), "ghi_chu": r.ghi_chu,
                  "trang_thai": r.trang_thai, "ly_do_tu_choi": r.ly_do_tu_choi,
                  "tt_tu": r.tt_tu, "tt_den": r.tt_den,
                  "so_gio_dang_ky": _f(r.so_gio_dang_ky) if r.so_gio_dang_ky is not None else None,
                  "ket_qua_cv": r.ket_qua_cv, "bc_ot_ghi_chu": r.bc_ot_ghi_chu,
                  "bc_ot_luc": str(r.bc_ot_luc) if r.bc_ot_luc else None}
                 for r in sorted(rows_ca, key=lambda x: (x.ngay, x.nhan_vien_id))
                 if dau_thang <= r.ngay < cuoi_thang]
    # danh sách chờ duyệt (mọi tháng) cho người có quyền duyệt
    cho_duyet = [{"id": r.id, "nhan_vien_id": r.nhan_vien_id,
                  "ho_ten": ten[r.nhan_vien_id].ho_ten if r.nhan_vien_id in ten else f"NV #{r.nhan_vien_id}",
                  "ngay": str(r.ngay), "loai": r.loai, "so_gio": _f(r.so_gio),
                  "so_ngay": _f(r.so_ngay), "ghi_chu": r.ghi_chu}
                 for r in sorted((x for x in rows_ca if x.trang_thai == "CHO_DUYET"),
                                 key=lambda x: x.ngay, reverse=True)][:100]
    tong_hop = []
    for v in nvs:
        rs = [r for r in rows_nam if r.nhan_vien_id == v.id]
        thang_rs = [r for r in rs if dau_thang <= r.ngay < cuoi_thang]
        gio = lambda lst, lo: sum(float(r.so_gio or 0) for r in lst if r.loai == lo)
        ngay_ = lambda lst, lo: sum(float(r.so_ngay or 0) for r in lst if r.loai == lo)
        ot_thang = sum(gio(thang_rs, lo) for lo in _WT_OT)
        ot_nam = sum(gio(rs, lo) for lo in _WT_OT)
        cb = []
        if ot_thang > _WT_OT_THANG:
            cb.append(f"OT tháng {ot_thang:g}h > 40h (Đ107)")
        if ot_nam > 300:
            cb.append(f"OT năm {ot_nam:g}h > 300h (Đ107)")
        elif ot_nam > _WT_OT_NAM:
            cb.append(f"OT năm {ot_nam:g}h > 200h (Đ107)")
        if ngay_(rs, "NGHI_PHEP") > _WT_PHEP_NAM:
            cb.append(f"Phép {ngay_(rs, 'NGHI_PHEP'):g} ngày > 12 (Đ113)")
        if ngay_(thang_rs, "KHONG_PHEP") >= 5:
            cb.append("Không phép ≥5 ngày/tháng — căn cứ sa thải (Đ125)")
        elif ngay_(rs, "KHONG_PHEP") >= 20:
            cb.append("Không phép ≥20 ngày/năm — căn cứ sa thải (Đ125)")
        tong_hop.append({
            "nhan_vien_id": v.id, "ma": v.ma, "ho_ten": v.ho_ten, "chuc_danh": v.chuc_danh,
            "phep_nam": ngay_(rs, "NGHI_PHEP"), "quota_phep": _WT_PHEP_NAM,
            "khong_phep_thang": ngay_(thang_rs, "KHONG_PHEP"),
            "khong_phep_nam": ngay_(rs, "KHONG_PHEP"),
            "viec_rieng_nam": ngay_(rs, "VIEC_RIENG_CO_LUONG") + ngay_(rs, "VIEC_RIENG_KHONG_LUONG"),
            "nghi_le_nam": ngay_(rs, "NGHI_LE"), "nghi_bu_nam": ngay_(rs, "NGHI_BU"),
            "ot_thuong": gio(thang_rs, "OT_THUONG"), "ot_cuoi_tuan": gio(thang_rs, "OT_CUOI_TUAN"),
            "ot_le": gio(thang_rs, "OT_LE"), "ot_thang": ot_thang, "ot_nam": ot_nam,
            "canh_bao": cb})
    # Bảng kiểm soát (tổng hợp theo NV) chỉ dành cho CEO / ADMIN / Trưởng P. Quản lý nội bộ
    if (nd.vai_tro.ma if nd.vai_tro else "").upper() not in ("CEO", "ADMIN", "TP_QLNB"):
        tong_hop = []
    # duoc_duyet: người xem có quyền DUYỆT Working time không — app điện thoại /cham-cong chỉ hiện nút Duyệt khi True
    duoc_duyet = THU_BAC.get(muc_cua(db, nd.vai_tro_id, MODULE_WT), 0) >= THU_BAC["DUYET"]
    return {"thang": thang, "danh_sach": danh_sach, "tong_hop": tong_hop, "cho_duyet": cho_duyet,
            "duoc_duyet": duoc_duyet}


@router.post("/working-time", status_code=201)
def ghi_working_time(data: NgayNghiOtVao, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(yeu_cau(MODULE_WT, "THAO_TAC"))):
    """Ghi nhận nghỉ / tăng ca. Nghỉ nhiều ngày (den_ngay) → tạo từng dòng/ngày, bỏ Chủ nhật.
    Trùng (NV + ngày + loại) → cập nhật dòng cũ. Trả kèm cảnh báo vượt trần luật."""
    from datetime import timedelta
    nv = db.get(NhanVien, data.nhan_vien_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    loai = (data.loai or "").upper()
    if loai not in _WT_OT + _WT_NGHI:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Loại không hợp lệ")
    la_ot = loai in _WT_OT
    if la_ot:
        gio = float(data.so_gio or 0)
        if not (0 < gio <= 16):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập số giờ tăng ca (0–16h)")
        cac_ngay = [data.ngay]
    else:
        den = data.den_ngay or data.ngay
        if den < data.ngay:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đến ngày phải sau Từ ngày")
        if (den - data.ngay).days > 60:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Khoảng nghỉ tối đa 60 ngày/lần ghi")
        cac_ngay = [data.ngay + timedelta(days=i) for i in range((den - data.ngay).days + 1)]
        if len(cac_ngay) > 1:            # nghỉ dài ngày: bỏ Chủ nhật (ngày nghỉ hằng tuần)
            cac_ngay = [d for d in cac_ngay if d.weekday() != 6]
    so_ngay = float(data.so_ngay or 1)
    if not la_ot and so_ngay not in (0.5, 1):
        so_ngay = 1
    nguoi_ghi = nhan_vien_id_cua(db, nd.id)
    them, cap_nhat = 0, 0
    for d in cac_ngay:
        cu = db.query(NgayNghiOt).filter_by(nhan_vien_id=nv.id, ngay=d, loai=loai).first()
        if cu is not None:
            cu.so_gio = data.so_gio or 0
            cu.so_ngay = so_ngay if not la_ot else 0
            cu.ghi_chu = data.ghi_chu
            cu.trang_thai = "DA_DUYET"      # HR ghi trực tiếp = đã duyệt
            cu.nguoi_duyet = nguoi_ghi
            cu.ly_do_tu_choi = None
            cap_nhat += 1
        else:
            db.add(NgayNghiOt(nhan_vien_id=nv.id, ngay=d, loai=loai,
                              so_gio=(data.so_gio or 0) if la_ot else 0,
                              so_ngay=0 if la_ot else so_ngay, ghi_chu=data.ghi_chu,
                              nguoi_tao=nguoi_ghi, trang_thai="DA_DUYET",
                              nguoi_duyet=nguoi_ghi))
            them += 1
    db.flush()
    canh_bao = _wt_canh_bao(db, nv.id, data.ngay)
    # gợi ý chọn đúng loại theo thứ trong tuần (Chủ nhật = ngày nghỉ hằng tuần)
    if la_ot and loai == "OT_THUONG" and data.ngay.weekday() == 6:
        canh_bao.append("Ngày này là Chủ nhật — tăng ca ngày nghỉ hằng tuần phải trả ≥200% (Đ98): chọn loại Tăng ca cuối tuần")
    if la_ot and loai == "OT_CUOI_TUAN" and data.ngay.weekday() < 5:
        canh_bao.append("Ngày này là ngày làm việc trong tuần — kiểm tra lại loại tăng ca (ngày thường ≥150%)")
    # tự cập nhật bảng lương các tháng bị ảnh hưởng (nếu kỳ đã sinh & chưa chốt)
    dong_bo = False
    for thang_d in {(d.year, d.month) for d in cac_ngay}:
        from datetime import date as _d
        if _wt_dong_bo_luong(db, nv.id, _d(thang_d[0], thang_d[1], 1)):
            dong_bo = True
    ghi_audit(db, nd.id, "TAO", "ngay_nghi_ot", nv.id,
              moi={"loai": loai, "ngay": str(data.ngay), "so_dong": them + cap_nhat,
                   "dong_bo_luong": dong_bo})
    db.commit()
    return {"them": them, "cap_nhat": cap_nhat, "canh_bao": canh_bao, "dong_bo_luong": dong_bo}


class BaoCaoOtVao(_NVBase):
    tt_tu: str            # "17:30"
    tt_den: str           # "20:00" (nhỏ hơn tt_tu = qua nửa đêm)
    ket_qua_cv: str
    ghi_chu: str | None = None


def _phut(hhmm: str) -> int:
    h, m = str(hhmm).strip().split(":")
    h, m = int(h), int(m)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError
    return h * 60 + m


@router.post("/working-time/{wt_id}/bao-cao-ot")
def bao_cao_ot(wt_id: int, data: BaoCaoOtVao, db: Session = Depends(get_db),
               nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Overtime Report: sau khi OT được duyệt, người tăng ca báo cáo giờ THỰC TẾ
    (trễ nhất 8h sau khi kết thúc) + kết quả công việc. Giờ thực tế THAY giờ đăng ký
    trong Ghi nhận Nghỉ/Tăng ca — bảng lương tính theo số thực."""
    r = db.get(NgayNghiOt, wt_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy bản ghi tăng ca")
    if r.loai not in _WT_OT:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bản ghi này không phải tăng ca")
    if (r.ghi_chu or "").startswith(_WT_NHAN_ANH):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Tăng ca này lấy giờ thực tế từ ảnh chấm công — không cần báo cáo lại")
    if r.trang_thai != "DA_DUYET":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Chỉ báo cáo được tăng ca ĐÃ DUYỆT")
    me = nhan_vien_id_cua(db, nd.id)
    la_qtv = (nd.vai_tro.ma if nd.vai_tro else "").upper() in ("CEO", "ADMIN")
    if r.nhan_vien_id != me and not la_qtv:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ báo cáo được tăng ca của chính mình")
    if not (data.ket_qua_cv or "").strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập kết quả công việc chi tiết")
    try:
        p1, p2 = _phut(data.tt_tu), _phut(data.tt_den)
    except Exception:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Giờ không hợp lệ (định dạng HH:MM)")
    if p2 <= p1:
        p2 += 24 * 60                      # ca qua nửa đêm
    gio_tt = round((p2 - p1) / 60, 2)
    if not (0 < gio_tt <= 16):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Số giờ thực tế phải trong khoảng 0–16h")
    cu = {"so_gio": _f(r.so_gio), "tt_tu": r.tt_tu, "tt_den": r.tt_den}
    if r.so_gio_dang_ky is None:
        r.so_gio_dang_ky = r.so_gio        # giữ lại số giờ ĐĂNG KÝ để đối chiếu
    r.tt_tu, r.tt_den = data.tt_tu.strip(), data.tt_den.strip()
    r.so_gio = gio_tt                      # giờ THỰC TẾ — nguồn tính lương
    r.ket_qua_cv = data.ket_qua_cv.strip()
    r.bc_ot_ghi_chu = (data.ghi_chu or "").strip() or None
    from ..nhac_viec_service import gio_hien_tai
    r.bc_ot_luc = gio_hien_tai()
    ghi_audit(db, nd.id, "BAO_CAO_OT", "ngay_nghi_ot", r.id, cu=cu,
              moi={"tt_tu": r.tt_tu, "tt_den": r.tt_den, "so_gio_tt": gio_tt,
                   "ket_qua_cv": r.ket_qua_cv[:150]})
    db.flush()
    _wt_dong_bo_luong(db, r.nhan_vien_id, r.ngay)   # lương tính lại theo giờ thực tế
    db.commit()
    return {"ok": True, "so_gio_thuc_te": gio_tt,
            "so_gio_dang_ky": _f(r.so_gio_dang_ky), "bc_ot_luc": str(r.bc_ot_luc)}


_WT_LOAI_HOP_LE = {"NGHI_PHEP", "KHONG_PHEP", "NGHI_LE", "VIEC_RIENG_CO_LUONG",
                   "VIEC_RIENG_KHONG_LUONG", "NGHI_BU", "NGHI_OM_BHXH", "NGHI_THAI_SAN",
                   "OT_THUONG", "OT_CUOI_TUAN", "OT_LE"}


class WtSuaVao(_NVBase):
    ngay: date | None = None
    loai: str | None = None
    so_gio: Decimal | None = None
    so_ngay: Decimal | None = None
    ghi_chu: str | None = None


@router.put("/working-time/{wt_id}")
def sua_working_time(wt_id: int, data: WtSuaVao, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(yeu_cau(MODULE_WT, "DUYET"))):
    """Quản lý sửa bản ghi nghỉ/tăng ca (ngày, loại, số giờ/ngày, ghi chú).
    Bản ghi ĐÃ DUYỆT: sửa xong tự đồng bộ lại bảng lương (kỳ chưa chốt)."""
    r = db.get(NgayNghiOt, wt_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy bản ghi")
    cu = {"ngay": str(r.ngay), "loai": r.loai, "so_gio": _f(r.so_gio),
          "so_ngay": _f(r.so_ngay), "ghi_chu": r.ghi_chu, "trang_thai": r.trang_thai}
    ngay_cu = r.ngay
    if data.ngay is not None:
        r.ngay = data.ngay
    if data.loai:
        if data.loai not in _WT_LOAI_HOP_LE:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Loại không hợp lệ")
        r.loai = data.loai
    if data.so_gio is not None:
        if not (0 <= float(data.so_gio) <= 16):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Số giờ phải trong khoảng 0–16h")
        r.so_gio = data.so_gio
    if data.so_ngay is not None:
        if not (0 <= float(data.so_ngay) <= 60):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Số ngày không hợp lệ")
        r.so_ngay = data.so_ngay
    if data.ghi_chu is not None:
        r.ghi_chu = data.ghi_chu.strip()[:300] or None
    ghi_audit(db, nd.id, "SUA", "ngay_nghi_ot", r.id, cu=cu,
              moi=data.model_dump(exclude_none=True, mode="json"))
    db.flush()
    if r.trang_thai == "DA_DUYET":
        _wt_dong_bo_luong(db, r.nhan_vien_id, ngay_cu)
        if r.ngay != ngay_cu:
            _wt_dong_bo_luong(db, r.nhan_vien_id, r.ngay)
    db.commit()
    return {"ok": True, "id": r.id, "ngay": str(r.ngay), "loai": r.loai,
            "so_gio": _f(r.so_gio), "so_ngay": _f(r.so_ngay), "trang_thai": r.trang_thai}


@router.put("/working-time/cua-toi/{wt_id}")
def sua_dang_ky_cua_toi(wt_id: int, data: WtSuaVao, db: Session = Depends(get_db),
                        nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """(Ngừng từ 01/12/2026) NV không tự sửa tăng ca — tăng ca ghi tự động từ app chấm công ảnh."""
    raise HTTPException(status.HTTP_400_BAD_REQUEST, _WT_TU_DONG)
    nv_id = _wt_nv_cua_toi(db, nd)
    r = db.get(NgayNghiOt, wt_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đăng ký")
    if r.nhan_vien_id != nv_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ sửa được đăng ký của chính mình")
    if r.trang_thai != "CHO_DUYET":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Đăng ký đã được duyệt/từ chối — liên hệ quản lý nếu cần sửa.")
    if r.loai not in _WT_OT:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bản ghi này không phải đăng ký tăng ca")
    cu = {"ngay": str(r.ngay), "loai": r.loai, "so_gio": _f(r.so_gio), "ghi_chu": r.ghi_chu}
    if data.ngay is not None:
        r.ngay = data.ngay
        r.loai = _wt_loai_ngay(r.ngay)
    if data.so_gio is not None:
        if not (0 < float(data.so_gio) <= 16):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Số giờ tăng ca phải trong khoảng 0–16h")
        r.so_gio = data.so_gio
    if data.ghi_chu is not None:
        r.ghi_chu = data.ghi_chu.strip()[:300] or None
    ghi_audit(db, nd.id, "SUA", "ngay_nghi_ot", r.id, cu=cu,
              moi=data.model_dump(exclude_none=True, mode="json"))
    db.commit()
    return {"ok": True, "id": r.id, "ngay": str(r.ngay), "loai": r.loai, "so_gio": _f(r.so_gio)}


@router.delete("/working-time/{wt_id}")
def xoa_working_time(wt_id: int, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    r = db.get(NgayNghiOt, wt_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy bản ghi")
    nv_id, ngay_xoa = r.nhan_vien_id, r.ngay
    ghi_audit(db, nd.id, "XOA", "ngay_nghi_ot", wt_id, cu={"loai": r.loai, "ngay": str(r.ngay)})
    db.delete(r); db.flush()
    _wt_dong_bo_luong(db, nv_id, ngay_xoa)   # rút số liệu khỏi bảng lương nếu kỳ chưa chốt
    db.commit()
    return {"da_xoa": True}


# ----- Nhân viên tự đăng ký tăng ca → chờ duyệt (chỉ cần đăng nhập) -----
def _wt_nv_cua_toi(db, nd) -> int:
    nv_id = nhan_vien_id_cua(db, nd.id)
    if not nv_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Tài khoản của bạn ({nd.email}) chưa gắn với hồ sơ nhân viên — nhờ CEO/Admin gắn ở Hồ sơ lương: "
            "bấm 🔑 ở dòng của bạn rồi «🔗 Gắn tài khoản có sẵn vào hồ sơ», nhập đúng email này.")
    return nv_id


# Lịch nghỉ lễ nhà nước (Đ112): lễ dương lịch cố định hằng năm + lễ âm lịch/liền kề chốt theo năm
_WT_LE_CO_DINH = {"01-01", "04-30", "05-01", "09-02"}
_WT_LE_THEO_NAM = {
    2026: {"2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20",  # Tết Bính Ngọ (5 ngày)
           "2026-04-26",                                                          # Giỗ Tổ 10/3 ÂL
           "2026-09-01"},                                                         # liền kề Quốc khánh
}


def _wt_loai_ngay(d) -> str:
    """Phân loại OT theo lịch: ngày lễ → OT_LE; Chủ nhật → OT_CUOI_TUAN; còn lại OT_THUONG.
    (Công chuẩn 26 — thứ Bảy tính ngày làm việc bình thường.)"""
    s = str(d)
    if s[5:] in _WT_LE_CO_DINH or s in _WT_LE_THEO_NAM.get(d.year, set()):
        return "OT_LE"
    return "OT_CUOI_TUAN" if d.weekday() == 6 else "OT_THUONG"


@router.post("/working-time/dang-ky", status_code=201)
def dang_ky_ot(data: DangKyOtVao, db: Session = Depends(get_db),
               nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """NV tự đăng ký NGHỈ PHÉP cho chính mình (chờ duyệt).
    ⏱ Từ 01/12/2026 (anh Hiếu): NV KHÔNG tự đăng ký tăng ca nữa — giờ vào/ra và tăng ca ghi TỰ ĐỘNG từ app chấm công
    ảnh /cham-cong (app/cham_cong_anh_cong.py). HR / quản lý vẫn ghi tăng ca tay ở POST /working-time."""
    from datetime import timedelta
    if (data.loai or "").upper() != "NGHI_PHEP":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, _WT_TU_DONG)
    nv_id = _wt_nv_cua_toi(db, nd)
    # ĐĂNG KÝ NGHỈ PHÉP tự phục vụ (chờ duyệt): Từ ngày → Đến ngày, bỏ Chủ nhật, mỗi ngày = 1 ngày phép
    if (data.loai or "").upper() == "NGHI_PHEP":
        den = data.den_ngay or data.ngay
        if den < data.ngay:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đến ngày phải sau Từ ngày")
        if (den - data.ngay).days > 31:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Mỗi lần đăng ký phép tối đa 31 ngày")
        cac_ngay = [data.ngay + timedelta(days=i) for i in range((den - data.ngay).days + 1)]
        cac_ngay = [d_ for d_ in cac_ngay if d_.weekday() != 6]
        if not cac_ngay:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Khoảng chọn chỉ có Chủ nhật — không cần đăng ký phép")
        ket_qua = []
        for ng in cac_ngay:
            cu = db.query(NgayNghiOt).filter_by(nhan_vien_id=nv_id, ngay=ng, loai="NGHI_PHEP").first()
            if cu is not None and cu.trang_thai == "DA_DUYET":
                raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                    f"Ngày {ng:%d/%m} đã có phép ĐÃ DUYỆT — liên hệ quản lý nếu cần sửa.")
            gc = (data.ghi_chu or "").strip()[:300] or None
            if cu is not None:
                cu.so_ngay = 1; cu.so_gio = 0; cu.ghi_chu = gc
                cu.trang_thai = "CHO_DUYET"; cu.ly_do_tu_choi = None; cu.nguoi_duyet = None
            else:
                db.add(NgayNghiOt(nhan_vien_id=nv_id, ngay=ng, loai="NGHI_PHEP", so_gio=0,
                                  so_ngay=1, ghi_chu=gc, nguoi_tao=nv_id, trang_thai="CHO_DUYET"))
            ket_qua.append({"ngay": str(ng), "loai": "NGHI_PHEP", "so_ngay": 1})
        ghi_audit(db, nd.id, "DANG_KY_PHEP", "ngay_nghi_ot", nv_id, moi={"phan": ket_qua})
        db.commit()
        chat = None
        try:
            from ..chat_gateway import lay_chat_provider, dang_bat
            if dang_bat():
                nvv = db.get(NhanVien, nv_id)
                text = (f"🌴 {nvv.ho_ten if nvv else 'Nhân viên'} xin NGHỈ PHÉP "
                        f"{cac_ngay[0]:%d/%m}"
                        + (f" → {cac_ngay[-1]:%d/%m}" if len(cac_ngay) > 1 else "")
                        + f" ({len(cac_ngay)} ngày)"
                        + (f" — {data.ghi_chu}" if data.ghi_chu else "")
                        + " · chờ duyệt trong SVWS")
                lay_chat_provider().gui_phong(text)
                chat = {"ok": True}
        except Exception as e:
            chat = {"loi": str(e)[:120]}
        return {"phan": ket_qua, "chat": chat}
    phan = []                                    # [(ngay, so_gio, khung_gio)]
    if data.tu_gio is not None and data.den_gio is not None:
        t1, t2 = int(data.tu_gio), int(data.den_gio)
        n1, n2 = data.ngay, data.den_ngay or data.ngay
        if not (0 <= t1 <= 23) or not (1 <= t2 <= 24):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Giờ không hợp lệ (Từ: 0–23, Đến: 1–24)")
        if n2 == n1:
            if t2 <= t1:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Giờ Đến phải sau giờ Từ")
            phan = [(n1, t2 - t1, f"{t1}h–{t2}h")]
        elif n2 == n1 + timedelta(days=1):
            phan = [(n1, 24 - t1, f"{t1}h–24h")]
            if t2 > 0 and t2 < 24:
                phan.append((n2, t2, f"0h–{t2}h"))
        else:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Chỉ đăng ký trong ngày hoặc ca qua đêm (Đến ngày = ngày kế tiếp)")
        if not (0 < sum(p[1] for p in phan) <= 16):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tổng giờ tăng ca phải trong khoảng 0–16h")
    else:
        # tương thích cách cũ: gửi thẳng loai + so_gio
        loai_cu = (data.loai or "").upper()
        if loai_cu not in _WT_OT:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Thiếu khung giờ đăng ký (Từ / Đến)")
        gio = float(data.so_gio or 0)
        if not (0 < gio <= 16):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Số giờ tăng ca phải trong khoảng 0–16h")
        phan = [(data.ngay, gio, None)]
    ket_qua = []
    for ng, gio, khung in phan:
        loai = _wt_loai_ngay(ng) if (data.tu_gio is not None) else (data.loai or "").upper()
        cu = db.query(NgayNghiOt).filter_by(nhan_vien_id=nv_id, ngay=ng, loai=loai).first()
        if cu is not None and cu.trang_thai == "DA_DUYET":
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"Ngày {ng:%d/%m} đã có tăng ca loại này ĐÃ DUYỆT — liên hệ quản lý nếu cần sửa.")
        gc = " · ".join(x for x in ((data.ghi_chu or "").strip(), khung) if x)[:300] or None
        if cu is not None:
            cu.so_gio = gio; cu.ghi_chu = gc
            cu.trang_thai = "CHO_DUYET"; cu.ly_do_tu_choi = None; cu.nguoi_duyet = None
        else:
            db.add(NgayNghiOt(nhan_vien_id=nv_id, ngay=ng, loai=loai, so_gio=gio,
                              so_ngay=0, ghi_chu=gc, nguoi_tao=nv_id, trang_thai="CHO_DUYET"))
        ket_qua.append({"ngay": str(ng), "loai": loai, "so_gio": gio})
    ghi_audit(db, nd.id, "DANG_KY_OT", "ngay_nghi_ot", nv_id,
              moi={"phan": ket_qua})
    db.commit()
    # Báo lên NHÓM (Google Chat) giống tin nhắc việc — nuốt lỗi, không làm hỏng đăng ký
    chat = None
    try:
        from ..chat_gateway import lay_chat_provider, dang_bat
        if dang_bat():
            nvv = db.get(NhanVien, nv_id)
            nhan = {"OT_THUONG": "ngày thường", "OT_CUOI_TUAN": "Chủ nhật", "OT_LE": "ngày lễ 🎌"}
            dong = [f"🕐 *ĐĂNG KÝ TĂNG CA — {nvv.ho_ten if nvv else ('NV#' + str(nv_id))}*"]
            for p in ket_qua:
                ng = p["ngay"]
                dong.append(f"• Ngày {ng[8:10]}/{ng[5:7]}: {float(p['so_gio']):g}h ({nhan.get(p['loai'], p['loai'])})")
            if data.tu_gio is not None and data.den_gio is not None:
                dong.append(f"• Khung giờ: {int(data.tu_gio)}h–{int(data.den_gio)}h")
            if (data.ghi_chu or "").strip():
                dong.append(f"• Ghi chú: {data.ghi_chu.strip()[:200]}")
            dong.append("• Trạng thái: ⏳ CHỜ DUYỆT — quản lý vào Working time & Report → Duyệt tăng ca")
            chat = lay_chat_provider().gui_phong("\n".join(dong))
    except Exception:
        chat = {"loi": "gui_chat_hong"}
    return {"ok": True, "trang_thai": "CHO_DUYET", "phan": ket_qua, "chat": chat}


@router.get("/working-time/cua-toi")
def wt_cua_toi(db: Session = Depends(get_db),
               nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Đăng ký tăng ca của chính mình trong năm + tổng OT đã duyệt tháng này / năm nay."""
    from datetime import date as _d
    nv_id = _wt_nv_cua_toi(db, nd)
    hom_nay = _d.today()
    rows = db.query(NgayNghiOt).filter(
        NgayNghiOt.nhan_vien_id == nv_id, NgayNghiOt.loai.in_(_WT_OT + ("NGHI_PHEP",)),
        NgayNghiOt.ngay >= _d(hom_nay.year, 1, 1)).order_by(NgayNghiOt.ngay.desc()).all()
    thang_nay = hom_nay.strftime("%Y-%m")
    ot_thang = sum(float(r.so_gio or 0) for r in rows
                   if r.trang_thai == "DA_DUYET" and str(r.ngay)[:7] == thang_nay)
    ot_nam = sum(float(r.so_gio or 0) for r in rows if r.trang_thai == "DA_DUYET")
    phep_nam = sum(float(r.so_ngay or 0) for r in rows
                   if r.loai == "NGHI_PHEP" and r.trang_thai == "DA_DUYET")
    return {"danh_sach": [{"id": r.id, "ngay": str(r.ngay), "loai": r.loai,
                           "so_gio": _f(r.so_gio), "so_ngay": _f(r.so_ngay), "ghi_chu": r.ghi_chu,
                           "trang_thai": r.trang_thai, "ly_do_tu_choi": r.ly_do_tu_choi,
                           "tt_tu": r.tt_tu, "tt_den": r.tt_den,
                           "so_gio_dang_ky": _f(r.so_gio_dang_ky) if r.so_gio_dang_ky is not None else None,
                           "ket_qua_cv": r.ket_qua_cv, "bc_ot_ghi_chu": r.bc_ot_ghi_chu,
                           "bc_ot_luc": str(r.bc_ot_luc) if r.bc_ot_luc else None}
                          for r in rows],
            "ot_thang": ot_thang, "ot_nam": ot_nam, "phep_nam": phep_nam}


@router.delete("/working-time/cua-toi/{wt_id}")
def huy_dang_ky_ot(wt_id: int, db: Session = Depends(get_db),
                   nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """NV hủy đăng ký tăng ca của mình khi còn CHỜ DUYỆT."""
    nv_id = _wt_nv_cua_toi(db, nd)
    r = db.get(NgayNghiOt, wt_id)
    if r is None or r.nhan_vien_id != nv_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đăng ký của bạn")
    if r.trang_thai != "CHO_DUYET":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ hủy được đăng ký còn chờ duyệt")
    if r.loai in _WT_OT and (r.ghi_chu or "").startswith(_WT_NHAN_ANH):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, _WT_TU_DONG)
    from ..audit import ghi_audit
    ghi_audit(db, nd.id, "HUY_DK_OT", "ngay_nghi_ot", r.id,
              cu={"nhan_vien_id": r.nhan_vien_id,
                  "ngay": str(getattr(r, "ngay", None)) if getattr(r, "ngay", None) else None,
                  "loai": getattr(r, "loai", None)})
    db.delete(r); db.commit()
    return {"da_huy": True}


@router.post("/working-time/{wt_id}/duyet")
def duyet_ot(wt_id: int, db: Session = Depends(get_db),
             nd: NguoiDung = Depends(yeu_cau(MODULE_WT, "DUYET"))):
    r = db.get(NgayNghiOt, wt_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đăng ký")
    if r.trang_thai != "CHO_DUYET":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đăng ký này không ở trạng thái chờ duyệt")
    r.trang_thai = "DA_DUYET"
    r.nguoi_duyet = nhan_vien_id_cua(db, nd.id)
    db.flush()
    canh_bao = _wt_canh_bao(db, r.nhan_vien_id, r.ngay)
    dong_bo = _wt_dong_bo_luong(db, r.nhan_vien_id, r.ngay)   # tự cập nhật bảng lương nếu kỳ đã sinh
    ghi_audit(db, nd.id, "DUYET", "ngay_nghi_ot", wt_id,
              moi={"ngay": str(r.ngay), "so_gio": _f(r.so_gio), "dong_bo_luong": dong_bo})
    db.commit()
    return {"ok": True, "canh_bao": canh_bao, "dong_bo_luong": dong_bo}


@router.post("/working-time/{wt_id}/tu-choi")
def tu_choi_ot(wt_id: int, data: TuChoiOtVao = TuChoiOtVao(), db: Session = Depends(get_db),
               nd: NguoiDung = Depends(yeu_cau(MODULE_WT, "DUYET"))):
    r = db.get(NgayNghiOt, wt_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đăng ký")
    if r.trang_thai != "CHO_DUYET":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đăng ký này không ở trạng thái chờ duyệt")
    r.trang_thai = "TU_CHOI"
    r.nguoi_duyet = nhan_vien_id_cua(db, nd.id)
    r.ly_do_tu_choi = (data.ly_do or "").strip()[:300] or None
    ghi_audit(db, nd.id, "TU_CHOI", "ngay_nghi_ot", wt_id, moi={"ly_do": r.ly_do_tu_choi})
    db.commit()
    return {"ok": True}


# ============ Daily Report — báo cáo công việc hằng ngày ============
class BaoCaoNgayVao(_NVBase):
    ngay: str | None = None
    da_lam: str = ""
    ket_qua: str = ""
    kho_khan: str | None = None
    ke_hoach: str | None = None
    so_gio: float | None = 0
    ma_lien_quan: str | None = None
    # mig 154: giao việc — 4 trường này CHỈ CEO nhập; nhân viên chọn việc đã giao qua giao_viec_id (mig 155)
    giao_viec_email: str | None = None
    ten_cong_viec: str | None = None
    cv_bat_dau: str | None = None
    cv_ket_thuc: str | None = None
    giao_viec_id: int | None = None
    tien_do: float | None = None                # mig 159: % tiến độ công việc (0–100) — BẮT BUỘC


def _la_ceo(nd) -> bool:
    """Người được giao việc / nhập 4 thông tin giao việc: CEO và ADMIN (anh Hiếu mở thêm cho Admin 26/10/2026)."""
    return (nd.vai_tro.ma if getattr(nd, "vai_tro", None) else "").upper() in ("CEO", "ADMIN")


_GV_TRUONG = ("giao_viec_email", "ten_cong_viec", "cv_bat_dau", "cv_ket_thuc")


def _bc_co_gv_tho(data) -> bool:
    """Có gửi giá trị (khác rỗng) cho một trong 4 trường giao việc không."""
    return any((getattr(data, k, None) or "").strip() if isinstance(getattr(data, k, None), str)
               else getattr(data, k, None) is not None for k in _GV_TRUONG)


def _bc_giao_viec(data) -> dict:
    """Kiểm tra + chuẩn hóa 4 trường giao việc (đều tùy chọn)."""
    import re as _re
    email = (data.giao_viec_email or "").strip().lower() or None
    if email and not _re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Email người được giao việc không hợp lệ")
    bd = kt = None
    try:
        bd = date.fromisoformat(data.cv_bat_dau) if (data.cv_bat_dau or "").strip() else None
        kt = date.fromisoformat(data.cv_ket_thuc) if (data.cv_ket_thuc or "").strip() else None
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày bắt đầu / kết thúc công việc không hợp lệ (YYYY-MM-DD)")
    if bd and kt and kt < bd:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày kết thúc công việc phải sau hoặc cùng ngày bắt đầu")
    return {"giao_viec_email": email, "ten_cong_viec": (data.ten_cong_viec or "").strip()[:250] or None,
            "cv_bat_dau": bd, "cv_ket_thuc": kt}


def _bc_ra(r: BaoCaoNgay, nv: NhanVien | None = None) -> dict:
    return {"id": r.id, "nhan_vien_id": r.nhan_vien_id, "ngay": str(r.ngay),
            "da_lam": r.da_lam or "", "ket_qua": r.ket_qua or "",
            "kho_khan": r.kho_khan, "ke_hoach": r.ke_hoach,
            "so_gio": _f(r.so_gio), "ma_lien_quan": r.ma_lien_quan,
            "giao_viec_email": r.giao_viec_email, "ten_cong_viec": r.ten_cong_viec,
            "cv_bat_dau": str(r.cv_bat_dau) if r.cv_bat_dau else None,
            "cv_ket_thuc": str(r.cv_ket_thuc) if r.cv_ket_thuc else None,
            "giao_viec_id": r.giao_viec_id,
            "tien_do": _f(r.tien_do) if getattr(r, "tien_do", None) is not None else None,
            "ho_ten": (nv.ho_ten if nv else None), "ma_nv": (nv.ma if nv else None)}


@router.post("/bao-cao-ngay", status_code=201)
def gui_bao_cao_ngay(data: BaoCaoNgayVao, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Nhân viên gửi/cập nhật báo cáo công việc của CHÍNH MÌNH cho một ngày (upsert theo ngày)."""
    nv_id = _wt_nv_cua_toi(db, nd)
    ngay = (data.ngay or "").strip() or str(date.today())
    try:
        ng = date.fromisoformat(ngay)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày không hợp lệ (YYYY-MM-DD)")
    if not (data.da_lam or "").strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Vui lòng nhập nội dung công việc đã làm")
    td = _bc_tien_do_bat_buoc(data.tien_do)
    from ..models import GiaoViec
    gv_id = None
    if data.giao_viec_id:
        g = db.get(GiaoViec, data.giao_viec_id)
        if g is None or g.nhan_vien_id != nv_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Công việc được giao không hợp lệ (không phải việc giao cho bạn)")
        gv_id = g.id
        gv_ = {"giao_viec_email": g.email, "ten_cong_viec": g.ten_cong_viec, "cv_bat_dau": g.bat_dau, "cv_ket_thuc": g.ket_thuc}
        if g.ma_du_an and not (data.ma_lien_quan or "").strip():
            data.ma_lien_quan = g.ma_du_an
    elif _bc_co_gv_tho(data):
        if not _la_ceo(nd):
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Chỉ CEO / Admin được nhập / sửa Người nhận việc, Tên công việc, Ngày bắt đầu, Ngày kết thúc — "
                                "hãy chọn trong «Công việc được giao»")
        gv_ = _bc_giao_viec(data)
    else:
        gv_ = None          # không chọn việc: bỏ chọn thì xóa bản chụp; CEO đã nhập tay thì giữ nguyên
    r = db.query(BaoCaoNgay).filter(BaoCaoNgay.nhan_vien_id == nv_id,
                                    BaoCaoNgay.ngay == ng).first()
    moi = r is None
    gv_cu = None if moi else r.giao_viec_id
    if moi:
        r = BaoCaoNgay(nhan_vien_id=nv_id, ngay=ng)
        db.add(r)
    r.tien_do = _Dec(str(td))
    r.da_lam = (data.da_lam or "").strip()
    r.ket_qua = (data.ket_qua or "").strip()
    r.kho_khan = (data.kho_khan or "").strip() or None
    r.ke_hoach = (data.ke_hoach or "").strip() or None
    r.so_gio = _Dec(str(data.so_gio or 0))
    r.ma_lien_quan = (data.ma_lien_quan or "").strip()[:120] or None
    if gv_ is None:
        if r.giao_viec_id is not None:
            for k in _GV_TRUONG:
                setattr(r, k, None)
    else:
        for k, v in gv_.items():
            setattr(r, k, v)
    r.giao_viec_id = gv_id
    db.flush()
    # ⏱ mig 159: việc gắn báo cáo nhớ % mới nhất; đổi việc thì tính lại cả việc cũ; so với thời gian → cảnh báo ngay
    from ..tien_do_service import cap_nhat_giao_viec, canh_bao_khi_gui, thong_bao_hoan_thanh
    from ..nhac_viec_service import gio_hien_tai as _gio_td
    g_moi = db.get(GiaoViec, gv_id) if gv_id else None
    kq_td = cap_nhat_giao_viec(db, g_moi, _gio_td()) if g_moi is not None else {}
    if gv_cu and gv_cu != gv_id:
        g_cu = db.get(GiaoViec, gv_cu)
        if g_cu is not None:
            cap_nhat_giao_viec(db, g_cu, _gio_td())
    canh_bao = canh_bao_khi_gui(r, g_moi)
    ghi_audit(db, nd.id, "TAO" if moi else "SUA", "bao_cao_ngay", r.id,
              moi={"ngay": str(ng), "so_gio": _f(r.so_gio), "tien_do": td})
    db.commit()
    out = {"ok": True, "id": r.id, "moi": moi, "tien_do": td, "canh_bao_tien_do": canh_bao,
           "hoan_thanh": bool(kq_td.get("vua_100"))}
    if kq_td.get("vua_100"):
        out["thong_bao"] = thong_bao_hoan_thanh(db, g_moi, db.get(NhanVien, nv_id), ng)
    return out


def _bc_tien_do_bat_buoc(v) -> float:
    """% tiến độ công việc: bắt buộc, 0–100, làm tròn 1 chữ số."""
    if v is None or (isinstance(v, str) and not v.strip()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Vui lòng nhập % tiến độ công việc (0–100)")
    try:
        td = float(v)
    except (TypeError, ValueError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "% tiến độ công việc không hợp lệ")
    if not (0 <= td <= 100):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "% tiến độ công việc phải từ 0 đến 100")
    return round(td, 1)


@router.get("/bao-cao-ngay/cua-toi")
def bao_cao_cua_toi(thang: str | None = None, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Danh sách báo cáo của chính mình trong tháng (mặc định tháng hiện tại)."""
    nv_id = _wt_nv_cua_toi(db, nd)
    thang = (thang or str(date.today())[:7]).strip()
    q = db.query(BaoCaoNgay).filter(BaoCaoNgay.nhan_vien_id == nv_id)
    if len(thang) == 7:
        q = q.filter(func.to_char(BaoCaoNgay.ngay, "YYYY-MM") == thang)
    rows = q.order_by(BaoCaoNgay.ngay.desc()).all()
    tep = _bc_tep_map(db, [r.id for r in rows])
    from ..tien_do_service import nguong_lech
    return {"danh_sach": [dict(_bc_ra(r), tep=tep.get(r.id, [])) for r in rows], "nhan_vien_id": nv_id, "thang": thang,
            "tien_do_lech_diem": nguong_lech()}


@router.get("/bao-cao-ngay")
def ds_bao_cao_ngay(ngay: str | None = None, thang: str | None = None, tu: str | None = None, den: str | None = None,
                    nhan_vien_id: int | None = None, db: Session = Depends(get_db),
                    _=Depends(yeu_cau(MODULE_WT, "XEM"))):
    """Quản lý xem báo cáo của toàn công ty — lọc theo ngày / tháng / khoảng ngày (tu..den) / nhân viên.
    Kèm ngay_gan_nhat = ngày gần nhất có báo cáo (để trang mở sẵn ngày đó khi hôm nay chưa ai gửi)."""
    q = db.query(BaoCaoNgay, NhanVien).join(NhanVien, BaoCaoNgay.nhan_vien_id == NhanVien.id)
    if nhan_vien_id:
        q = q.filter(BaoCaoNgay.nhan_vien_id == nhan_vien_id)
    if ngay:
        q = q.filter(BaoCaoNgay.ngay == ngay)
    elif tu or den:
        if tu:
            q = q.filter(BaoCaoNgay.ngay >= tu)
        if den:
            q = q.filter(BaoCaoNgay.ngay <= den)
    elif thang and len(thang) == 7:
        q = q.filter(func.to_char(BaoCaoNgay.ngay, "YYYY-MM") == thang)
    else:
        q = q.filter(BaoCaoNgay.ngay == str(date.today()))
    rows = q.order_by(BaoCaoNgay.ngay.desc(), NhanVien.ma).all()
    tep = _bc_tep_map(db, [r.id for r, _ in rows])
    gan_nhat = db.query(func.max(BaoCaoNgay.ngay)).scalar()
    return {"danh_sach": [dict(_bc_ra(r, nv), tep=tep.get(r.id, [])) for r, nv in rows],
            "ngay_gan_nhat": str(gan_nhat) if gan_nhat else None}


def _thang_khoang(thang: str | None, hom_nay: date):
    """'YYYY-MM' → (ngày đầu, ngày cuối) của tháng; mặc định tháng hiện tại."""
    import calendar
    t = (thang or str(hom_nay)[:7]).strip()
    try:
        y, m = int(t[:4]), int(t[5:7])
        return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1]), f"{y:04d}-{m:02d}"
    except Exception:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tháng không hợp lệ (YYYY-MM)")


@router.get("/bao-cao-ngay/tong-hop")
def bao_cao_tong_hop(thang: str | None = None, nhan_vien_id: int | None = None, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Tổng hợp báo cáo trong tháng (từng ngày: đã báo cáo / chưa / không phải báo cáo + kết quả) + TỈ LỆ hoàn thành.
    Mặc định của chính mình; xem người khác cần quyền XEM Working time."""
    from .. import bao_cao_ngay_service as bs
    from ..nhac_viec_service import ngay_hien_tai
    hom_nay = ngay_hien_tai()
    tu, den, thang = _thang_khoang(thang, hom_nay)
    nv_id = _wt_nv_cua_toi(db, nd) if not nhan_vien_id else nhan_vien_id
    if nhan_vien_id and nhan_vien_id != nhan_vien_id_cua(db, nd.id):
        if THU_BAC.get(muc_cua(db, nd.vai_tro_id, MODULE_WT), 0) < THU_BAC["XEM"]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ xem được tổng hợp báo cáo của chính mình")
    nv = db.get(NhanVien, nv_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    bc, ot, nghi, viec = bs.nap_du_lieu(db, [nv_id], tu, den)
    kq = bs.tong_hop_nv(nv, bc, ot, nghi, viec, tu, den, hom_nay)
    ad = bs.ngay_ap_dung()
    kq.update({"thang": thang, "nhan_vien_id": nv_id, "ho_ten": nv.ho_ten, "hom_nay": str(hom_nay),
               "tinh_tu": str(ad) if ad else None})
    return kq


@router.get("/bao-cao-ngay/thieu-cua-toi")
def bao_cao_thieu_cua_toi(db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Các ngày (14 ngày gần nhất, không gồm hôm nay) mà tôi PHẢI báo cáo nhưng chưa báo cáo — cho dải nhắc trong app.
    Tài khoản chưa gắn hồ sơ thì trả rỗng (không báo lỗi)."""
    from .. import bao_cao_ngay_service as bs
    from ..nhac_viec_service import ngay_hien_tai
    nv_id = nhan_vien_id_cua(db, nd.id)
    if not nv_id:
        return {"ngay": [], "nhan_vien_id": None}
    return {"ngay": bs.thieu_gan_day(db, nv_id, ngay_hien_tai()), "nhan_vien_id": nv_id}


@router.get("/bao-cao-ngay/ty-le")
def bao_cao_ty_le(thang: str | None = None, db: Session = Depends(get_db),
                  _=Depends(yeu_cau(MODULE_WT, "XEM"))):
    """Tỉ lệ hoàn thành báo cáo của TỪNG nhân viên đang làm trong tháng (người chưa có tài khoản: không tính)."""
    from .. import bao_cao_ngay_service as bs
    from ..nhac_viec_service import ngay_hien_tai
    hom_nay = ngay_hien_tai()
    tu, den, thang = _thang_khoang(thang, hom_nay)
    cap = bs.nv_du_dieu_kien(db)
    bc, ot, nghi, viec = bs.nap_du_lieu(db, [nv.id for nv, _ in cap], tu, den)
    out = {}
    for nv, _u in cap:
        t = bs.tong_hop_nv(nv, bc, ot, nghi, viec, tu, den, hom_nay)
        out[str(nv.id)] = {"can": t["can"], "xong": t["xong"], "thieu": t["thieu"], "ty_le": t["ty_le"]}
    tong_can = sum(v["can"] for v in out.values())
    tong_xong = sum(v["xong"] for v in out.values())
    return {"thang": thang, "nhan_vien": out, "can": tong_can, "xong": tong_xong,
            "ty_le": round(100.0 * tong_xong / tong_can, 1) if tong_can else None}


@router.get("/bao-cao-ngay/phai-bao-cao")
def bao_cao_phai_ngay(ngay: str | None = None, db: Session = Depends(get_db),
                      _=Depends(yeu_cau(MODULE_WT, "XEM"))):
    """Ai PHẢI báo cáo ngày `ngay` (mặc định hôm nay) — cho bảng «Danh mục nhân sự — báo cáo theo ngày»."""
    from .. import bao_cao_ngay_service as bs
    from ..nhac_viec_service import ngay_hien_tai
    try:
        ng = date.fromisoformat(ngay) if ngay else ngay_hien_tai()
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày không hợp lệ (YYYY-MM-DD)")
    ds = bs.ds_phai_bao_cao(db, ng)
    return {"ngay": str(ng), "phai": [x["nhan_vien_id"] for x in ds],
            "da_bao_cao": sum(1 for x in ds if x["da_bao_cao"])}


@router.get("/bao-cao-ngay/nhac-xem")
def bao_cao_nhac_xem(ngay: str | None = None, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """XEM TRƯỚC (không gửi): ai thiếu báo cáo ngày `ngay` (mặc định hôm qua) và nội dung tin sẽ gửi."""
    from .. import bao_cao_ngay_service as bs
    from ..models import BaoCaoNhac
    from ..nhac_viec_service import ngay_hien_tai
    try:
        ng = date.fromisoformat(ngay) if ngay else ngay_hien_tai() - timedelta(days=1)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày không hợp lệ (YYYY-MM-DD)")
    ds = bs.ds_thieu_bao_cao(db, ng)
    da = {r.nhan_vien_id for r in db.query(BaoCaoNhac).filter(BaoCaoNhac.ngay == ng, BaoCaoNhac.ket_qua == "OK").all()}
    for x in ds:
        x["da_nhac"] = x["nhan_vien_id"] in da
    chua = [x for x in ds if x["co_viec"] and not x["da_nhac"]]     # chỉ người nhận việc mới bị nhắc tên
    return {"ngay": str(ng), "thieu": ds, "se_gui": len(chua),
            "noi_dung": (bs.noi_dung_chung(ng, chua) if chua else "")}


@router.post("/bao-cao-ngay/nhac")
def bao_cao_nhac_tay(ngay: str | None = None, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """GỬI NGAY tin nhắc chưa hoàn thành báo cáo ngày `ngay` (mặc định hôm qua); người đã được nhắc rồi thì bỏ qua."""
    from .. import bao_cao_ngay_service as bs
    from ..nhac_viec_service import ngay_hien_tai
    try:
        ng = date.fromisoformat(ngay) if ngay else ngay_hien_tai() - timedelta(days=1)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày không hợp lệ (YYYY-MM-DD)")
    kq = bs.gui_nhac(db, ng, "TAY", nd.id)
    ghi_audit(db, nd.id, "NHAC", "bao_cao_ngay", None, moi={"ngay": str(ng), "da_gui": kq["da_gui"]})
    db.commit()
    return kq


@router.get("/ma-du-an")
def ds_ma_du_an(db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Droplist «Mã dự án» (Working time & Report): mã ĐƠN HÀNG (DA / DV / TM / …) chưa Hoàn thành
    + mã DỰ ÁN đã đặt tên mà chưa Hoàn thành. Không có số tiền. Mọi người đã đăng nhập đều xem được."""
    from ..models import DonHang, DuAn, KhachHang
    out = {}
    # chỉ lấy đúng các cột cần (không nạp cả đơn + chi tiết dòng hàng)
    for so, tt, kh in (db.query(DonHang.so, DonHang.trang_thai, KhachHang.ten)
                       .outerjoin(KhachHang, KhachHang.id == DonHang.khach_hang_id)
                       .filter(DonHang.so.isnot(None), DonHang.so != "", DonHang.trang_thai != "HOAN_THANH")
                       .order_by(DonHang.id.desc()).all()):
        ma = (so or "").strip().upper()
        if ma:
            out.setdefault(ma, {"ma": ma, "ten": kh or "", "nguon": "DON_HANG", "trang_thai": tt})
    for ma0, ten, tt in (db.query(DuAn.ma, DuAn.ten, DuAn.trang_thai)
                         .filter(DuAn.ma.isnot(None), DuAn.ma != "", DuAn.trang_thai != "HOAN_THANH")
                         .order_by(DuAn.id.desc()).all()):
        ma = (ma0 or "").strip().upper()
        if ma:
            out.setdefault(ma, {"ma": ma, "ten": ten or "", "nguon": "DU_AN", "trang_thai": str(tt)})
    return sorted(out.values(), key=lambda x: x["ma"])


# ============ 📌 Giao việc — CHỈ CEO / ADMIN nhập / sửa / xóa (mig 155); nhắn người nhận qua Google Chat ============
class GiaoViecVao(_NVBase):
    email: str                                  # người nhận việc
    ten_cong_viec: str
    bat_dau: str | None = None
    ket_thuc: str | None = None
    ma_du_an: str | None = None                 # mig 156: chọn từ /nhan-su/ma-du-an


def _gv_ra(g, nv=None) -> dict:
    return {"id": g.id, "nhan_vien_id": g.nhan_vien_id, "email": g.email, "ten_cong_viec": g.ten_cong_viec,
            "bat_dau": str(g.bat_dau) if g.bat_dau else None, "ket_thuc": str(g.ket_thuc) if g.ket_thuc else None,
            "ma_du_an": g.ma_du_an,
            # mig 159: % mới nhất theo báo cáo + so với thời gian (hôm nay)
            "tien_do": float(g.tien_do) if getattr(g, "tien_do", None) is not None else None,
            "hoan_thanh_luc": str(g.hoan_thanh_luc)[:16] if getattr(g, "hoan_thanh_luc", None) else None,
            "danh_gia": _gv_danh_gia(g),
            # người nhận chưa gắn tài khoản đăng nhập → không vào app báo cáo được, không bị tính / nhắc
            "co_tai_khoan": bool(nv.nguoi_dung_id) if nv is not None else None,
            "ho_ten": nv.ho_ten if nv is not None else None, "ma_nv": nv.ma if nv is not None else None}


def _gv_danh_gia(g) -> dict:
    from ..tien_do_service import danh_gia
    from ..nhac_viec_service import ngay_hien_tai
    try:
        return danh_gia(getattr(g, "tien_do", None), g.bat_dau, g.ket_thuc, ngay_hien_tai())
    except Exception:                                                   # noqa: BLE001
        return {}


@router.get("/giao-viec/cham-tien-do")
def ds_giao_viec_cham_tien_do(db: Session = Depends(get_db), _=Depends(chi_vai_tro("CEO", "ADMIN"))):
    """⏳ Việc đang chậm tiến độ so với thời gian (xem trước trước khi nhắc; app cũng tự nhắc mỗi sáng)."""
    from ..tien_do_service import ds_cham_tien_do, nguong_lech, noi_dung_cham_chung
    from ..nhac_viec_service import ngay_hien_tai
    hn = ngay_hien_tai()
    ds = ds_cham_tien_do(db, hn)
    return {"ngay": str(hn), "nguong": nguong_lech(), "danh_sach": ds,
            "se_gui": sum(1 for x in ds if not x["da_nhac_hom_nay"] and x["co_tai_khoan"]),
            "noi_dung": noi_dung_cham_chung(ds) if ds else None}


@router.post("/giao-viec/nhac-cham-tien-do")
def nhac_giao_viec_cham_tien_do(db: Session = Depends(get_db), nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """⏳ Gửi nhắc ngay cho người nhận việc đang chậm tiến độ (mỗi việc mỗi ngày một tin)."""
    from ..tien_do_service import nhac_cham_tien_do
    return nhac_cham_tien_do(db, nguon="TAY")


def _ten_nguoi_giao(db: Session, nd) -> str:
    nv_id = nhan_vien_id_cua(db, nd.id)
    nv = db.get(NhanVien, nv_id) if nv_id else None
    return (nv.ho_ten if nv is not None and nv.ho_ten else None) or nd.email


def _gv_kiem(db: Session, data: GiaoViecVao):
    """Chuẩn hóa + tìm NGƯỜI NHẬN theo email (email tài khoản đăng nhập hoặc email trong hồ sơ, đang làm việc)."""
    email = (data.email or "").strip().lower()
    if not email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập email người nhận việc")
    ten = (data.ten_cong_viec or "").strip()[:250]
    if not ten:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập tên công việc")
    try:
        bd = date.fromisoformat(data.bat_dau) if (data.bat_dau or "").strip() else None
        kt = date.fromisoformat(data.ket_thuc) if (data.ket_thuc or "").strip() else None
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày bắt đầu / kết thúc không hợp lệ (YYYY-MM-DD)")
    if bd and kt and kt < bd:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày kết thúc phải sau hoặc cùng ngày bắt đầu")
    nv = (db.query(NhanVien).join(NguoiDung, NguoiDung.id == NhanVien.nguoi_dung_id)
          .filter(func.lower(NguoiDung.email) == email, NhanVien.trang_thai == "DANG_LAM").first())
    if nv is None:
        nv = (db.query(NhanVien).filter(func.lower(NhanVien.email) == email, NhanVien.trang_thai == "DANG_LAM")
              .order_by(NhanVien.id).first())
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            f"Không tìm thấy nhân viên đang làm có email '{email}' (email tài khoản hoặc email trong Hồ sơ lương)")
    return nv, email, ten, bd, kt


@router.get("/giao-viec")
def ds_giao_viec(ngay: str | None = None, db: Session = Depends(get_db),
                 nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """CEO: mọi việc đã giao. Người khác: chỉ việc giao cho mình. `ngay` = chỉ việc còn hiệu lực ngày đó."""
    from ..models import GiaoViec
    q = db.query(GiaoViec, NhanVien).join(NhanVien, NhanVien.id == GiaoViec.nhan_vien_id)
    if not _la_ceo(nd):
        nv_id = nhan_vien_id_cua(db, nd.id)
        if not nv_id:
            return []
        q = q.filter(GiaoViec.nhan_vien_id == nv_id)
    if ngay:
        try:
            ng = date.fromisoformat(ngay)
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ngày không hợp lệ (YYYY-MM-DD)")
        q = q.filter((GiaoViec.bat_dau.is_(None)) | (GiaoViec.bat_dau <= ng),
                     (GiaoViec.ket_thuc.is_(None)) | (GiaoViec.ket_thuc >= ng))
    return [_gv_ra(g, nv) for g, nv in q.order_by(GiaoViec.id.desc()).all()]


@router.post("/giao-viec", status_code=201)
def tao_giao_viec(data: GiaoViecVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    from ..models import GiaoViec
    from ..nhac_viec_service import gio_hien_tai
    nv, email, ten, bd, kt = _gv_kiem(db, data)
    g = GiaoViec(nhan_vien_id=nv.id, email=email, ten_cong_viec=ten, bat_dau=bd, ket_thuc=kt,
                 ma_du_an=(data.ma_du_an or "").strip().upper()[:40] or None,
                 nguoi_giao=nd.id, tao_luc=gio_hien_tai())
    db.add(g); db.flush()
    ghi_audit(db, nd.id, "TAO", "giao_viec", g.id, moi={"nv": nv.id, "ten": ten, "bat_dau": str(bd), "ket_thuc": str(kt)})
    db.commit()
    from ..bao_cao_ngay_service import thong_bao_giao_viec
    out = _gv_ra(g, nv)
    out["thong_bao"] = thong_bao_giao_viec(db, g, nv, _ten_nguoi_giao(db, nd), la_sua=False)
    return out


@router.put("/giao-viec/{gv_id}")
def sua_giao_viec(gv_id: int, data: GiaoViecVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Sửa việc đã giao; các báo cáo đang gắn việc này cập nhật theo (bản chụp 4 trường)."""
    from ..models import GiaoViec
    from ..nhac_viec_service import gio_hien_tai
    g = db.get(GiaoViec, gv_id)
    if g is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy việc đã giao")
    nv, email, ten, bd, kt = _gv_kiem(db, data)
    cu = {"nv": g.nhan_vien_id, "ten": g.ten_cong_viec, "bat_dau": str(g.bat_dau), "ket_thuc": str(g.ket_thuc)}
    doi_nguoi = nv.id != g.nhan_vien_id
    ma = (data.ma_du_an or "").strip().upper()[:40] or None
    co_doi = doi_nguoi or (g.ten_cong_viec, g.bat_dau, g.ket_thuc, g.ma_du_an) != (ten, bd, kt, ma)
    g.nhan_vien_id, g.email, g.ten_cong_viec, g.bat_dau, g.ket_thuc, g.ma_du_an = nv.id, email, ten, bd, kt, ma
    g.cap_nhat_luc = gio_hien_tai()
    for r in db.query(BaoCaoNgay).filter(BaoCaoNgay.giao_viec_id == g.id).all():
        if doi_nguoi and r.nhan_vien_id != nv.id:           # đổi người nhận → báo cáo của người cũ thôi gắn việc này
            r.giao_viec_id = None
            continue
        r.giao_viec_email, r.ten_cong_viec, r.cv_bat_dau, r.cv_ket_thuc = email, ten, bd, kt
    ghi_audit(db, nd.id, "SUA", "giao_viec", g.id, cu=cu,
              moi={"nv": nv.id, "ten": ten, "bat_dau": str(bd), "ket_thuc": str(kt)})
    db.commit()
    out = _gv_ra(g, nv)
    if co_doi:                                   # chỉ nhắn khi tên việc / ngày / người nhận thật sự đổi
        from ..bao_cao_ngay_service import thong_bao_giao_viec
        out["thong_bao"] = thong_bao_giao_viec(db, g, nv, _ten_nguoi_giao(db, nd), la_sua=not doi_nguoi)
    return out


@router.delete("/giao-viec/{gv_id}")
def xoa_giao_viec(gv_id: int, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Xóa việc đã giao; báo cáo cũ giữ nguyên bản chụp tên việc / ngày, chỉ bỏ liên kết."""
    from ..models import GiaoViec
    g = db.get(GiaoViec, gv_id)
    if g is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy việc đã giao")
    for r in db.query(BaoCaoNgay).filter(BaoCaoNgay.giao_viec_id == g.id).all():
        r.giao_viec_id = None
    ghi_audit(db, nd.id, "XOA", "giao_viec", g.id, cu={"nv": g.nhan_vien_id, "ten": g.ten_cong_viec})
    db.delete(g); db.commit()
    return {"da_xoa": True}


class BcNgaySuaVao(_NVBase):
    da_lam: str | None = None
    ket_qua: str | None = None
    kho_khan: str | None = None
    ke_hoach: str | None = None
    so_gio: Decimal | None = None
    ma_lien_quan: str | None = None
    giao_viec_email: str | None = None
    ten_cong_viec: str | None = None
    cv_bat_dau: str | None = None
    cv_ket_thuc: str | None = None
    tien_do: Decimal | None = None              # mig 159


@router.put("/bao-cao-ngay/{bc_id}")
def sua_bao_cao_ngay(bc_id: int, data: BcNgaySuaVao, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Sửa báo cáo ngày — chủ nhân tự sửa, hoặc CEO/ADMIN sửa bất kỳ."""
    r = db.get(BaoCaoNgay, bc_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy báo cáo")
    nv_id = nhan_vien_id_cua(db, nd.id)
    la_qtv = (nd.vai_tro.ma if nd.vai_tro else "").upper() in ("CEO", "ADMIN")
    if r.nhan_vien_id != nv_id and not la_qtv:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ được sửa báo cáo của chính mình")
    cu = {"ngay": str(r.ngay), "so_gio": _f(r.so_gio), "ma_lien_quan": r.ma_lien_quan}
    gv_cu = r.giao_viec_id
    if data.tien_do is not None:
        r.tien_do = _Dec(str(_bc_tien_do_bat_buoc(data.tien_do)))
    if data.da_lam is not None:
        r.da_lam = data.da_lam.strip()
    if data.ket_qua is not None:
        r.ket_qua = data.ket_qua.strip()
    if data.kho_khan is not None:
        r.kho_khan = data.kho_khan.strip() or None
    if data.ke_hoach is not None:
        r.ke_hoach = data.ke_hoach.strip() or None
    if data.so_gio is not None:
        r.so_gio = data.so_gio
    if data.ma_lien_quan is not None:
        r.ma_lien_quan = data.ma_lien_quan.strip()[:120] or None
    if any(getattr(data, k) is not None for k in _GV_TRUONG):
        if not _la_ceo(nd):
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Chỉ CEO / Admin được nhập / sửa Người nhận việc, Tên công việc, Ngày bắt đầu, Ngày kết thúc")
        for k, v in _bc_giao_viec(data).items():
            setattr(r, k, v)
        r.giao_viec_id = None
    # ⏱ mig 159: tính lại % mới nhất của việc đang gắn (và việc vừa bỏ gắn)
    from ..models import GiaoViec
    from ..tien_do_service import cap_nhat_giao_viec, thong_bao_hoan_thanh
    from ..nhac_viec_service import gio_hien_tai as _gio_td
    kq_td, g_td = {}, None
    for gid in {gv_cu, r.giao_viec_id} - {None}:
        g_ = db.get(GiaoViec, gid)
        if g_ is None:
            continue
        k_ = cap_nhat_giao_viec(db, g_, _gio_td())
        if gid == r.giao_viec_id:
            kq_td, g_td = k_, g_
    ghi_audit(db, nd.id, "SUA", "bao_cao_ngay", bc_id, cu=cu,
              moi=data.model_dump(exclude_none=True, mode="json"))
    db.commit()
    out = _bc_ra(r)
    if kq_td.get("vua_100") and g_td is not None:
        out["hoan_thanh"] = True
        out["thong_bao"] = thong_bao_hoan_thanh(db, g_td, db.get(NhanVien, r.nhan_vien_id), r.ngay)
    return out


@router.delete("/bao-cao-ngay/{bc_id}")
def xoa_bao_cao_ngay(bc_id: int, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Xóa báo cáo — chủ nhân tự xóa được, hoặc CEO/ADMIN xóa bất kỳ."""
    r = db.get(BaoCaoNgay, bc_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy báo cáo")
    nv_id = nhan_vien_id_cua(db, nd.id)
    la_qtv = (nd.vai_tro.ma if nd.vai_tro else "").upper() in ("CEO", "ADMIN")
    if r.nhan_vien_id != nv_id and not la_qtv:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ được xóa báo cáo của chính mình")
    ghi_audit(db, nd.id, "XOA", "bao_cao_ngay", bc_id, cu={"ngay": str(r.ngay)})
    _bc_xoa_tep(db, [bc_id])
    gv_id = r.giao_viec_id
    db.delete(r); db.flush()
    if gv_id:                                                           # ⏱ mig 159: % của việc lùi về báo cáo còn lại
        from ..models import GiaoViec
        from ..tien_do_service import cap_nhat_giao_viec
        from ..nhac_viec_service import gio_hien_tai as _gio_td
        g_ = db.get(GiaoViec, gv_id)
        if g_ is not None:
            cap_nhat_giao_viec(db, g_, _gio_td())
    db.commit()
    return {"da_xoa": True}


# ============ 📎 Tệp đính kèm báo cáo ngày (Attached file) ============
_BC_TEP_DT = "BAO_CAO_NGAY"
_BC_TEP_MAX_MB = 20
_BC_TEP_MAX_SO = 10
_BC_TEP_DUOI = {"pdf", "png", "jpg", "jpeg", "gif", "webp", "heic", "heif", "bmp", "doc", "docx", "xls", "xlsx", "xlsm",
                "csv", "ppt", "pptx", "txt", "zip", "rar", "7z", "dwg", "dxf", "mp4", "mov", "m4a", "mp3"}


def _bc_tep_map(db: Session, ids) -> dict:
    """{bao_cao_ngay.id: [ {id, ten_file, kich_thuoc}, … ]} — một truy vấn cho cả danh sách."""
    from ..models import TepDinhKem
    ids = [i for i in ids if i]
    out = {}
    if not ids:
        return out
    for t in (db.query(TepDinhKem).filter(TepDinhKem.doi_tuong == _BC_TEP_DT, TepDinhKem.doi_tuong_id.in_(ids))
              .order_by(TepDinhKem.id).all()):
        out.setdefault(t.doi_tuong_id, []).append({"id": t.id, "ten_file": t.ten_file, "kich_thuoc": t.kich_thuoc})
    return out


def _bc_xoa_tep(db: Session, ids):
    from ..luu_tru import xoa as _xoa_kho
    from ..models import TepDinhKem
    for t in db.query(TepDinhKem).filter(TepDinhKem.doi_tuong == _BC_TEP_DT, TepDinhKem.doi_tuong_id.in_(list(ids))).all():
        _xoa_kho(t.duong_dan)
        db.delete(t)


def _bc_quyen(db: Session, nd, r, sua: bool) -> None:
    """Chủ báo cáo luôn được; CEO / ADMIN được; xem thì thêm người có quyền XEM Working time."""
    if r.nhan_vien_id == nhan_vien_id_cua(db, nd.id) or _la_ceo(nd):
        return
    if not sua and THU_BAC.get(muc_cua(db, nd.vai_tro_id, MODULE_WT), 0) >= THU_BAC["XEM"]:
        return
    raise HTTPException(status.HTTP_403_FORBIDDEN,
                        "Chỉ người viết báo cáo hoặc CEO / Admin được " + ("đính kèm / xóa tệp" if sua else "xem tệp"))


@router.post("/bao-cao-ngay/{bc_id}/tep", status_code=201)
async def bc_tai_tep(bc_id: int, files: list[UploadFile] = File(...), db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Đính kèm tệp (ảnh hiện trường, biên bản, bản vẽ, số liệu…) vào báo cáo ngày. Tối đa 10 tệp / báo cáo, 20 MB / tệp."""
    from ..luu_tru import luu as _luu_kho
    from ..models import TepDinhKem
    r = db.get(BaoCaoNgay, bc_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy báo cáo")
    _bc_quyen(db, nd, r, sua=True)
    da_co = db.query(TepDinhKem).filter(TepDinhKem.doi_tuong == _BC_TEP_DT, TepDinhKem.doi_tuong_id == bc_id).count()
    if da_co + len(files) > _BC_TEP_MAX_SO:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Mỗi báo cáo tối đa {_BC_TEP_MAX_SO} tệp (đã có {da_co}, đang thêm {len(files)})")
    goi = []
    for f in files:
        ten = (f.filename or "tep").strip()[:200]
        duoi = ten.rsplit(".", 1)[-1].lower() if "." in ten else ""
        if duoi not in _BC_TEP_DUOI:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"Tệp «{ten}» chưa hỗ trợ. Dùng: ảnh, PDF, Word, Excel, PowerPoint, CSV, TXT, ZIP/RAR/7Z, DWG/DXF, video / âm thanh")
        data = await f.read()
        if not data:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Tệp «{ten}» rỗng")
        if len(data) > _BC_TEP_MAX_MB * 1024 * 1024:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"Tệp «{ten}» quá lớn ({len(data) / 1048576:.1f} MB) — tối đa {_BC_TEP_MAX_MB} MB")
        goi.append((ten, data, f.content_type))
    moi = []
    for ten, data, ct in goi:
        ref = _luu_kho(data, "bao_cao_ngay", bc_id, ten, ct)
        t = TepDinhKem(doi_tuong=_BC_TEP_DT, doi_tuong_id=bc_id, loai="KHAC", ten_file=ten, duong_dan=ref,
                       kich_thuoc=len(data), content_type=(ct or "")[:100] or None, nguoi_tai_len=nhan_vien_id_cua(db, nd.id))
        db.add(t); db.flush()
        moi.append({"id": t.id, "ten_file": ten, "kich_thuoc": len(data)})
    ghi_audit(db, nd.id, "TAO", "tep_dinh_kem", None, moi={"bao_cao_ngay": bc_id, "so_tep": len(moi)})
    db.commit()
    return {"ok": True, "tep": moi}


@router.get("/bao-cao-ngay/tep/{tep_id}")
def bc_tai_ve_tep(tep_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    from ..luu_tru import phan_hoi_tai, ton_tai
    from ..models import TepDinhKem
    t = db.get(TepDinhKem, tep_id)
    if t is None or t.doi_tuong != _BC_TEP_DT or not ton_tai(t.duong_dan):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy tệp")
    r = db.get(BaoCaoNgay, t.doi_tuong_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy báo cáo")
    _bc_quyen(db, nd, r, sua=False)
    return phan_hoi_tai(t.duong_dan, t.ten_file, t.content_type)


@router.delete("/bao-cao-ngay/tep/{tep_id}")
def bc_xoa_tep(tep_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    from ..luu_tru import xoa as _xoa_kho
    from ..models import TepDinhKem
    t = db.get(TepDinhKem, tep_id)
    if t is None or t.doi_tuong != _BC_TEP_DT:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy tệp")
    r = db.get(BaoCaoNgay, t.doi_tuong_id)
    if r is not None:
        _bc_quyen(db, nd, r, sua=True)
    elif not _la_ceo(nd):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ CEO / Admin được xóa tệp này")
    ghi_audit(db, nd.id, "XOA", "tep_dinh_kem", t.id, cu={"bao_cao_ngay": t.doi_tuong_id, "ten": t.ten_file})
    _xoa_kho(t.duong_dan)
    db.delete(t); db.commit()
    return {"da_xoa": True}


@router.get("/danh-ba")
def danh_ba_nhan_vien(db: Session = Depends(get_db),
                      nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Danh bạ tối giản (id · mã · họ tên · chức danh) cho MỌI nhân viên đã đăng nhập —
    phục vụ droplist “nhắc ai” / “người hỗ trợ”. KHÔNG chứa lương hay dữ liệu nhạy cảm."""
    rows = (db.query(NhanVien).filter(NhanVien.trang_thai == "DANG_LAM")
            .order_by(NhanVien.ho_ten).all())
    return [{"id": nv.id, "ma": nv.ma, "ho_ten": nv.ho_ten, "chuc_danh": nv.chuc_danh}
            for nv in rows]


# ============ Work Reminder — nhắc việc cho mình / cho người khác ============
_NV_MUC_DO = ("THAP", "BINH_THUONG", "CAO", "KHAN")
_NV_TRANG_THAI = ("CHO_LAM", "DANG_LAM", "XONG", "HUY")


def _gio_vn():
    """Giờ Việt Nam — máy chủ chạy UTC, còn thoi_diem/xong_luc lưu giờ địa phương."""
    from ..nhac_viec_service import gio_hien_tai
    return gio_hien_tai()


class NhacViecVao(_NVBase):
    nhan_vien_id: int | None = None          # nhắc ai (trống = nhắc chính mình)
    nhac_tat_ca: bool = False                # True = nhắc TOÀN BỘ nhân viên đang làm
    tieu_de: str = ""
    thoi_diem: str = ""                      # 'YYYY-MM-DDTHH:MM' giờ địa phương — lúc NHẮC
    han_hoan_thanh: str | None = None        # hạn PHẢI HOÀN THÀNH (tùy chọn)
    ma_lien_quan: str | None = None
    chuan_bi: str | None = None
    nguoi_ho_tro_id: int | None = None
    ho_tro_gi: str | None = None
    muc_do: str = "BINH_THUONG"
    ghi_chu: str | None = None
    trang_thai: str | None = None            # chỉ dùng khi SỬA


def _nv_doc_thoi_diem(s: str) -> datetime:
    s = (s or "").strip().replace(" ", "T")
    if not s:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Vui lòng chọn thời điểm nhắc")
    try:
        return datetime.fromisoformat(s[:16])
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Thời điểm không hợp lệ (định dạng YYYY-MM-DD HH:MM)")


def _nv_khoa_map(db, rows) -> dict:
    """🔒 dòng khóa (mig 168) của các lời nhắc đang hiển thị: id lời nhắc → {khoa_luc, hieu_luc}."""
    ids = [r.id for r in rows]
    if not ids:
        return {}
    try:
        from ..models import NhacViecKhoa
        return {k.nhac_viec_id: {"khoa_id": k.id, "khoa_luc": k.khoa_luc.isoformat(timespec="minutes") if k.khoa_luc else None,
                                 "hieu_luc": bool(k.da_khoa_tai_khoan) and k.mo_khoa_luc is None}
                for k in db.query(NhacViecKhoa).filter(NhacViecKhoa.nhac_viec_id.in_(ids)).all()}
    except Exception:                                                   # noqa: BLE001
        db.rollback()
        return {}


def _nv_mien_khoa(db) -> set:
    """Nhân viên là CEO / ADMIN — luật 🔒 không áp dụng, không hiện giờ khóa dự kiến."""
    try:
        from ..khoa_nhac_viec import nv_mien
        return nv_mien(db)
    except Exception:                                                   # noqa: BLE001
        return set()


def _nv_khoa_du_kien(r, mien: set | None = None) -> str | None:
    """Giờ sẽ 🔒 khóa nếu việc được giao vẫn không phản hồi (app/khoa_nhac_viec.py); None = không áp dụng."""
    if mien and r.nhan_vien_id in mien:
        return None
    try:
        from ..khoa_nhac_viec import han_khoa
        hk = han_khoa(r)
        return hk.isoformat(timespec="minutes") if hk else None
    except Exception:                                                   # noqa: BLE001
        return None


def _nv_ra(r: NhacViec, ten: dict, khoa: dict | None = None, mien: set | None = None) -> dict:
    return {"id": r.id, "nguoi_tao": r.nguoi_tao, "nhan_vien_id": r.nhan_vien_id,
            # 🔒 mig 168: giờ sẽ khóa nếu không phản hồi · dòng khóa đã ghi (nếu có)
            "khoa_du_kien": _nv_khoa_du_kien(r, mien), "da_khoa": (khoa or {}).get(r.id),
            "tieu_de": r.tieu_de, "thoi_diem": r.thoi_diem.isoformat(timespec="minutes"),
            "han_hoan_thanh": (r.han_hoan_thanh.isoformat(timespec="minutes")
                               if r.han_hoan_thanh else None),
            "nhom": r.nhom,
            "ma_lien_quan": r.ma_lien_quan, "chuan_bi": r.chuan_bi,
            "nguoi_ho_tro_id": r.nguoi_ho_tro_id, "ho_tro_gi": r.ho_tro_gi,
            "muc_do": r.muc_do, "trang_thai": r.trang_thai, "ghi_chu": r.ghi_chu,
            "xong_luc": r.xong_luc.isoformat(timespec="minutes") if r.xong_luc else None,
            "nguoi_tao_ten": ten.get(r.nguoi_tao), "nhan_vien_ten": ten.get(r.nhan_vien_id),
            "ho_tro_ten": ten.get(r.nguoi_ho_tro_id),
            # mig 160: ⭐ kết quả đã chấm + KPI (50% thời gian tự chấm + 50% kết quả)
            "ket_qua_diem": getattr(r, "ket_qua_diem", None), "ket_qua_ghi_chu": getattr(r, "ket_qua_ghi_chu", None),
            "danh_gia_boi": getattr(r, "danh_gia_boi", None), "danh_gia_ten": ten.get(getattr(r, "danh_gia_boi", None)),
            "danh_gia_luc": (r.danh_gia_luc.isoformat(timespec="minutes") if getattr(r, "danh_gia_luc", None) else None),
            "kpi": _kpi_nv(r)}


def _kpi_nv(r) -> dict:
    from ..kpi_nhac_viec import tinh_kpi
    try:
        return tinh_kpi(r, _gio_vn())
    except Exception:                                                   # noqa: BLE001
        return {"tinh": False, "nhan": "—", "kpi": None}


def _nv_ten_map(db, rows) -> dict:
    ids = set()
    for r in rows:
        ids.update([r.nguoi_tao, r.nhan_vien_id, r.nguoi_ho_tro_id, getattr(r, "danh_gia_boi", None)])
    ids.discard(None)
    if not ids:
        return {}
    return {nv.id: nv.ho_ten for nv in db.query(NhanVien).filter(NhanVien.id.in_(ids)).all()}


def _nv_sua_duoc(db, r: NhacViec, nd: NguoiDung) -> bool:
    """Người tạo, người được nhắc, hoặc CEO/ADMIN."""
    me = nhan_vien_id_cua(db, nd.id)
    la_qtv = (nd.vai_tro.ma if nd.vai_tro else "").upper() in ("CEO", "ADMIN")
    return la_qtv or (me is not None and me in (r.nguoi_tao, r.nhan_vien_id))


@router.post("/nhac-viec", status_code=201)
def tao_nhac_viec(data: NhacViecVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Mọi nhân viên đặt lời nhắc cho chính mình hoặc cho người khác."""
    me = _wt_nv_cua_toi(db, nd)
    tieu_de = (data.tieu_de or "").strip()
    if not tieu_de:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Vui lòng nhập việc cần làm")
    if data.nguoi_ho_tro_id and db.get(NhanVien, data.nguoi_ho_tro_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không tìm thấy người hỗ trợ")
    thoi_diem = _nv_doc_thoi_diem(data.thoi_diem)
    han = _nv_doc_thoi_diem(data.han_hoan_thanh) if (data.han_hoan_thanh or "").strip() else None
    if han is not None and han < thoi_diem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Hạn hoàn thành phải sau thời điểm nhắc")
    # Nhắc tất cả: mỗi nhân viên MỘT dòng riêng (để từng người tự đánh dấu xong),
    # các dòng cùng lô chia sẻ cùng mã `nhom` để gom nhóm khi hiển thị.
    if data.nhac_tat_ca:
        nguoi_nhan_ids = [nv.id for nv in db.query(NhanVien)
                          .filter(NhanVien.trang_thai == "DANG_LAM").all()]
        if not nguoi_nhan_ids:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không có nhân viên đang làm việc")
        nhom = f"ALL-{me}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    else:
        nguoi_nhan = data.nhan_vien_id or me
        if db.get(NhanVien, nguoi_nhan) is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không tìm thấy người được nhắc")
        nguoi_nhan_ids, nhom = [nguoi_nhan], None
    chung = dict(nguoi_tao=me, tieu_de=tieu_de, thoi_diem=thoi_diem, han_hoan_thanh=han,
                 nhom=nhom,
                 ma_lien_quan=(data.ma_lien_quan or "").strip()[:120] or None,
                 chuan_bi=(data.chuan_bi or "").strip() or None,
                 nguoi_ho_tro_id=data.nguoi_ho_tro_id,
                 ho_tro_gi=(data.ho_tro_gi or "").strip() or None,
                 muc_do=(data.muc_do if data.muc_do in _NV_MUC_DO else "BINH_THUONG"),
                 ghi_chu=(data.ghi_chu or "").strip() or None)
    tao = [NhacViec(nhan_vien_id=i, **chung) for i in nguoi_nhan_ids]
    for r in tao:
        db.add(r)
    db.flush()
    ghi_audit(db, nd.id, "TAO", "nhac_viec", tao[0].id,
              moi={"tieu_de": tieu_de, "so_nguoi": len(tao), "nhom": nhom,
                   "thoi_diem": data.thoi_diem, "han_hoan_thanh": data.han_hoan_thanh})
    db.commit()
    # Gửi Google Chat — best-effort, KHÔNG được làm hỏng việc tạo lời nhắc
    chat = {"da_gui": 0}
    try:
        from ..nhac_viec_service import gui_khi_tao
        chat = gui_khi_tao(db, tao)
        db.commit()
    except Exception as e:
        chat = {"da_gui": 0, "loi": [f"{type(e).__name__}: {e}"]}
    return {"ok": True, "id": tao[0].id, "so_nguoi": len(tao), "nhom": nhom, "chat": chat}


@router.get("/nhac-viec/cua-toi")
def nhac_viec_cua_toi(db: Session = Depends(get_db),
                      nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Việc người khác nhắc tôi + việc tôi nhắc người khác."""
    me = _wt_nv_cua_toi(db, nd)
    rows = db.query(NhacViec).filter(
        (NhacViec.nhan_vien_id == me) | (NhacViec.nguoi_tao == me)
    ).order_by(NhacViec.thoi_diem).all()
    ten = _nv_ten_map(db, rows)
    khoa, mien = _nv_khoa_map(db, rows), _nv_mien_khoa(db)
    ra = [_nv_ra(r, ten, khoa, mien) for r in rows]
    return {"nhan_vien_id": me,
            "nhac_toi": [x for x in ra if x["nhan_vien_id"] == me],
            "toi_nhac": [x for x in ra if x["nguoi_tao"] == me and x["nhan_vien_id"] != me]}


@router.get("/nhac-viec")
def ds_nhac_viec(trang_thai: str | None = None, nhan_vien_id: int | None = None,
                 db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE_WT, "XEM"))):
    """Quản lý xem toàn bộ lời nhắc của công ty."""
    q = db.query(NhacViec)
    if trang_thai:
        q = q.filter(NhacViec.trang_thai == trang_thai)
    if nhan_vien_id:
        q = q.filter(NhacViec.nhan_vien_id == nhan_vien_id)
    rows = q.order_by(NhacViec.thoi_diem).limit(400).all()
    ten = _nv_ten_map(db, rows)
    khoa, mien = _nv_khoa_map(db, rows), _nv_mien_khoa(db)
    return {"danh_sach": [_nv_ra(r, ten, khoa, mien) for r in rows]}


@router.put("/nhac-viec/{nv_id}")
def sua_nhac_viec(nv_id: int, data: NhacViecVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    r = db.get(NhacViec, nv_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy lời nhắc")
    if not _nv_sua_duoc(db, r, nd):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Chỉ người tạo, người được nhắc hoặc CEO/Admin mới sửa được lời nhắc này")
    if (data.tieu_de or "").strip():
        r.tieu_de = data.tieu_de.strip()
    if (data.thoi_diem or "").strip():
        r.thoi_diem = _nv_doc_thoi_diem(data.thoi_diem)
    r.han_hoan_thanh = (_nv_doc_thoi_diem(data.han_hoan_thanh)
                        if (data.han_hoan_thanh or "").strip() else None)
    if r.han_hoan_thanh is not None and r.han_hoan_thanh < r.thoi_diem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Hạn hoàn thành phải sau thời điểm nhắc")
    if data.nhan_vien_id and db.get(NhanVien, data.nhan_vien_id) is not None:
        r.nhan_vien_id = data.nhan_vien_id
    r.ma_lien_quan = (data.ma_lien_quan or "").strip()[:120] or None
    r.chuan_bi = (data.chuan_bi or "").strip() or None
    r.nguoi_ho_tro_id = data.nguoi_ho_tro_id
    r.ho_tro_gi = (data.ho_tro_gi or "").strip() or None
    r.ghi_chu = (data.ghi_chu or "").strip() or None
    if data.muc_do in _NV_MUC_DO:
        r.muc_do = data.muc_do
    if data.trang_thai in _NV_TRANG_THAI:
        if data.trang_thai != r.trang_thai:                 # giữ giờ xong cũ nếu trạng thái không đổi
            r.trang_thai = data.trang_thai
            r.xong_luc = _gio_vn() if data.trang_thai == "XONG" else None
        if data.trang_thai != "XONG":
            _nv_bo_cham(r)
    ghi_audit(db, nd.id, "SUA", "nhac_viec", nv_id, moi={"tieu_de": r.tieu_de})
    db.commit()
    return {"ok": True}


@router.post("/nhac-viec/{nv_id}/trang-thai")
def doi_trang_thai_nhac_viec(nv_id: int, trang_thai: str, db: Session = Depends(get_db),
                             nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Đánh dấu nhanh: đang làm / xong / hủy."""
    if trang_thai not in _NV_TRANG_THAI:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Trạng thái không hợp lệ")
    r = db.get(NhacViec, nv_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy lời nhắc")
    if not _nv_sua_duoc(db, r, nd):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Chỉ người tạo, người được nhắc hoặc CEO/Admin mới đổi được trạng thái")
    r.trang_thai = trang_thai
    r.xong_luc = _gio_vn() if trang_thai == "XONG" else None
    if trang_thai != "XONG":
        _nv_bo_cham(r)                                       # mở lại / hủy → điểm kết quả cũ không còn ý nghĩa
    ghi_audit(db, nd.id, "SUA", "nhac_viec", nv_id, moi={"trang_thai": trang_thai})
    db.commit()
    return {"ok": True, "trang_thai": trang_thai, "kpi": _kpi_nv(r)}


def _nv_bo_cham(r: NhacViec) -> None:
    r.ket_qua_diem = None
    r.ket_qua_ghi_chu = None
    r.danh_gia_boi = None
    r.danh_gia_luc = None


class NhacViecDanhGiaVao(_NVBase):
    diem: int
    ghi_chu: str | None = None


@router.post("/nhac-viec/{nv_id}/danh-gia")
def danh_gia_nhac_viec(nv_id: int, data: NhacViecDanhGiaVao, db: Session = Depends(get_db),
                       nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """⭐ Chấm KẾT QUẢ việc đã XONG (1–5 sao) — người đặt lời nhắc (khi nhắc người khác) hoặc CEO/Admin;
    tự nhắc mình thì chỉ CEO/Admin chấm. KPI = 50% thời gian (tự chấm) + 50% kết quả (mig 160, anh Hiếu 29/10/2026)."""
    from ..kpi_nhac_viec import duoc_cham
    r = db.get(NhacViec, nv_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy lời nhắc")
    if r.trang_thai != "XONG":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ chấm kết quả khi việc đã đánh dấu ✓ xong")
    me = nhan_vien_id_cua(db, nd.id)
    la_qtv = (nd.vai_tro.ma if nd.vai_tro else "").upper() in ("CEO", "ADMIN")
    if not duoc_cham(r, me, la_qtv):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Chỉ người đặt lời nhắc (nhắc người khác) hoặc CEO/Admin mới chấm kết quả; tự nhắc mình thì CEO/Admin chấm")
    try:
        diem = int(data.diem)
    except (TypeError, ValueError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Điểm kết quả phải là số 1–5")
    if not 1 <= diem <= 5:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Điểm kết quả phải từ 1 đến 5 sao")
    cu = {"ket_qua_diem": r.ket_qua_diem}
    r.ket_qua_diem = diem
    r.ket_qua_ghi_chu = (data.ghi_chu or "").strip()[:500] or None
    r.danh_gia_boi = me
    r.danh_gia_luc = _gio_vn()
    ghi_audit(db, nd.id, "DANH_GIA", "nhac_viec", nv_id, cu=cu, moi={"ket_qua_diem": diem, "ghi_chu": r.ket_qua_ghi_chu})
    db.commit()
    return {"ok": True, "kpi": _kpi_nv(r)}


# ---- 🔒 KHÓA TÀI KHOẢN khi không phản hồi việc được giao (mig 168, app/khoa_nhac_viec.py — anh Hiếu 05/11/2026) ----
def _wt_xem_het(db, nd) -> bool:
    """CEO / ADMIN hoặc có quyền XEM Working time → xem mọi người; còn lại chỉ thấy phần của mình."""
    la_qtv = (nd.vai_tro.ma if nd.vai_tro else "").upper() in ("CEO", "ADMIN")
    return la_qtv or THU_BAC.get(muc_cua(db, nd.vai_tro_id, MODULE_WT), 0) >= THU_BAC["XEM"]


@router.get("/nhac-viec/khoa")
def ds_khoa_nhac_viec(thang: str | None = None, db: Session = Depends(get_db),
                      nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Danh sách lần khóa (+ quy tắc). Quản lý xem cả công ty; nhân viên chỉ thấy của mình."""
    from ..khoa_nhac_viec import danh_sach_khoa, quy_tac
    xem_het = _wt_xem_het(db, nd)
    me = nhan_vien_id_cua(db, nd.id)
    return {"quy_tac": quy_tac(), "xem_het": xem_het, "nhan_vien_id": me,
            "danh_sach": danh_sach_khoa(db, None if xem_het else (me or -1), (thang or "").strip()[:7] or None)}


@router.post("/nhac-viec/khoa/quet")
def quet_khoa_nhac_viec(db: Session = Depends(get_db), nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """▶ Quét ngay (CEO / ADMIN): khóa thật những việc đã đủ điều kiện, không chờ tới giờ quét sáng."""
    from ..khoa_nhac_viec import khoa_khong_phan_hoi
    kq = khoa_khong_phan_hoi(db, ep=True)
    ghi_audit(db, nd.id, "QUET_KHOA", "nhac_viec_khoa", None, moi={k: v for k, v in kq.items() if k != "chi_tiet"})
    db.commit()
    return kq


@router.post("/nhac-viec/khoa/{khoa_id}/mo-khoa")
def mo_khoa_nhac_viec(khoa_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """🔓 Mở khóa tài khoản (CEO / ADMIN). KPI tháng vẫn = 0."""
    from ..khoa_nhac_viec import mo_khoa
    k = mo_khoa(db, khoa_id, nd)
    if k is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy dòng khóa")
    return {"ok": True, "mo_khoa_luc": k.mo_khoa_luc.isoformat(timespec="minutes") if k.mo_khoa_luc else None}


@router.get("/nhac-viec/kpi-thang")
def kpi_thang_nhac_viec(thang: str | None = None, db: Session = Depends(get_db),
                        nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """⭐ KPI tháng theo nhân viên (trung bình KPI lời nhắc có hạn trong tháng; bị 🔒 khóa → 0)."""
    import re as _re
    from ..khoa_nhac_viec import kpi_thang
    now = _gio_vn()
    thang = (thang or "").strip()[:7] or now.strftime("%Y-%m")
    if not _re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", thang):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tháng không hợp lệ (YYYY-MM)")
    xem_het = _wt_xem_het(db, nd)
    me = nhan_vien_id_cua(db, nd.id)
    return {**kpi_thang(db, thang, now, None if xem_het else (me or -1)), "xem_het": xem_het, "nhan_vien_id": me}


@router.delete("/nhac-viec/{nv_id}")
def xoa_nhac_viec(nv_id: int, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Xóa lời nhắc — người TẠO hoặc CEO/ADMIN."""
    r = db.get(NhacViec, nv_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy lời nhắc")
    me = nhan_vien_id_cua(db, nd.id)
    la_qtv = (nd.vai_tro.ma if nd.vai_tro else "").upper() in ("CEO", "ADMIN")
    if r.nguoi_tao != me and not la_qtv:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Chỉ người đặt lời nhắc hoặc CEO/Admin mới xóa được")
    ghi_audit(db, nd.id, "XOA", "nhac_viec", nv_id, cu={"tieu_de": r.tieu_de})
    db.delete(r); db.commit()
    return {"da_xoa": True}


@router.get("/chat-trang-thai")
def chat_trang_thai(nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Cấu hình Google Chat đang ở chế độ nào (không lộ khóa bí mật)."""
    from ..config import settings as _st
    sa = (_st.gchat_service_account or "").strip()
    email_sa = ""
    if sa:
        try:
            email_sa = _json.loads(sa).get("client_email", "")
        except Exception:
            email_sa = "(JSON không hợp lệ)"
    import os as _os
    raw = _st.chat_provider or ""
    # Chẩn đoán: máy chủ thực sự đọc được gì (không lộ khóa) — giúp tìm lỗi cấu hình
    chan_doan = {
        "chat_provider_raw": repr(raw),                      # thấy dấu cách/hoa-thường thừa
        "env_CHAT_PROVIDER": repr(_os.environ.get("CHAT_PROVIDER")),
        "co_GCHAT_SERVICE_ACCOUNT": bool(sa),
        "do_dai_service_account": len(sa),
        "env_co_GCHAT_SERVICE_ACCOUNT": bool(_os.environ.get("GCHAT_SERVICE_ACCOUNT")),
    }
    return {"che_do": (_st.chat_provider or "DEMO").strip().upper(),
            "co_webhook": bool((_st.gchat_webhook_url or "").strip()),
            "service_account": email_sa,
            "gui_khi_tao": _st.nhac_viec_gui_khi_tao,
            "ban_tin": _st.nhac_viec_ban_tin,
            "gio_ban_tin": _st.nhac_viec_gio_ban_tin,
            "chan_doan": chan_doan}


@router.post("/chat-thu")
def chat_gui_thu(email: str | None = None, db: Session = Depends(get_db),
                 nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Gửi một tin THỬ để kiểm tra kết nối Google Chat.
    Không truyền email thì gửi cho chính người đang đăng nhập."""
    from ..chat_gateway import lay_chat_provider
    from ..nhac_viec_service import gui_toi_nguoi
    prov = lay_chat_provider()
    che_do = getattr(prov, "che_do", "DEMO")
    noi_dung = "✅ *SVWS thử kết nối Google Chat*\nNếu bạn đọc được tin này thì cấu hình đã đúng."
    if not email:
        me = nhan_vien_id_cua(db, nd.id)
        nv = db.get(NhanVien, me) if me else None
        email = (nv.email if nv else "") or ""
    # Webhook đăng vào Phòng chung -> KHÔNG cần email
    if che_do == "WEBHOOK":
        kq = prov.gui_phong(noi_dung)
        return {"toi": "Phòng chung", **kq}
    if not email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Tài khoản của bạn chưa có email — nhập email vào ô để thử.")
    kq = gui_toi_nguoi(db, prov, email, noi_dung)
    return {"toi": email, **kq}


@router.get("/chat-dm")
def chat_dm_ds(db: Session = Depends(get_db),
               nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Danh sách người đã nhắn bot (đã ghi nhớ phòng nhắn riêng) — để kiểm tra."""
    from ..models import ChatDM
    rows = db.query(ChatDM).order_by(ChatDM.cap_nhat.desc()).limit(200).all()
    return {"danh_sach": [{"email": r.google_email, "ten": r.ten_hthi,
                           "co_space": bool(r.space_name), "user_id": r.user_id}
                          for r in rows]}


@router.post("/nhac-viec/ban-tin-thu")
def ban_tin_thu(db: Session = Depends(get_db),
                nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Gửi NGAY bản tin tổng hợp (bỏ qua chốt ngày) để xem thử nội dung."""
    from ..nhac_viec_service import gui_ban_tin_ngay
    return gui_ban_tin_ngay(db, ep=True)


@router.put("/nhac-viec/nhom/{nhom}")
def sua_nhom_nhac_viec(nhom: str, data: NhacViecVao, db: Session = Depends(get_db),
                       nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Sửa CẢ LÔ nhắc (nhắc tất cả): tiêu đề, thời điểm, hạn, mã liên quan,
    chuẩn bị, người hỗ trợ, mức độ, ghi chú — áp cho mọi dòng trong lô."""
    rows = db.query(NhacViec).filter(NhacViec.nhom == nhom).all()
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy lô nhắc")
    if not _nv_sua_duoc(db, rows[0], nd):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Chỉ người tạo hoặc CEO/Admin mới sửa được lô nhắc này")
    td = _nv_doc_thoi_diem(data.thoi_diem) if (data.thoi_diem or "").strip() else None
    han = _nv_doc_thoi_diem(data.han_hoan_thanh) if (data.han_hoan_thanh or "").strip() else None
    for r in rows:
        if (data.tieu_de or "").strip():
            r.tieu_de = data.tieu_de.strip()
        if td is not None:
            r.thoi_diem = td
        r.han_hoan_thanh = han
        if r.han_hoan_thanh is not None and r.han_hoan_thanh < r.thoi_diem:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Hạn hoàn thành phải sau thời điểm nhắc")
        r.ma_lien_quan = (data.ma_lien_quan or "").strip()[:120] or None
        r.chuan_bi = (data.chuan_bi or "").strip() or None
        r.nguoi_ho_tro_id = data.nguoi_ho_tro_id
        r.ho_tro_gi = (data.ho_tro_gi or "").strip() or None
        r.ghi_chu = (data.ghi_chu or "").strip() or None
        if data.muc_do in _NV_MUC_DO:
            r.muc_do = data.muc_do
    ghi_audit(db, nd.id, "SUA", "nhac_viec", rows[0].id,
              moi={"nhom": nhom, "so_dong": len(rows), "tieu_de": rows[0].tieu_de})
    db.commit()
    return {"ok": True, "so_dong": len(rows)}


@router.delete("/nhac-viec/nhom/{nhom}")
def xoa_nhom_nhac_viec(nhom: str, db: Session = Depends(get_db),
                       nd: NguoiDung = Depends(lay_nguoi_dung_hien_tai)):
    """Xóa CẢ LÔ lời nhắc “Nhắc tất cả” — người TẠO hoặc CEO/ADMIN."""
    rows = db.query(NhacViec).filter(NhacViec.nhom == nhom).all()
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy lô lời nhắc")
    me = nhan_vien_id_cua(db, nd.id)
    la_qtv = (nd.vai_tro.ma if nd.vai_tro else "").upper() in ("CEO", "ADMIN")
    if rows[0].nguoi_tao != me and not la_qtv:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Chỉ người đặt lời nhắc hoặc CEO/Admin mới xóa được")
    ghi_audit(db, nd.id, "XOA", "nhac_viec", rows[0].id,
              cu={"nhom": nhom, "tieu_de": rows[0].tieu_de, "so_dong": len(rows)})
    for r in rows:
        db.delete(r)
    db.commit()
    return {"da_xoa": True, "so_dong": len(rows)}


# ----- Hồ sơ lương -----
@router.get("/ho-so")
def ds_ho_so(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    out = []
    tk_email = {u.id: u.email for u in db.query(NguoiDung.id, NguoiDung.email).all()}   # tài khoản đã gắn hồ sơ
    for nv in db.query(NhanVien).order_by(NhanVien.id).all():
        out.append({"id": nv.id, "tai_khoan": tk_email.get(nv.nguoi_dung_id) if nv.nguoi_dung_id else None, "ma": nv.ma, "ho_ten": nv.ho_ten, "chuc_danh": nv.chuc_danh,
                    "trang_thai": nv.trang_thai, "luong_co_ban": _f(nv.luong_co_ban),
                    "ngay_vao_lam": str(nv.ngay_vao_lam) if nv.ngay_vao_lam else None,
                    "ngay_nghi_viec": str(nv.ngay_nghi_viec) if nv.ngay_nghi_viec else None,
                    "luong_dong_bh": _f(nv.luong_dong_bh), "so_phu_thuoc": nv.so_phu_thuoc,
                    "phu_cap_an": _f(nv.phu_cap_an), "phu_cap_di_lai": _f(nv.phu_cap_di_lai),
                    "phu_cap_dien_thoai": _f(nv.phu_cap_dien_thoai),
                    "phu_cap_trach_nhiem": _f(nv.phu_cap_trach_nhiem),
                    "ma_so_thue": nv.ma_so_thue, "so_tai_khoan": nv.so_tai_khoan,
                    "loai_hop_dong": nv.loai_hop_dong or "CHINH_THUC",
                    "cam_ket_08": bool(nv.cam_ket_08), "phu_thuoc_chi_tiet": nv.phu_thuoc_chi_tiet,
                    "ngay_bat_dau_thu_viec": str(nv.ngay_bat_dau_thu_viec) if nv.ngay_bat_dau_thu_viec else None,
                    "ngan_hang": nv.ngan_hang, "email": nv.email, "tk_chi_phi": nv.tk_chi_phi})
    return out


@router.get("/ho-so-xuat-excel")
def xuat_excel_ho_so(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Xuất bảng hồ sơ lương nhân viên ra Excel."""
    import io
    from datetime import date as _date
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook(); ws = wb.active; ws.title = "Hồ sơ lương"
    hdr_fill = PatternFill("solid", fgColor="0E7490")
    hdr_font = Font(bold=True, color="FFFFFF")
    bold = Font(bold=True)
    center = Alignment(horizontal="center", vertical="center")
    thin = Border(*[Side(style="thin", color="D7DEE3")] * 4)
    money = "#,##0"

    ws.merge_cells("A1:Q1")
    ws["A1"] = "HỒ SƠ LƯƠNG NHÂN VIÊN"
    ws["A1"].font = Font(bold=True, size=15, color="0E7490"); ws["A1"].alignment = center
    ws.append(["Ngày lập:", _date.today().strftime("%d/%m/%Y")])
    ws.cell(row=2, column=1).font = bold
    ws.append([])

    head = ["STT", "Mã NV", "Họ tên", "Chức danh", "Trạng thái", "Lương cơ bản",
            "Lương đóng BH", "PC ăn", "PC đi lại", "PC điện thoại", "PC trách nhiệm",
            "Tổng phụ cấp", "Phụ thuộc", "Email", "Số tài khoản", "Ngân hàng", "Bắt đầu thử việc"]
    ws.append(head)
    hr = ws.max_row
    for c in ws[hr]:
        c.fill = hdr_fill; c.font = hdr_font; c.alignment = center; c.border = thin

    for i, nv in enumerate(db.query(NhanVien).order_by(NhanVien.id).all(), start=1):
        pc = [_f(nv.phu_cap_an) or 0, _f(nv.phu_cap_di_lai) or 0,
              _f(nv.phu_cap_dien_thoai) or 0, _f(nv.phu_cap_trach_nhiem) or 0]
        ws.append([i, nv.ma or nv.id, nv.ho_ten, nv.chuc_danh or "", nv.trang_thai or "",
                   _f(nv.luong_co_ban) or 0, _f(nv.luong_dong_bh) or _f(nv.luong_co_ban) or 0,
                   pc[0], pc[1], pc[2], pc[3], sum(pc), nv.so_phu_thuoc or 0,
                   nv.email or "", nv.so_tai_khoan or "", nv.ngan_hang or "",
                   nv.ngay_bat_dau_thu_viec.strftime("%d/%m/%Y") if nv.ngay_bat_dau_thu_viec else ""])
        rr = ws.max_row
        for c in ws[rr]:
            c.border = thin
        for col in range(6, 13):
            ws.cell(row=rr, column=col).number_format = money

    for w, i in zip([6, 10, 26, 22, 12, 14, 14, 11, 11, 12, 13, 13, 10, 26, 16, 14, 16], range(1, 18)):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = f"A{hr + 1}"

    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    fn = f"ho-so-luong_{_date.today():%Y%m%d}.xlsx"
    return StreamingResponse(
        buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fn}"'})


def _hs_chuan(s) -> str:
    """Chuẩn hóa tiêu đề cột Excel: bỏ dấu, thường, chỉ giữ chữ + số."""
    import re as _re
    import unicodedata
    s = str(s or "").replace("Đ", "D").replace("đ", "d")
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return _re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


_HS_COT = {   # tên cột chuẩn hóa -> trường hồ sơ lương
    "ma nv": "ma", "manv": "ma", "ma nhan vien": "ma",
    "ho ten": "ho_ten", "ho va ten": "ho_ten", "ten nhan vien": "ho_ten",
    "chuc danh": "chuc_danh", "vi tri": "chuc_danh",
    "luong co ban": "luong_co_ban", "luong cb": "luong_co_ban",
    "luong dong bh": "luong_dong_bh", "luong bh": "luong_dong_bh",
    "luong dong bao hiem": "luong_dong_bh",
    "pc an": "phu_cap_an", "phu cap an": "phu_cap_an",
    "pc di lai": "phu_cap_di_lai", "phu cap di lai": "phu_cap_di_lai",
    "pc dien thoai": "phu_cap_dien_thoai", "phu cap dien thoai": "phu_cap_dien_thoai",
    "pc trach nhiem": "phu_cap_trach_nhiem", "phu cap trach nhiem": "phu_cap_trach_nhiem",
    "phu thuoc": "so_phu_thuoc", "so phu thuoc": "so_phu_thuoc",
    "so nguoi phu thuoc": "so_phu_thuoc",
    "email": "email", "mst": "ma_so_thue", "ma so thue": "ma_so_thue",
    "so tai khoan": "so_tai_khoan", "stk": "so_tai_khoan",
    "ngan hang": "ngan_hang",
    "thuong chuyen can": "thuong_chuyen_can", "chuyen can": "thuong_chuyen_can",
    "pc doc hai": "pc_doc_hai", "phu cap doc hai": "pc_doc_hai", "doc hai": "pc_doc_hai",
    "loai luong": "loai_luong", "loai hop dong": "loai_hop_dong", "loai hd": "loai_hop_dong",
}
_HS_SO = ("luong_co_ban", "luong_dong_bh", "phu_cap_an", "phu_cap_di_lai",
          "phu_cap_dien_thoai", "phu_cap_trach_nhiem", "so_phu_thuoc",
          "thuong_chuyen_can", "pc_doc_hai")


@router.post("/ho-so-nhap-excel")
async def nhap_excel_ho_so(file: UploadFile = File(...), db: Session = Depends(get_db),
                           nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """Cập nhật hồ sơ lương từ file Excel (.xlsx): khớp theo Mã NV rồi đến Họ tên —
    có rồi thì cập nhật các cột có trong file; chưa có thì tạo nhân viên mới.
    Dùng đúng bố cục file '⬇ Xuất Excel' hoặc file tự tạo có dòng tiêu đề cột."""
    import io
    import re as _re
    from openpyxl import load_workbook
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File quá lớn (tối đa 10MB)")
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Không mở được file — cần file Excel .xlsx (file .xls đời cũ hãy lưu lại thành .xlsx)")
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    # tìm dòng tiêu đề: có >= 2 cột khớp và phải có Họ tên hoặc Mã NV
    cot, dong_bd = None, None
    for i, r in enumerate(rows[:15]):
        m = {}
        for j, v in enumerate(r or ()):
            f = _HS_COT.get(_hs_chuan(v))
            if f and f not in m.values():
                m[j] = f
        if len(m) >= 2 and ("ho_ten" in m.values() or "ma" in m.values()):
            cot, dong_bd = m, i + 1
            break
    if not cot:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Không tìm thấy dòng tiêu đề cột (cần các cột như Mã NV, Họ tên, Lương cơ bản...). "
                            "Dễ nhất: bấm ⬇ Xuất Excel, sửa số liệu trong file đó rồi nhập lại.")

    def so(v):
        if v is None or v == "":
            return None
        if isinstance(v, (int, float)):
            return round(float(v))
        d = _re.sub(r"[^\d]", "", str(v))
        return int(d) if d else None

    cap_nhat, tao_moi, bo_qua, chi_tiet = 0, 0, 0, []
    for r in rows[dong_bd:]:
        if not r or all(v is None or str(v).strip() == "" for v in r):
            continue
        it = {}
        for j, f in cot.items():
            v = r[j] if j < len(r) else None
            if v is None or str(v).strip() == "":
                continue
            it[f] = so(v) if f in _HS_SO else str(v).strip()
        if "loai_luong" in it:
            it["loai_luong"] = ("NGAY" if any(k in _hs_chuan(it["loai_luong"])
                                              for k in ("ngay", "cong nhat")) else "THANG")
        if "loai_hop_dong" in it:
            it["loai_hop_dong"] = ("THU_VIEC" if any(k in _hs_chuan(it["loai_hop_dong"])
                                                     for k in ("thu viec", "thoi vu", "duoi 3")) else "CHINH_THUC")
        ten = (it.get("ho_ten") or "").strip()
        ma = (it.get("ma") or "").strip()
        if not ten and not ma:
            continue
        nv = None
        if ma:
            nv = db.query(NhanVien).filter(NhanVien.ma == ma).first()
        if nv is None and ten:
            nv = db.query(NhanVien).filter(NhanVien.ho_ten.ilike(ten)).first()
        if nv is not None:
            doi = []
            for f, v in it.items():
                if f in ("ma", "ho_ten"):
                    continue
                if v is not None and str(getattr(nv, f) or "") != str(v):
                    setattr(nv, f, v)
                    doi.append(f)
            if doi:
                cap_nhat += 1
                chi_tiet.append({"ten": nv.ho_ten, "kq": "Cập nhật (" + str(len(doi)) + " cột)"})
            else:
                bo_qua += 1
                chi_tiet.append({"ten": nv.ho_ten, "kq": "Không đổi"})
        elif ten:
            nv = NhanVien(ma=ma or None, ho_ten=ten, chuc_danh=it.get("chuc_danh"),
                          luong_co_ban=it.get("luong_co_ban") or 0,
                          luong_dong_bh=it.get("luong_dong_bh") or 0,
                          so_phu_thuoc=it.get("so_phu_thuoc") or 0,
                          phu_cap_an=it.get("phu_cap_an") or 0,
                          phu_cap_di_lai=it.get("phu_cap_di_lai") or 0,
                          phu_cap_dien_thoai=it.get("phu_cap_dien_thoai") or 0,
                          phu_cap_trach_nhiem=it.get("phu_cap_trach_nhiem") or 0,
                          ma_so_thue=it.get("ma_so_thue"), email=it.get("email"),
                          so_tai_khoan=it.get("so_tai_khoan"), ngan_hang=it.get("ngan_hang"),
                          thuong_chuyen_can=it.get("thuong_chuyen_can") or 0,
                          pc_doc_hai=it.get("pc_doc_hai") or 0,
                          loai_luong=it.get("loai_luong") or "THANG",
                          loai_hop_dong=it.get("loai_hop_dong") or "CHINH_THUC",
                          tk_chi_phi="642", trang_thai="DANG_LAM")
            db.add(nv); db.flush()
            tao_moi += 1
            chi_tiet.append({"ten": ten, "kq": "Tạo mới"})
        else:
            bo_qua += 1
            chi_tiet.append({"ten": ma, "kq": "Bỏ qua — không có họ tên"})
        if cap_nhat + tao_moi + bo_qua >= 300:
            break
    ghi_audit(db, nd.id, "NHAP_EXCEL", "nhan_vien", None,
              moi={"file": file.filename, "cap_nhat": cap_nhat, "tao_moi": tao_moi})
    db.commit()
    return {"cap_nhat": cap_nhat, "tao_moi": tao_moi, "bo_qua": bo_qua,
            "chi_tiet": chi_tiet[:60]}


class GanTaiKhoanVao(_NVBase):
    email: str


@router.put("/nhan-vien/{nv_id}/gan-tai-khoan")
def gan_tai_khoan(nv_id: int, data: GanTaiKhoanVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Gắn tài khoản đăng nhập ĐÃ CÓ vào hồ sơ nhân viên (khi liên kết bị mất
    hoặc tài khoản tạo trước hồ sơ). Mỗi tài khoản chỉ gắn 1 hồ sơ."""
    nv = db.get(NhanVien, nv_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    email = (data.email or "").strip().lower()
    u = db.query(NguoiDung).filter(NguoiDung.email.ilike(email)).first()
    if u is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Không tìm thấy tài khoản '{email}'")
    # gỡ liên kết cũ của tài khoản này (nếu đang gắn hồ sơ khác)
    for cu in db.query(NhanVien).filter(NhanVien.nguoi_dung_id == u.id,
                                        NhanVien.id != nv.id).all():
        cu.nguoi_dung_id = None
    nv.nguoi_dung_id = u.id
    ghi_audit(db, nd.id, "SUA", "nhan_vien", nv.id,
              moi={"gan_tai_khoan": email, "nguoi_dung_id": u.id})
    db.commit()
    return {"ok": True, "nhan_vien": nv.ho_ten, "email": email}


@router.get("/nhan-vien/{nv_id}/phep-ton")
def phep_ton(nv_id: int, nam: int | None = None, db: Session = Depends(get_db),
             _=Depends(yeu_cau(MODULE, "XEM"))):
    """Phép năm chưa nghỉ (Đ113 BLLĐ: 12 ngày/năm) + tạm tính tiền phép chưa nghỉ
    (đơn giá = lương CB / 26) — dùng khi cho nghỉ việc: thanh toán vào kỳ lương cuối."""
    nv = db.get(NhanVien, nv_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    from datetime import date as _d
    nam = nam or _d.today().year
    rows = db.query(NgayNghiOt).filter(NgayNghiOt.nhan_vien_id == nv_id,
                                       NgayNghiOt.loai == "NGHI_PHEP",
                                       NgayNghiOt.trang_thai == "DA_DUYET",
                                       NgayNghiOt.ngay >= _d(nam, 1, 1),
                                       NgayNghiOt.ngay <= _d(nam, 12, 31)).all()
    da_nghi = float(sum(float(r.so_ngay or 0) for r in rows))
    con_lai = max(0.0, _WT_PHEP_NAM - da_nghi)
    don_gia = float(nv.luong_co_ban or 0) / 26
    return {"nam": nam, "phep_nam": _WT_PHEP_NAM, "da_nghi": da_nghi, "con_lai": con_lai,
            "don_gia_ngay": round(don_gia), "thanh_tien": round(con_lai * don_gia)}


class NghiViecVao(_NVBase):
    ngay_nghi_viec: date | None = None
    ngay_vao_lam: date | None = None
    luong_co_ban: Decimal | None = None
    trang_thai: str | None = None   # NGHI_VIEC | DANG_LAM (khôi phục)


@router.post("/nhan-vien/{nv_id}/nghi-viec")
def cho_nghi_viec(nv_id: int, data: NghiViecVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """Resign: chuyển nhân viên sang NGHỈ VIỆC (giữ nguyên hồ sơ & lịch sử lương)."""
    nv = db.get(NhanVien, nv_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    if nv.trang_thai == "NGHI_VIEC":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhân viên này đã ở trạng thái nghỉ việc")
    nv.trang_thai = "NGHI_VIEC"
    nv.ngay_nghi_viec = data.ngay_nghi_viec or date.today()
    ghi_audit(db, nd.id, "NGHI_VIEC", "nhan_vien", nv.id,
              moi={"ho_ten": nv.ho_ten, "ngay_nghi_viec": str(nv.ngay_nghi_viec)})
    db.commit()
    return {"ok": True, "id": nv.id, "ngay_nghi_viec": str(nv.ngay_nghi_viec)}


@router.put("/nhan-vien/{nv_id}/nghi-viec")
def sua_nghi_viec(nv_id: int, data: NghiViecVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """Sửa thông tin trong Resign list: ngày vào làm, ngày nghỉ việc, mức lương;
    trạng thái DANG_LAM = khôi phục nhân viên quay lại làm việc."""
    nv = db.get(NhanVien, nv_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    cu = {"ngay_vao_lam": str(nv.ngay_vao_lam) if nv.ngay_vao_lam else None,
          "ngay_nghi_viec": str(nv.ngay_nghi_viec) if nv.ngay_nghi_viec else None,
          "luong_co_ban": _f(nv.luong_co_ban), "trang_thai": nv.trang_thai}
    if data.ngay_vao_lam is not None:
        nv.ngay_vao_lam = data.ngay_vao_lam
    if data.ngay_nghi_viec is not None:
        nv.ngay_nghi_viec = data.ngay_nghi_viec
    if data.luong_co_ban is not None:
        nv.luong_co_ban = data.luong_co_ban
    if data.trang_thai in ("NGHI_VIEC", "DANG_LAM"):
        nv.trang_thai = data.trang_thai
        if data.trang_thai == "DANG_LAM":
            nv.ngay_nghi_viec = None
    ghi_audit(db, nd.id, "SUA", "nhan_vien", nv.id, cu=cu,
              moi=data.model_dump(exclude_none=True, mode="json"))
    db.commit()
    return {"ok": True, "trang_thai": nv.trang_thai}


@router.put("/nhan-vien/{nv_id}/ho-so")
def cap_nhat_ho_so(nv_id: int, data: HoSoLuongVao, db: Session = Depends(get_db),
                   nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    nv = db.get(NhanVien, nv_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    for k in ("luong_co_ban", "luong_dong_bh", "so_phu_thuoc", "phu_cap_an", "phu_cap_di_lai",
              "phu_cap_dien_thoai", "phu_cap_trach_nhiem", "ma_so_thue", "so_tai_khoan",
              "ngan_hang", "email", "tk_chi_phi"):
        setattr(nv, k, getattr(data, k))
    if data.phu_thuoc_chi_tiet is not None:
        nv.phu_thuoc_chi_tiet = data.phu_thuoc_chi_tiet.strip() or None
    if data.loai_hop_dong is not None:
        if data.loai_hop_dong not in ("CHINH_THUC", "THU_VIEC"):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Loại hợp đồng không hợp lệ")
        nv.loai_hop_dong = data.loai_hop_dong
    if data.cam_ket_08 is not None:
        nv.cam_ket_08 = bool(data.cam_ket_08)
    if "ngay_bat_dau_thu_viec" in data.model_fields_set:      # không gửi = giữ nguyên; gửi null = xóa ngày
        nv.ngay_bat_dau_thu_viec = data.ngay_bat_dau_thu_viec
    if data.chuc_danh is not None:
        nv.chuc_danh = data.chuc_danh
    if data.ho_ten is not None and data.ho_ten.strip():
        nv.ho_ten = data.ho_ten.strip()
    if data.ma is not None and data.ma.strip():
        trung = db.query(NhanVien).filter(NhanVien.ma == data.ma.strip(),
                                          NhanVien.id != nv.id).first()
        if trung:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Mã NV '{data.ma}' đã tồn tại")
        nv.ma = data.ma.strip()
    # "Bắt đầu từ kỳ": áp hồ sơ mới vào các KỲ CHƯA CHỐT từ kỳ đã chọn — bảng lương khớp ngay,
    # các kỳ đã chốt (đã hạch toán) giữ nguyên.
    tinh_lai = []
    if data.ap_dung_tu:
        for bl in (db.query(BangLuong).filter(BangLuong.nhan_vien_id == nv.id,
                                              BangLuong.thang >= data.ap_dung_tu)
                   .order_by(BangLuong.thang).all()):
            ky = db.get(KyLuong, bl.thang)
            if ky is not None and ky.trang_thai == "DA_CHOT":
                continue
            _ap_dung_tinh(db, nv, bl)
            if ky is not None:
                _cap_nhat_tong_ky(db, ky)
            tinh_lai.append(bl.thang)
    ghi_audit(db, nd.id, "CAP_NHAT", "nhan_vien", nv.id,
              moi={"luong_co_ban": _f(nv.luong_co_ban), "tinh_lai": tinh_lai,
                   "ngay_bat_dau_thu_viec": str(nv.ngay_bat_dau_thu_viec) if nv.ngay_bat_dau_thu_viec else None})
    db.commit()
    return {"id": nv.id, "trang_thai": "DA_LUU", "tinh_lai": tinh_lai}


# ----- Kỳ lương: tạo & sinh bảng lương cho toàn bộ NV đang làm -----
@router.post("/ky-luong")
def tao_ky_luong(data: KyLuongVao, db: Session = Depends(get_db),
                 nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    y, mth = int(data.thang[:4]), int(data.thang[5:7])
    ngay_chot = data.ngay_chot or date(y, mth, 7) if mth != 12 else (data.ngay_chot or date(y, 12, 7))
    ky = db.get(KyLuong, data.thang)
    if ky is None:
        ky = KyLuong(thang=data.thang); db.add(ky)
    if ky.trang_thai == "DA_CHOT":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Kỳ lương đã chốt, không thể sinh lại.")
    ky.cong_chuan = data.cong_chuan
    ky.ngay_chot = ngay_chot
    n, dong_bo_wt = 0, 0
    for nv in db.query(NhanVien).filter_by(trang_thai="DANG_LAM").all():
        bl = db.query(BangLuong).filter_by(nhan_vien_id=nv.id, thang=data.thang).first()
        moi = bl is None
        if bl is None:
            bl = BangLuong(nhan_vien_id=nv.id, thang=data.thang); db.add(bl)
        bl.cong_chuan = data.cong_chuan
        if moi:
            bl.cong_thuc_te = data.cong_chuan
            # PHÂN BỔ mặc định theo hồ sơ NV (mẫu): thưởng chuyên cần + PC độc hại
            bl.thuong_chuyen_can = getattr(nv, "thuong_chuyen_can", 0) or 0
            bl.pc_doc_hai = getattr(nv, "pc_doc_hai", 0) or 0
        bl.trang_thai = "CHO_DUYET"
        db.flush()
        # kéo số liệu Working time & Overtime ĐÃ DUYỆT vào cột tăng ca + khấu trừ
        wt = _wt_so_lieu_luong(db, nv.id, data.thang)
        if wt is not None:
            bl.gio_ot_thuong = wt["gio_ot_thuong"]
            bl.gio_ot_cuoi_tuan = wt["gio_ot_cuoi_tuan"]
            bl.gio_ot_le = wt["gio_ot_le"]
            bl.ngay_nghi_kpep = wt["ngay_nghi_kpep"]
            dong_bo_wt += 1
        _ap_dung_tinh(db, nv, bl)
        n += 1
    _cap_nhat_tong_ky(db, ky)
    ghi_audit(db, nd.id, "TAO", "ky_luong", None,
              moi={"thang": data.thang, "so_nv": n, "dong_bo_wt": dong_bo_wt})
    db.commit()
    return {"thang": data.thang, "so_nhan_vien": n, "ngay_chot": str(ngay_chot),
            "cong_chuan": _f(ky.cong_chuan), "trang_thai": ky.trang_thai,
            "dong_bo_wt": dong_bo_wt}


@router.get("/ky-luong")
def ds_ky_luong(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    out = []
    for ky in db.query(KyLuong).order_by(KyLuong.thang.desc()).all():
        out.append({"thang": ky.thang, "cong_chuan": _f(ky.cong_chuan),
                    "ngay_chot": str(ky.ngay_chot) if ky.ngay_chot else None,
                    "trang_thai": ky.trang_thai, "da_gui_email": bool(ky.da_gui_email),
                    "tong_thu_nhap": _f(ky.tong_thu_nhap), "tong_thuc_linh": _f(ky.tong_thuc_linh),
                    "tong_chi_phi_dn": _f(ky.tong_chi_phi_dn)})
    return out


@router.get("/ky-luong/{thang}")
def chi_tiet_ky(thang: str, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    ky = db.get(KyLuong, thang)
    rows = db.query(BangLuong).filter_by(thang=thang).order_by(BangLuong.id).all()
    pl = [_pl_dict(db, r) for r in rows]
    tre_han = bool(ky and ky.ngay_chot and date.today() > ky.ngay_chot and ky.trang_thai != "DA_CHOT")
    head = ({"thang": ky.thang, "cong_chuan": _f(ky.cong_chuan),
             "ngay_chot": str(ky.ngay_chot) if ky.ngay_chot else None, "trang_thai": ky.trang_thai,
             "da_gui_email": bool(ky.da_gui_email)} if ky else
            {"thang": thang, "trang_thai": "CHUA_TAO"})
    return {"ky": head, "tre_han": tre_han, "phieu": pl,
            "tong": {"thu_nhap": sum(p["tong_thu_nhap"] for p in pl),
                     "thuc_linh": sum(p["thuc_linh"] for p in pl),
                     "bh_nv": sum(p["bhxh"] + p["bhyt"] + p["bhtn"] for p in pl),
                     "bh_dn": sum(p["bhxh_dn"] + p["bhyt_dn"] + p["bhtn_dn"] + p["kpcd_dn"] for p in pl),
                     "thue_tncn": sum(p["thue_tncn"] for p in pl),
                     "chi_phi_dn": sum(p["chi_phi_dn"] for p in pl)}}


@router.get("/phieu-luong/{bl_id}")
def chi_tiet_phieu(bl_id: int, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    bl = db.get(BangLuong, bl_id)
    if bl is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu lương")
    return _pl_dict(db, bl)


# ----- Chấm công / OT / tạm ứng cho 1 nhân viên -> tính lại -----
@router.put("/phieu-luong/{bl_id}")
def cham_cong_phieu(bl_id: int, data: ChamCongLuongVao, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    bl = db.get(BangLuong, bl_id)
    if bl is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu lương")
    if bl.trang_thai == "DA_DUYET":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Kỳ lương đã chốt — hãy bấm “Mở lại kỳ” (CEO/Admin) để điều chỉnh, rồi chốt lại.")
    for k in ("cong_thuc_te", "gio_ot_thuong", "gio_ot_cuoi_tuan", "gio_ot_le", "tam_ung",
              "phu_cap_khac", "ngay_nghi_kpep", "so_phut_di_tre", "khau_tru_khac",
              "nghi_huong_luong", "thuong_chuyen_can", "pc_doc_hai", "pc_cong_tac", "thuong_htcv"):
        v = getattr(data, k)
        if v is not None:
            setattr(bl, k, v)
    nv = db.get(NhanVien, bl.nhan_vien_id)
    if data.luu_mac_dinh:   # ghi nhớ phân bổ cho các kỳ sau
        nv.thuong_chuyen_can = bl.thuong_chuyen_can or 0
        nv.pc_doc_hai = bl.pc_doc_hai or 0
    _ap_dung_tinh(db, nv, bl)
    ky = db.get(KyLuong, bl.thang)
    if ky:
        _cap_nhat_tong_ky(db, ky)
    from ..audit import ghi_audit
    ghi_audit(db, nd.id, "SUA_PHIEU_LUONG", "bang_luong", bl.id,
              moi={k: float(getattr(data, k)) for k in
                   ("cong_thuc_te", "gio_ot_thuong", "gio_ot_cuoi_tuan", "gio_ot_le",
                    "tam_ung", "phu_cap_khac", "ngay_nghi_kpep", "so_phut_di_tre", "khau_tru_khac")
                   if getattr(data, k) is not None})
    db.commit()
    return _pl_dict(db, bl, nv)


# ----- CHỐT lương: tính lại + hạch toán chi phí + khóa kỳ -----
@router.post("/ky-luong/{thang}/chot")
def chot_ky_luong(thang: str, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")),
                  __: NguoiDung = Depends(chi_vai_tro("KTT", "CEO"))):
    ky = db.get(KyLuong, thang)
    if ky is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chưa tạo kỳ lương này")
    if ky.trang_thai == "DA_CHOT":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Kỳ lương đã chốt rồi.")
    rows = db.query(BangLuong).filter_by(thang=thang).all()
    if not rows:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Kỳ chưa có bảng lương.")
    me = nhan_vien_id_cua(db, nd.id)
    so_bt = 0
    for bl in rows:
        nv = db.get(NhanVien, bl.nhan_vien_id)
        _ap_dung_tinh(db, nv, bl)
        so_bt += len(hach_toan_luong(db, bl))
        bl.trang_thai = "DA_DUYET"
        bl.nguoi_duyet_ktt = me
        bl.nguoi_ky_ceo = me
    ky.trang_thai = "DA_CHOT"
    ky.nguoi_chot = me
    _cap_nhat_tong_ky(db, ky)
    ghi_audit(db, nd.id, "DUYET", "ky_luong", None,
              moi={"thang": thang, "so_bang": len(rows), "so_but_toan": so_bt})
    db.commit()
    return {"thang": thang, "so_bang": len(rows), "so_but_toan_luong": so_bt,
            "tong_chi_phi_dn": _f(ky.tong_chi_phi_dn), "trang_thai": "DA_CHOT"}


def _bt_luong_cua(db, bl_ids: list[int]):
    """Bút toán lương đã hạch toán của các phiếu (nguon='LUONG', nguon_id=bang_luong.id)."""
    if not bl_ids:
        return []
    return db.query(ButToan).filter(ButToan.nguon == "LUONG",
                                    ButToan.nguon_id.in_(bl_ids)).all()


# ----- MỞ LẠI kỳ đã chốt để điều chỉnh (gỡ bút toán lương) — CEO/ADMIN -----
@router.post("/ky-luong/{thang}/mo-lai")
def mo_lai_ky_luong(thang: str, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Mở khóa kỳ lương đã chốt: GỠ toàn bộ bút toán lương của kỳ rồi đưa kỳ về NHAP
    để sửa/xóa. Chốt lại sẽ hạch toán mới hoàn toàn."""
    ky = db.get(KyLuong, thang)
    if ky is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chưa tạo kỳ lương này")
    if ky.trang_thai != "DA_CHOT":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Kỳ lương chưa chốt — không cần mở lại.")
    rows = db.query(BangLuong).filter_by(thang=thang).all()
    bts = _bt_luong_cua(db, [b.id for b in rows])
    for bt in bts:
        db.delete(bt)
    for bl in rows:
        bl.trang_thai = "CHO_DUYET"
        bl.nguoi_duyet_ktt = None
        bl.nguoi_ky_ceo = None
    ky.trang_thai = "NHAP"
    ky.nguoi_chot = None
    db.flush()
    _cap_nhat_tong_ky(db, ky)
    ghi_audit(db, nd.id, "SUA", "ky_luong", None,
              moi={"thang": thang, "mo_lai_ky": True, "but_toan_da_go": len(bts),
                   "so_bang": len(rows)})
    db.commit()
    return {"thang": thang, "trang_thai": "NHAP", "but_toan_da_go": len(bts),
            "so_bang": len(rows)}


# ----- XÓA 1 phiếu lương trong kỳ — CEO/ADMIN, giữ vết kế toán -----
@router.delete("/phieu-luong/{bl_id}")
def xoa_phieu_luong(bl_id: int, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    bl = db.get(BangLuong, bl_id)
    if bl is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu lương")
    ky = db.get(KyLuong, bl.thang)
    if (ky is not None and ky.trang_thai == "DA_CHOT") or bl.trang_thai == "DA_DUYET":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Kỳ lương {bl.thang} đã chốt và đã hạch toán — hãy bấm “Mở lại kỳ” trước khi xóa phiếu.")
    con_bt = len(_bt_luong_cua(db, [bl.id]))
    if con_bt:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Phiếu lương này còn {con_bt} bút toán lương đã ghi sổ — hãy “Mở lại kỳ” để gỡ bút toán trước.")
    nv = db.get(NhanVien, bl.nhan_vien_id)
    ghi_audit(db, nd.id, "XOA", "bang_luong", bl_id,
              cu={"thang": bl.thang, "nhan_vien": (nv.ho_ten if nv else bl.nhan_vien_id),
                  "thuc_linh": _f(bl.thuc_linh)})
    db.delete(bl)
    db.flush()
    if ky is not None:
        _cap_nhat_tong_ky(db, ky)
    db.commit()
    return {"da_xoa": True}


# ----- XÓA CẢ KỲ lương (mọi phiếu trong tháng) — CEO/ADMIN -----
@router.delete("/ky-luong/{thang}")
def xoa_ky_luong(thang: str, db: Session = Depends(get_db),
                 nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    ky = db.get(KyLuong, thang)
    rows = db.query(BangLuong).filter_by(thang=thang).all()
    if ky is None and not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chưa tạo kỳ lương này")
    if ky is not None and ky.trang_thai == "DA_CHOT":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Kỳ lương đã chốt và đã hạch toán — hãy bấm “Mở lại kỳ” trước khi xóa.")
    con_bt = len(_bt_luong_cua(db, [b.id for b in rows]))
    if con_bt:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Kỳ còn {con_bt} bút toán lương đã ghi sổ — hãy “Mở lại kỳ” để gỡ bút toán trước.")
    for bl in rows:
        db.delete(bl)
    if ky is not None:
        db.delete(ky)
    ghi_audit(db, nd.id, "XOA", "ky_luong", None,
              cu={"thang": thang, "so_bang": len(rows)})
    db.commit()
    return {"da_xoa": True, "so_bang": len(rows)}


# ----- GỬI EMAIL phiếu lương từng người (chậm nhất ngày 7) -----
def _email_phieu_luong_html(nv, p):
    def vn(x):
        return f"{x:,.0f}đ"
    return f"""<div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;color:#1f2937">
<div style="background:#0e7490;color:#fff;padding:14px 18px;border-radius:8px 8px 0 0">
  <div style="font-size:16px;font-weight:bold">{settings.cong_ty_ten}</div>
  <div style="font-size:12px;opacity:.9">{settings.cong_ty_dia_chi}</div></div>
<div style="border:1px solid #e5e7eb;border-top:0;padding:18px;border-radius:0 0 8px 8px">
  <h2 style="margin:0 0 4px">PHIẾU LƯƠNG THÁNG {p['thang']}</h2>
  <div style="color:#6b7280;font-size:13px;margin-bottom:12px">Nhân viên: <b>{nv.ho_ten}</b>{' · ' + (nv.chuc_danh or '') if nv.chuc_danh else ''} · Mã NV: {nv.ma or nv.id}</div>
  <table style="width:100%;border-collapse:collapse;font-size:14px">
    <tr><td style="padding:5px 0">Công chuẩn / thực tế</td><td style="text-align:right">{p['cong_chuan']:.0f} / {p['cong_thuc_te']:.0f}</td></tr>
    <tr><td>Lương theo công</td><td style="text-align:right">{vn(p['luong_thuc_te'] + p.get('khau_tru_nghi',0) + p.get('khau_tru_tre',0))}</td></tr>
    <tr><td>Tăng ca (thường {p['gio_ot_thuong']:.0f}h · cuối tuần {p['gio_ot_cuoi_tuan']:.0f}h · lễ {p['gio_ot_le']:.0f}h)</td><td style="text-align:right">{vn(p['ot'])}</td></tr>
    <tr><td>Phụ cấp{(' (gồm phát sinh ' + vn(p['phu_cap_khac']) + ')') if p.get('phu_cap_khac') else ''}</td><td style="text-align:right">{vn(p['phu_cap'])}</td></tr>
    {f'<tr><td style="color:#b91c1c">Trừ nghỉ không phép ({p["ngay_nghi_kpep"]:.1f} ngày)</td><td style="text-align:right;color:#b91c1c">-{vn(p["khau_tru_nghi"])}</td></tr>' if p.get('khau_tru_nghi') else ''}
    {f'<tr><td style="color:#b91c1c">Trừ đi trễ ({p["so_phut_di_tre"]} phút)</td><td style="text-align:right;color:#b91c1c">-{vn(p["khau_tru_tre"])}</td></tr>' if p.get('khau_tru_tre') else ''}
    <tr style="border-top:1px solid #e5e7eb;font-weight:bold"><td style="padding-top:6px">TỔNG THU NHẬP</td><td style="text-align:right;padding-top:6px">{vn(p['tong_thu_nhap'])}</td></tr>
    <tr><td style="color:#b91c1c">BHXH (8%)</td><td style="text-align:right;color:#b91c1c">-{vn(p['bhxh'])}</td></tr>
    <tr><td style="color:#b91c1c">BHYT (1,5%)</td><td style="text-align:right;color:#b91c1c">-{vn(p['bhyt'])}</td></tr>
    <tr><td style="color:#b91c1c">BHTN (1%)</td><td style="text-align:right;color:#b91c1c">-{vn(p['bhtn'])}</td></tr>
    <tr><td style="color:#b91c1c">Thuế TNCN</td><td style="text-align:right;color:#b91c1c">-{vn(p['thue_tncn'])}</td></tr>
    {f'<tr><td style="color:#b91c1c">Khấu trừ khác</td><td style="text-align:right;color:#b91c1c">-{vn(p["khau_tru_khac"])}</td></tr>' if p.get('khau_tru_khac') else ''}
    {f'<tr><td style="color:#b91c1c">Tạm ứng</td><td style="text-align:right;color:#b91c1c">-{vn(p["tam_ung"])}</td></tr>' if p['tam_ung'] else ''}
    <tr style="border-top:2px solid #0e7490;font-weight:bold;font-size:16px"><td style="padding-top:8px;color:#0e7490">THỰC LĨNH</td><td style="text-align:right;padding-top:8px;color:#0e7490">{vn(p['thuc_linh'])}</td></tr>
  </table>
  {f'<div style="color:#6b7280;font-size:12px;margin-top:10px">Chuyển khoản: {nv.so_tai_khoan} - {nv.ngan_hang or ""}</div>' if nv.so_tai_khoan else ''}
  <div style="color:#9ca3af;font-size:11px;margin-top:14px;border-top:1px solid #f3f4f6;padding-top:8px">
    Phiếu lương tự động từ hệ thống ERP SVWS. Mọi thắc mắc vui lòng liên hệ Phòng Hành chính - Nhân sự.</div>
</div></div>"""


@router.post("/ky-luong/{thang}/gui-email")
def gui_email_luong(thang: str, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ky = db.get(KyLuong, thang)
    if ky is None or ky.trang_thai != "DA_CHOT":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cần CHỐT kỳ lương trước khi gửi email.")
    rows = db.query(BangLuong).filter_by(thang=thang).all()
    provider = lay_email_provider()
    da_gui, bo_qua = 0, []
    for bl in rows:
        nv = db.get(NhanVien, bl.nhan_vien_id)
        to = nv.email
        if not to and nv.nguoi_dung_id:
            u = db.get(NguoiDung, nv.nguoi_dung_id)
            to = u.email if u else None
        if not to:
            bo_qua.append(nv.ho_ten); continue
        p = _pl_dict(db, bl, nv)
        provider.gui(to, f"[SVWS] Phiếu lương tháng {thang} - {nv.ho_ten}",
                     _email_phieu_luong_html(nv, p), gui_tu=settings.cong_ty_email)
        bl.email_sent = True
        bl.ngay_gui_email = datetime.now()
        da_gui += 1
    ky.da_gui_email = True
    tre_han = bool(ky.ngay_chot and date.today() > ky.ngay_chot)
    ghi_audit(db, nd.id, "GUI_EMAIL", "ky_luong", None, moi={"thang": thang, "da_gui": da_gui})
    db.commit()
    return {"thang": thang, "da_gui": da_gui, "bo_qua_thieu_email": bo_qua,
            "tre_han": tre_han, "han_chot": str(ky.ngay_chot) if ky.ngay_chot else None}


# ---- ➕ Thêm MỘT nhân sự vào kỳ lương đang mở (NV mới vào / bị sót khi sinh bảng) ----
from pydantic import BaseModel as _TnkBase


class ThemNvKyVao(_TnkBase):
    nhan_vien_id: int
    cong_thuc_te: float | None = None


@router.post("/ky-luong/{thang}/them-nv")
def them_nv_vao_ky(thang: str, data: ThemNvKyVao, db: Session = Depends(get_db),
                   nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ky = db.get(KyLuong, thang)
    if ky is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Kỳ chưa tạo — bấm Sinh/cập nhật bảng lương trước.")
    if ky.trang_thai == "DA_CHOT":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Kỳ đã chốt — bấm 🔓 Mở lại kỳ trước khi thêm nhân sự.")
    nv = db.get(NhanVien, data.nhan_vien_id)
    if nv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân viên")
    if db.query(BangLuong).filter_by(nhan_vien_id=nv.id, thang=thang).first():
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"{nv.ho_ten} đã có trong bảng lương kỳ này")
    bl = BangLuong(nhan_vien_id=nv.id, thang=thang, cong_chuan=ky.cong_chuan or 26,
                   cong_thuc_te=(data.cong_thuc_te if data.cong_thuc_te is not None
                                 else (ky.cong_chuan or 26)),
                   trang_thai="CHO_DUYET")
    # PHÂN BỔ mặc định theo hồ sơ NV (mẫu): thưởng chuyên cần + PC độc hại
    bl.thuong_chuyen_can = getattr(nv, "thuong_chuyen_can", 0) or 0
    bl.pc_doc_hai = getattr(nv, "pc_doc_hai", 0) or 0
    db.add(bl); db.flush()
    wt = _wt_so_lieu_luong(db, nv.id, thang)
    if wt is not None:
        bl.gio_ot_thuong = wt["gio_ot_thuong"]; bl.gio_ot_cuoi_tuan = wt["gio_ot_cuoi_tuan"]
        bl.gio_ot_le = wt["gio_ot_le"]; bl.ngay_nghi_kpep = wt["ngay_nghi_kpep"]
    _ap_dung_tinh(db, nv, bl)
    _cap_nhat_tong_ky(db, ky)
    ghi_audit(db, nd.id, "THEM_NV_KY", "bang_luong", bl.id, moi={"thang": thang, "nv": nv.id})
    db.commit()
    return {"ok": True, "id": bl.id, "ho_ten": nv.ho_ten}


# ---- 🔄 Đồng bộ CHỨC DANH nhân viên theo VAI TRÒ tài khoản (mục Cấu hình) ----
@router.post("/dong-bo-chuc-danh")
def dong_bo_chuc_danh(db: Session = Depends(get_db),
                      nd: NguoiDung = Depends(yeu_cau(MODULE, "DUYET"))):
    """Khi Cấu hình đổi vai trò tài khoản (thăng chức, chuyển vị trí...), bấm nút này để
    chức danh trong Hồ sơ lương / JD-KPI / bảng lương khớp lại. Hồ sơ chưa gắn tài khoản
    (khớp qua nguoi_dung_id hoặc email) thì giữ nguyên và được liệt kê ra."""
    thay_doi, khong_tk = [], []
    for nv in db.query(NhanVien).order_by(NhanVien.id).all():
        user = None
        if getattr(nv, "nguoi_dung_id", None):
            user = db.get(NguoiDung, nv.nguoi_dung_id)
        if user is None and nv.email:
            user = db.query(NguoiDung).filter(func.lower(NguoiDung.email) == nv.email.lower()).first()
        if user is None or user.vai_tro is None:
            khong_tk.append(nv.ho_ten)
            continue
        ten_moi = (user.vai_tro.ten or "").strip()
        if ten_moi and (nv.chuc_danh or "").strip() != ten_moi:
            thay_doi.append({"id": nv.id, "ho_ten": nv.ho_ten,
                             "cu": nv.chuc_danh, "moi": ten_moi})
            nv.chuc_danh = ten_moi
    if thay_doi:
        ghi_audit(db, nd.id, "DONG_BO_CD", "nhan_vien", None, moi={"so_thay_doi": len(thay_doi)})
        db.commit()
    return {"thay_doi": thay_doi, "khong_tai_khoan": khong_tk}


# ---- 📥 Nhập CHẤM CÔNG + PHÂN BỔ theo kỳ từ file Excel (dùng mỗi tháng) ----
_CC_COT = {   # tên cột chuẩn hóa -> trường phiếu lương theo kỳ
    "ho ten": "ho_ten", "ho va ten": "ho_ten", "ten nhan vien": "ho_ten",
    "ma nv": "ma", "manv": "ma",
    "cong": "cong_thuc_te", "cong thuc te": "cong_thuc_te", "tong cong": "cong_thuc_te", "tong nc": "cong_thuc_te",
    "nghi huong luong": "nghi_huong_luong",
    "gio ot thuong": "gio_ot_thuong", "ot thuong": "gio_ot_thuong", "gio tang ca": "gio_ot_thuong",
    "ot cuoi tuan": "gio_ot_cuoi_tuan", "gio ot cuoi tuan": "gio_ot_cuoi_tuan",
    "ot le": "gio_ot_le", "gio ot le": "gio_ot_le",
    "chuyen can": "thuong_chuyen_can", "thuong chuyen can": "thuong_chuyen_can",
    "pc doc hai": "pc_doc_hai", "doc hai": "pc_doc_hai",
    "pc cong tac": "pc_cong_tac", "cong tac": "pc_cong_tac",
    "thuong htcv": "thuong_htcv", "htcv": "thuong_htcv", "thuong hoan thanh cong viec": "thuong_htcv",
    "pc khac": "phu_cap_khac", "phu cap khac": "phu_cap_khac", "thuong khac": "phu_cap_khac",
    "tam ung": "tam_ung", "khau tru khac": "khau_tru_khac",
    "nghi khong phep": "ngay_nghi_kpep", "nghi kp": "ngay_nghi_kpep",
    "di tre": "so_phut_di_tre", "phut di tre": "so_phut_di_tre",
}


@router.post("/ky-luong/{thang}/cham-cong-excel")
async def nhap_cham_cong_excel(thang: str, file: UploadFile = File(...),
                               db: Session = Depends(get_db),
                               nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """Cập nhật CHẤM CÔNG + PHÂN BỔ của kỳ từ Excel: khớp Mã NV/Họ tên; chỉ cột có
    trong file mới được ghi; phiếu tính lại ngay. Nhân viên phải ĐÃ có phiếu trong kỳ."""
    ky = db.get(KyLuong, thang)
    if ky is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Kỳ chưa tạo — bấm Sinh/cập nhật bảng lương trước.")
    if ky.trang_thai == "DA_CHOT":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Kỳ đã chốt — Mở lại kỳ trước khi nhập.")
    import io
    from openpyxl import load_workbook
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File quá lớn (tối đa 10MB)")
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không mở được file — cần .xlsx")
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    cot, dong_bd = None, None
    for i, r in enumerate(rows[:15]):
        m = {}
        for j, v in enumerate(r or ()):
            f = _CC_COT.get(_hs_chuan(v))
            if f and f not in m.values():
                m[j] = f
        if len(m) >= 2 and ("ho_ten" in m.values() or "ma" in m.values()):
            cot, dong_bd = m, i + 1
            break
    if not cot:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Không tìm thấy dòng tiêu đề (cần cột Họ tên/Mã NV + Công, Giờ OT, Chuyên cần...)")

    def sof(v):
        if v is None or str(v).strip() == "":
            return None
        if isinstance(v, (int, float)):
            return float(v)
        t = str(v).strip().replace(" ", "").replace(".", "").replace(",", ".")
        try:
            return float(t)
        except Exception:
            return None

    _TIEN = ("thuong_chuyen_can", "pc_doc_hai", "pc_cong_tac", "thuong_htcv",
             "phu_cap_khac", "tam_ung", "khau_tru_khac")
    cap_nhat, bo_qua, chi_tiet = 0, 0, []
    for r in rows[dong_bd:]:
        if not r or all(v is None or str(v).strip() == "" for v in r):
            continue
        it = {}
        for j, f in cot.items():
            v = r[j] if j < len(r) else None
            if f in ("ho_ten", "ma"):
                if v is not None and str(v).strip():
                    it[f] = str(v).strip()
            else:
                x = sof(v)
                if x is not None:
                    it[f] = x
        ten, ma = it.get("ho_ten", ""), it.get("ma", "")
        if not ten and not ma:
            continue
        nv = None
        if ma:
            nv = db.query(NhanVien).filter(NhanVien.ma == ma).first()
        if nv is None and ten:
            nv = db.query(NhanVien).filter(NhanVien.ho_ten.ilike(ten)).first()
        if nv is None:
            bo_qua += 1; chi_tiet.append({"ten": ten or ma, "kq": "Không tìm thấy nhân viên"})
            continue
        bl = db.query(BangLuong).filter_by(nhan_vien_id=nv.id, thang=thang).first()
        if bl is None:
            bo_qua += 1
            chi_tiet.append({"ten": nv.ho_ten, "kq": "Chưa có phiếu trong kỳ — bấm Sinh bảng / ➕ Thêm nhân sự trước"})
            continue
        doi = 0
        for f, v in it.items():
            if f in ("ho_ten", "ma"):
                continue
            if f == "so_phut_di_tre":
                bl.so_phut_di_tre = int(v)
            else:
                setattr(bl, f, Decimal(str(round(v, 2))) if f not in _TIEN else Decimal(str(round(v))))
            doi += 1
        if doi:
            _ap_dung_tinh(db, nv, bl)
            cap_nhat += 1
            chi_tiet.append({"ten": nv.ho_ten, "kq": f"Cập nhật {doi} cột — thực lĩnh {int(bl.thuc_linh or 0):,}".replace(",", ".") + " đ"})
        else:
            bo_qua += 1; chi_tiet.append({"ten": nv.ho_ten, "kq": "Không có số liệu"})
    _cap_nhat_tong_ky(db, ky)
    ghi_audit(db, nd.id, "NHAP_CC_EXCEL", "bang_luong", None,
              moi={"thang": thang, "cap_nhat": cap_nhat})
    db.commit()
    return {"cap_nhat": cap_nhat, "bo_qua": bo_qua, "chi_tiet": chi_tiet}


# =====================================================================================
# 👷 NHÂN SỰ THUÊ NGOÀI (mig 136) — cá nhân KHÔNG ký HĐLĐ: dịch vụ / khoán việc / CTV /
# thời vụ / hộ kinh doanh. Không đóng BHXH qua công ty, không giảm trừ gia cảnh; thuế TNCN
# khấu trừ TẠI NGUỒN theo THUẾ SUẤT TOÀN PHẦN (TT 111/2013/TT-BTC Điều 25 khoản 1 điểm i:
# cư trú 10% khi mỗi lần trả ≥ 2.000.000 đ; Điều 18: không cư trú 20%). Có cam kết
# 08/CK-TNCN (TT 80/2021) + MST + ước tính thu nhập cả năm chưa tới mức chịu thuế → tạm
# không khấu trừ. Hộ kinh doanh xuất hóa đơn → không khấu trừ (hộ tự kê khai).
# =====================================================================================
from pydantic import BaseModel as _TnBase, Field as _TnField
from sqlalchemy.orm.attributes import flag_modified as _tn_flag
from ..models import NhanSuThueNgoai, ThanhToanThueNgoai

TN_LOAI = {"DICH_VU": "Hợp đồng dịch vụ", "KHOAN_VIEC": "Hợp đồng khoán việc", "CTV": "Cộng tác viên",
           "THOI_VU": "Thời vụ (HĐLĐ dưới 1 tháng)", "HO_KINH_DOANH": "Hộ / cá nhân kinh doanh (có hóa đơn)"}
TN_HO_SO = [("hop_dong", "Hợp đồng (dịch vụ / khoán việc / CTV) đã ký"),
            ("cccd", "Bản sao CCCD"),
            ("mst", "Mã số thuế cá nhân"),
            ("tai_khoan", "Số tài khoản ngân hàng (chi ≥ 5 triệu phải chuyển khoản)"),
            ("cam_ket", "Cam kết 08/CK-TNCN (chỉ khi không khấu trừ)"),
            ("hoa_don", "Hóa đơn của hộ kinh doanh (chỉ hộ / cá nhân kinh doanh)"),
            ("giay_phep", "Giấy đăng ký hộ kinh doanh (chỉ hộ kinh doanh)")]


class ThueNgoaiVao(_TnBase):
    ma: str | None = None
    ho_ten: str = _TnField(min_length=1, max_length=120)
    ngay_sinh: date | None = None
    cccd: str | None = None
    cccd_ngay_cap: date | None = None
    cccd_noi_cap: str | None = None
    dia_chi: str | None = None
    dien_thoai: str | None = None
    email: str | None = None
    ma_so_thue: str | None = None
    cu_tru: bool = True
    loai_hop_dong: str = _TnField(default="DICH_VU", pattern="^(DICH_VU|KHOAN_VIEC|CTV|THOI_VU|HO_KINH_DOANH)$")
    so_hop_dong: str | None = None
    ngay_ky: date | None = None
    ngay_bat_dau: date | None = None
    ngay_ket_thuc: date | None = None
    noi_dung_cv: str | None = None
    don_gia: Decimal = Decimal(0)
    don_vi: str | None = None
    ngan_hang: str | None = None
    so_tai_khoan: str | None = None
    chu_tai_khoan: str | None = None
    cam_ket_08: bool = False
    cam_ket_ngay: date | None = None
    hkd_hoa_don: bool = False
    tk_chi_phi: str = "642"
    ho_so: dict | None = None
    trang_thai: str = _TnField(default="DANG_HOP_TAC", pattern="^(DANG_HOP_TAC|KET_THUC)$")
    ghi_chu: str | None = None


class ThanhToanTnVao(_TnBase):
    thue_ngoai_id: int
    ky: str = _TnField(pattern=r"^\d{4}-\d{2}$")
    ngay: date | None = None
    noi_dung: str | None = None
    khoi_luong: Decimal = Decimal(1)
    don_gia: Decimal = Decimal(0)
    khoan_khac: Decimal = Decimal(0)
    hinh_thuc: str = _TnField(default="CK", pattern="^(CK|TM)$")
    so_chung_tu: str | None = None
    bien_ban_nghiem_thu: bool = False
    chung_tu_khau_tru: str | None = None
    so_hoa_don: str | None = None
    ghi_chu: str | None = None


class TnChiVao(_TnBase):
    ngay_chi: date | None = None
    so_chung_tu: str | None = None
    hinh_thuc: str | None = None
    chung_tu_khau_tru: str | None = None


def _tn_vnd(x) -> str:
    return f"{int(x or 0):,}".replace(",", ".")


def _tn_ts(db):
    ts = _lay_tham_so_luong(db)
    return {"nguong": _Dec(str(getattr(ts, "tn_nguong_khau_tru", None) or 2000000)),
            "tl_ct": _Dec(str(getattr(ts, "tn_tl_thue_cu_tru", None) or "0.10")),
            "tl_kct": _Dec(str(getattr(ts, "tn_tl_thue_khong_cu_tru", None) or "0.20")),
            "nguong_ck": _Dec(str(getattr(ts, "tn_nguong_khong_tien_mat", None) or 5000000)),
            "gt_ban_than": _Dec(str(ts.giam_tru_ban_than or 11000000))}


def _tn_luy_ke_nam(db, tn_id: int, nam: int, tru_id: int | None = None) -> _Dec:
    q = db.query(func.coalesce(func.sum(ThanhToanThueNgoai.thu_nhap), 0)).filter(
        ThanhToanThueNgoai.thue_ngoai_id == tn_id, ThanhToanThueNgoai.ky.like(f"{nam}-%"))
    if tru_id:
        q = q.filter(ThanhToanThueNgoai.id != tru_id)
    return _Dec(str(q.scalar() or 0))


def _tn_tinh_thue(db, ng: NhanSuThueNgoai, thu_nhap: _Dec, ky: str, tru_id: int | None = None):
    """Trả (thue_suat, thue, ly_do, canh_bao[]) cho MỘT lần chi trả."""
    p = _tn_ts(db)
    cb = []
    thu_nhap = _Dec(str(int(thu_nhap or 0)))
    nam = int(ky[:4])
    luy_ke = _tn_luy_ke_nam(db, ng.id, nam, tru_id) + thu_nhap
    nguong_nam = p["gt_ban_than"] * 12
    if ng.loai_hop_dong == "HO_KINH_DOANH" or ng.hkd_hoa_don:
        ts, ly_do = _Dec(0), "Hộ / cá nhân kinh doanh xuất hóa đơn — hộ tự kê khai, DN không khấu trừ TNCN"
        if not ng.hkd_hoa_don:
            cb.append("Hộ kinh doanh nhưng chưa đánh dấu 'xuất hóa đơn' — không có hóa đơn thì phải khấu trừ như cá nhân")
    elif not ng.cu_tru:
        ts, ly_do = p["tl_kct"], f"Cá nhân KHÔNG cư trú — khấu trừ {int(p['tl_kct'] * 100)}% trên tổng thu nhập (TT 111/2013 Điều 18)"
    elif thu_nhap < p["nguong"]:
        ts, ly_do = _Dec(0), f"Dưới ngưỡng {_tn_vnd(p['nguong'])} đ/lần — không khấu trừ"
    elif ng.cam_ket_08 and (ng.ma_so_thue or "").strip():
        ts, ly_do = _Dec(0), "Có cam kết 08/CK-TNCN + MST — tạm thời không khấu trừ (cá nhân tự quyết toán)"
        if luy_ke > nguong_nam:
            cb.append(f"Lũy kế năm {nam} = {_tn_vnd(luy_ke)} đ đã vượt mức không phải nộp thuế "
                      f"({_tn_vnd(nguong_nam)} đ = giảm trừ bản thân × 12) — cam kết 08 KHÔNG còn hợp lệ, phải khấu trừ "
                      f"{int(p['tl_ct'] * 100)}%")
            ts, ly_do = p["tl_ct"], f"Vượt mức cam kết — khấu trừ {int(p['tl_ct'] * 100)}%"
    else:
        ts, ly_do = p["tl_ct"], (f"Cư trú, không HĐLĐ / HĐLĐ < 3 tháng, ≥ {_tn_vnd(p['nguong'])} đ/lần — khấu trừ "
                                 f"{int(p['tl_ct'] * 100)}% (TT 111/2013 Điều 25.1.i)")
        if ng.cam_ket_08 and not (ng.ma_so_thue or "").strip():
            cb.append("Có cam kết 08 nhưng THIẾU mã số thuế — cam kết chỉ hợp lệ khi cá nhân đã có MST tại thời điểm cam kết")
    thue = _Dec(int(thu_nhap * ts))
    return ts, thue, ly_do, cb


def _tn_canh_bao_ho_so(ng: NhanSuThueNgoai, thu_nhap: _Dec, hinh_thuc: str, p: dict, thue: _Dec,
                       chung_tu_khau_tru: str | None, bien_ban: bool, so_hoa_don: str | None):
    cb = []
    hs = ng.ho_so or {}
    if not (ng.so_hop_dong or hs.get("hop_dong")):
        cb.append("Chưa có hợp đồng — chi phí không có hợp đồng sẽ không được trừ khi tính thuế TNDN")
    if not (ng.cccd or hs.get("cccd")):
        cb.append("Thiếu CCCD — cần bản sao CCCD để chứng minh khoản chi cho cá nhân")
    if not (ng.ma_so_thue or "").strip():
        cb.append("Thiếu mã số thuế cá nhân — cần MST để kê khai 05/KK-TNCN và cấp chứng từ khấu trừ")
    if thu_nhap >= p["nguong_ck"] and hinh_thuc != "CK":
        cb.append(f"Chi ≥ {_tn_vnd(p['nguong_ck'])} đ bằng tiền mặt — phải CHUYỂN KHOẢN mới được trừ chi phí thuế TNDN "
                  f"(NĐ 181/2025, Luật thuế TNDN 2025)")
    if hinh_thuc == "CK" and not (ng.so_tai_khoan or "").strip():
        cb.append("Chuyển khoản nhưng chưa có số tài khoản người nhận")
    if not bien_ban and ng.loai_hop_dong in ("KHOAN_VIEC", "DICH_VU", "CTV"):
        cb.append("Chưa có biên bản nghiệm thu / bảng kê khối lượng công việc")
    if thue > 0 and not (chung_tu_khau_tru or "").strip():
        cb.append("Đã khấu trừ thuế — phải cấp CHỨNG TỪ KHẤU TRỪ THUẾ TNCN điện tử cho cá nhân (NĐ 123/2020 Điều 32)")
    if (ng.loai_hop_dong == "HO_KINH_DOANH" or ng.hkd_hoa_don) and not (so_hoa_don or "").strip():
        cb.append("Hộ kinh doanh — thiếu số hóa đơn; không có hóa đơn thì không được trừ chi phí và phải khấu trừ TNCN")
    if ng.loai_hop_dong == "THOI_VU" and ng.ngay_bat_dau and ng.ngay_ket_thuc \
            and (ng.ngay_ket_thuc - ng.ngay_bat_dau).days >= 30:
        cb.append("HĐLĐ từ đủ 1 tháng trở lên thuộc diện BHXH BẮT BUỘC (Luật BHXH 2024) — nên đưa vào Hồ sơ lương chính thức")
    if ng.ngay_ket_thuc and ng.ngay_ket_thuc < date.today() and ng.trang_thai == "DANG_HOP_TAC":
        cb.append(f"Hợp đồng đã hết hạn {ng.ngay_ket_thuc} — cần gia hạn / ký phụ lục trước khi chi trả")
    return cb


def _tn_dict(ng: NhanSuThueNgoai, db=None):
    d = {c: getattr(ng, c) for c in ("id", "ma", "ho_ten", "ngay_sinh", "cccd", "cccd_ngay_cap", "cccd_noi_cap", "dia_chi",
                                     "dien_thoai", "email", "ma_so_thue", "cu_tru", "loai_hop_dong", "so_hop_dong", "ngay_ky",
                                     "ngay_bat_dau", "ngay_ket_thuc", "noi_dung_cv", "don_vi", "ngan_hang", "so_tai_khoan",
                                     "chu_tai_khoan", "cam_ket_08", "cam_ket_ngay", "hkd_hoa_don", "tk_chi_phi", "trang_thai",
                                     "ghi_chu")}
    d["don_gia"] = _f(ng.don_gia)
    d["ho_so"] = ng.ho_so or {}
    d["loai_ten"] = TN_LOAI.get(ng.loai_hop_dong, ng.loai_hop_dong)
    # hồ sơ: mục nào bắt buộc theo loại; thiếu gì
    hs = ng.ho_so or {}
    bat_buoc = ["hop_dong", "cccd", "mst", "tai_khoan"]
    if ng.loai_hop_dong == "HO_KINH_DOANH" or ng.hkd_hoa_don:
        bat_buoc += ["hoa_don", "giay_phep"]
    if ng.cam_ket_08:
        bat_buoc.append("cam_ket")
    tu_dong = {"hop_dong": bool(ng.so_hop_dong), "cccd": bool(ng.cccd), "mst": bool((ng.ma_so_thue or "").strip()),
               "tai_khoan": bool((ng.so_tai_khoan or "").strip()), "cam_ket": bool(ng.cam_ket_08 and ng.cam_ket_ngay)}
    thieu = [k for k in bat_buoc if not (hs.get(k) or tu_dong.get(k))]
    d["ho_so_thieu"] = thieu
    d["ho_so_du"] = not thieu
    if db is not None:
        nam = date.today().year
        d["luy_ke_nam"] = _f(_tn_luy_ke_nam(db, ng.id, nam))
        d["so_lan_chi"] = db.query(func.count(ThanhToanThueNgoai.id)).filter(
            ThanhToanThueNgoai.thue_ngoai_id == ng.id).scalar() or 0
    return d


def _tt_dict(t: ThanhToanThueNgoai, ng: NhanSuThueNgoai | None = None):
    return {"id": t.id, "thue_ngoai_id": t.thue_ngoai_id, "ky": t.ky, "ngay": t.ngay, "noi_dung": t.noi_dung,
            "khoi_luong": _f(t.khoi_luong), "don_gia": _f(t.don_gia), "khoan_khac": _f(t.khoan_khac),
            "thu_nhap": _f(t.thu_nhap), "thue_suat": _f(t.thue_suat), "ly_do_thue": t.ly_do_thue,
            "thue_tncn": _f(t.thue_tncn), "thuc_nhan": _f(t.thuc_nhan), "hinh_thuc": t.hinh_thuc,
            "so_chung_tu": t.so_chung_tu, "bien_ban_nghiem_thu": bool(t.bien_ban_nghiem_thu),
            "chung_tu_khau_tru": t.chung_tu_khau_tru, "so_hoa_don": t.so_hoa_don, "canh_bao": t.canh_bao or [],
            "trang_thai": t.trang_thai, "ngay_duyet": t.ngay_duyet, "ngay_chi": t.ngay_chi, "ghi_chu": t.ghi_chu,
            "ho_ten": ng.ho_ten if ng else None, "ma": ng.ma if ng else None,
            "loai_hop_dong": ng.loai_hop_dong if ng else None, "ma_so_thue": ng.ma_so_thue if ng else None,
            "cccd": ng.cccd if ng else None, "cu_tru": bool(ng.cu_tru) if ng else True}


def _tn_ap_tinh(db, t: ThanhToanThueNgoai, ng: NhanSuThueNgoai):
    """Tính lại thu nhập / thuế / thực nhận / cảnh báo cho một dòng chi trả (chưa chi)."""
    p = _tn_ts(db)
    thu_nhap = _Dec(int(_Dec(str(t.khoi_luong or 0)) * _Dec(str(t.don_gia or 0)))) + _Dec(int(t.khoan_khac or 0))
    if thu_nhap <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Thu nhập phải > 0 (khối lượng × đơn giá + khoản khác)")
    ts, thue, ly_do, cb = _tn_tinh_thue(db, ng, thu_nhap, t.ky, t.id)
    t.thu_nhap, t.thue_suat, t.thue_tncn, t.thuc_nhan, t.ly_do_thue = thu_nhap, ts, thue, thu_nhap - thue, ly_do[:160]
    cb += _tn_canh_bao_ho_so(ng, thu_nhap, t.hinh_thuc, p, thue, t.chung_tu_khau_tru, bool(t.bien_ban_nghiem_thu), t.so_hoa_don)
    t.canh_bao = cb
    _tn_flag(t, "canh_bao")


@router.get("/thue-ngoai/loai")
def tn_loai(_=Depends(yeu_cau(MODULE, "XEM"))):
    return {"loai": TN_LOAI, "ho_so": TN_HO_SO}


@router.get("/thue-ngoai")
def tn_danh_sach(tat_ca: bool = False, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    q = db.query(NhanSuThueNgoai)
    if not tat_ca:
        q = q.filter(NhanSuThueNgoai.trang_thai == "DANG_HOP_TAC")
    return [_tn_dict(x, db) for x in q.order_by(NhanSuThueNgoai.trang_thai, NhanSuThueNgoai.ho_ten).all()]


@router.post("/thue-ngoai", status_code=status.HTTP_201_CREATED)
def tn_tao(data: ThueNgoaiVao, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ng = NhanSuThueNgoai(nguoi_tao=nd.id)
    for k, v in data.model_dump().items():
        setattr(ng, k, v if k != "ho_so" else (v or {}))
    if not ng.ma:
        n = (db.query(func.count(NhanSuThueNgoai.id)).scalar() or 0) + 1
        ng.ma = f"TN{n:03d}"
    db.add(ng); db.flush()
    ghi_audit(db, nd.id, "TAO", "nhan_su_thue_ngoai", ng.id, moi={"ho_ten": ng.ho_ten, "loai": ng.loai_hop_dong})
    db.commit()
    return _tn_dict(ng, db)


@router.put("/thue-ngoai/{tn_id}")
def tn_sua(tn_id: int, data: ThueNgoaiVao, db: Session = Depends(get_db),
           nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ng = db.get(NhanSuThueNgoai, tn_id)
    if ng is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân sự thuê ngoài")
    cu = {"ho_ten": ng.ho_ten, "don_gia": _f(ng.don_gia), "cam_ket_08": ng.cam_ket_08, "cu_tru": ng.cu_tru}
    for k, v in data.model_dump().items():
        if k == "ho_so":
            if v is not None:
                ng.ho_so = v; _tn_flag(ng, "ho_so")
        elif k == "ma":
            if v:
                ng.ma = v
        else:
            setattr(ng, k, v)
    # các dòng chi trả CHƯA CHI → tính lại theo hồ sơ mới (cam kết, cư trú, hộ KD...)
    for t in db.query(ThanhToanThueNgoai).filter(ThanhToanThueNgoai.thue_ngoai_id == ng.id,
                                                 ThanhToanThueNgoai.trang_thai != "DA_CHI").all():
        try:
            _tn_ap_tinh(db, t, ng)
        except HTTPException:
            pass
    ghi_audit(db, nd.id, "CAP_NHAT", "nhan_su_thue_ngoai", ng.id, cu=cu,
              moi={"ho_ten": ng.ho_ten, "don_gia": _f(ng.don_gia), "cam_ket_08": ng.cam_ket_08, "cu_tru": ng.cu_tru})
    db.commit()
    return _tn_dict(ng, db)


@router.delete("/thue-ngoai/{tn_id}")
def tn_xoa(tn_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC")),
           __: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN", "KTT"))):
    ng = db.get(NhanSuThueNgoai, tn_id)
    if ng is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân sự thuê ngoài")
    da_chi = db.query(func.count(ThanhToanThueNgoai.id)).filter(ThanhToanThueNgoai.thue_ngoai_id == tn_id,
                                                                ThanhToanThueNgoai.trang_thai == "DA_CHI").scalar() or 0
    if da_chi:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Đã có {da_chi} lần chi trả ĐÃ CHI — không xóa được hồ sơ; hãy chuyển trạng thái 'Kết thúc'.")
    ghi_audit(db, nd.id, "XOA", "nhan_su_thue_ngoai", tn_id, cu={"ho_ten": ng.ho_ten})
    db.delete(ng); db.commit()
    return {"ok": True}


@router.post("/thue-ngoai/tinh-thu")
def tn_tinh_thu(data: ThanhToanTnVao, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Xem trước thuế / thực nhận / cảnh báo (không lưu)."""
    ng = db.get(NhanSuThueNgoai, data.thue_ngoai_id)
    if ng is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân sự thuê ngoài")
    t = ThanhToanThueNgoai(thue_ngoai_id=ng.id, ky=data.ky, khoi_luong=data.khoi_luong, don_gia=data.don_gia,
                           khoan_khac=data.khoan_khac, hinh_thuc=data.hinh_thuc, chung_tu_khau_tru=data.chung_tu_khau_tru,
                           bien_ban_nghiem_thu=data.bien_ban_nghiem_thu, so_hoa_don=data.so_hoa_don)
    _tn_ap_tinh(db, t, ng)
    return _tt_dict(t, ng)


@router.get("/thue-ngoai/chi-tra")
def tn_ds_chi_tra(ky: str | None = None, nam: int | None = None, thue_ngoai_id: int | None = None,
                  db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    q = db.query(ThanhToanThueNgoai, NhanSuThueNgoai).join(NhanSuThueNgoai, NhanSuThueNgoai.id == ThanhToanThueNgoai.thue_ngoai_id)
    if ky:
        q = q.filter(ThanhToanThueNgoai.ky == ky)
    elif nam:
        q = q.filter(ThanhToanThueNgoai.ky.like(f"{nam}-%"))
    if thue_ngoai_id:
        q = q.filter(ThanhToanThueNgoai.thue_ngoai_id == thue_ngoai_id)
    rows = q.order_by(ThanhToanThueNgoai.ky.desc(), ThanhToanThueNgoai.ngay.desc(), ThanhToanThueNgoai.id.desc()).limit(2000).all()
    ds = [_tt_dict(t, ng) for t, ng in rows]
    tong = {"so_dong": len(ds), "thu_nhap": sum(x["thu_nhap"] for x in ds), "thue_tncn": sum(x["thue_tncn"] for x in ds),
            "thuc_nhan": sum(x["thuc_nhan"] for x in ds), "canh_bao": sum(1 for x in ds if x["canh_bao"]),
            "cho_duyet": sum(1 for x in ds if x["trang_thai"] == "NHAP"),
            "da_duyet": sum(1 for x in ds if x["trang_thai"] == "DA_DUYET"),
            "da_chi": sum(1 for x in ds if x["trang_thai"] == "DA_CHI")}
    return {"danh_sach": ds, "tong": tong, "tham_so": {k: _f(v) for k, v in _tn_ts(db).items()}}


@router.post("/thue-ngoai/chi-tra", status_code=status.HTTP_201_CREATED)
def tn_tao_chi_tra(data: ThanhToanTnVao, db: Session = Depends(get_db),
                   nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    ng = db.get(NhanSuThueNgoai, data.thue_ngoai_id)
    if ng is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân sự thuê ngoài")
    t = ThanhToanThueNgoai(nguoi_tao=nd.id, ngay=data.ngay or date.today(), trang_thai="NHAP")
    for k, v in data.model_dump().items():
        if k != "ngay":
            setattr(t, k, v)
    _tn_ap_tinh(db, t, ng)
    db.add(t); db.flush()
    ghi_audit(db, nd.id, "TAO", "thanh_toan_thue_ngoai", t.id,
              moi={"ho_ten": ng.ho_ten, "ky": t.ky, "thu_nhap": _f(t.thu_nhap), "thue": _f(t.thue_tncn)})
    db.commit()
    return _tt_dict(t, ng)


@router.put("/thue-ngoai/chi-tra/{tt_id}")
def tn_sua_chi_tra(tt_id: int, data: ThanhToanTnVao, db: Session = Depends(get_db),
                   nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    t = db.get(ThanhToanThueNgoai, tt_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy dòng chi trả")
    if t.trang_thai == "DA_CHI":
        raise HTTPException(status.HTTP_409_CONFLICT, "Dòng đã CHI — không sửa được (xóa bút toán cần Kế toán trưởng)")
    ng = db.get(NhanSuThueNgoai, data.thue_ngoai_id)
    if ng is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy nhân sự thuê ngoài")
    cu = {"thu_nhap": _f(t.thu_nhap), "thue": _f(t.thue_tncn)}
    for k, v in data.model_dump().items():
        if k == "ngay":
            if v:
                t.ngay = v
        else:
            setattr(t, k, v)
    t.trang_thai = "NHAP"    # sửa số → duyệt lại
    _tn_ap_tinh(db, t, ng)
    ghi_audit(db, nd.id, "CAP_NHAT", "thanh_toan_thue_ngoai", t.id, cu=cu,
              moi={"thu_nhap": _f(t.thu_nhap), "thue": _f(t.thue_tncn)})
    db.commit()
    return _tt_dict(t, ng)


@router.delete("/thue-ngoai/chi-tra/{tt_id}")
def tn_xoa_chi_tra(tt_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    t = db.get(ThanhToanThueNgoai, tt_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy dòng chi trả")
    if t.trang_thai == "DA_CHI" and nd.vai_tro.ma not in ("CEO", "ADMIN", "KTT"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Dòng đã CHI — chỉ CEO / Kế toán trưởng được xóa")
    if t.trang_thai == "DA_CHI":
        for bt in db.query(ButToan).filter(ButToan.nguon == "THUE_NGOAI", ButToan.nguon_id == t.id).all():
            db.delete(bt)
    ghi_audit(db, nd.id, "XOA", "thanh_toan_thue_ngoai", tt_id, cu={"thu_nhap": _f(t.thu_nhap), "trang_thai": t.trang_thai})
    db.delete(t); db.commit()
    return {"ok": True}


@router.post("/thue-ngoai/chi-tra/{tt_id}/duyet")
def tn_duyet_chi_tra(tt_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")),
                     __: NguoiDung = Depends(chi_vai_tro("KTT", "CEO"))):
    t = db.get(ThanhToanThueNgoai, tt_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy dòng chi trả")
    if t.trang_thai != "NHAP":
        raise HTTPException(status.HTTP_409_CONFLICT, "Dòng không ở trạng thái chờ duyệt")
    ng = db.get(NhanSuThueNgoai, t.thue_ngoai_id)
    _tn_ap_tinh(db, t, ng)   # chốt số theo tham số hiện hành
    t.trang_thai, t.nguoi_duyet, t.ngay_duyet = "DA_DUYET", nd.id, date.today()
    ghi_audit(db, nd.id, "DUYET", "thanh_toan_thue_ngoai", t.id, moi={"thu_nhap": _f(t.thu_nhap), "thue": _f(t.thue_tncn)})
    db.commit()
    return _tt_dict(t, ng)


@router.post("/thue-ngoai/chi-tra/{tt_id}/chi")
def tn_ghi_chi(tt_id: int, data: TnChiVao, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM")),
               __: NguoiDung = Depends(chi_vai_tro("KTT", "CEO", "ADMIN"))):
    """✔ ĐÃ CHI: chốt dòng + bút toán (Nợ CP / Có 331 tổng thu nhập; Nợ 331 / Có 3335 thuế khấu trừ;
    Nợ 331 / Có 111|112 thực trả)."""
    from ..hach_toan import TK
    t = db.get(ThanhToanThueNgoai, tt_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy dòng chi trả")
    if t.trang_thai != "DA_DUYET":
        raise HTTPException(status.HTTP_409_CONFLICT, "Phải được Kế toán trưởng / CEO DUYỆT trước khi ghi chi")
    ng = db.get(NhanSuThueNgoai, t.thue_ngoai_id)
    if data.hinh_thuc in ("CK", "TM"):
        t.hinh_thuc = data.hinh_thuc
    if data.so_chung_tu:
        t.so_chung_tu = data.so_chung_tu[:60]
    if data.chung_tu_khau_tru:
        t.chung_tu_khau_tru = data.chung_tu_khau_tru[:60]
    p = _tn_ts(db)
    # chặn cứng: chi ≥ ngưỡng bằng tiền mặt → không hợp lệ về thuế TNDN
    if _Dec(str(t.thu_nhap or 0)) >= p["nguong_ck"] and t.hinh_thuc != "CK":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Khoản chi {_tn_vnd(t.thu_nhap)} đ ≥ {_tn_vnd(p['nguong_ck'])} đ phải CHUYỂN KHOẢN "
                            f"(chứng từ thanh toán không dùng tiền mặt) mới được trừ chi phí thuế TNDN.")
    t.canh_bao = [c for c in _tn_canh_bao_ho_so(ng, _Dec(str(t.thu_nhap)), t.hinh_thuc, p, _Dec(str(t.thue_tncn)),
                                                 t.chung_tu_khau_tru, bool(t.bien_ban_nghiem_thu), t.so_hoa_don)]
    _tn_flag(t, "canh_bao")
    t.trang_thai, t.ngay_chi = "DA_CHI", data.ngay_chi or date.today()
    tkcp = ng.tk_chi_phi or TK["CP_LUONG"]
    dg = f"Thuê ngoài {ng.ho_ten} kỳ {t.ky}"[:200]
    bts = [ButToan(tk_no=tkcp, tk_co=TK["PHAI_TRA"], so_tien=t.thu_nhap, ngay=t.ngay_chi, nguon="THUE_NGOAI", nguon_id=t.id, dien_giai=dg)]
    if t.thue_tncn and t.thue_tncn > 0:
        bts.append(ButToan(tk_no=TK["PHAI_TRA"], tk_co=TK["THUE_TNCN"], so_tien=t.thue_tncn, ngay=t.ngay_chi,
                           nguon="THUE_NGOAI", nguon_id=t.id, dien_giai=("Khấu trừ TNCN " + dg)[:200]))
    bts.append(ButToan(tk_no=TK["PHAI_TRA"], tk_co=TK["TIEN_NH"] if t.hinh_thuc == "CK" else TK["TIEN_MAT"], so_tien=t.thuc_nhan,
                       ngay=t.ngay_chi, nguon="THUE_NGOAI", nguon_id=t.id, dien_giai=("Chi trả " + dg)[:200]))
    for bt in bts:
        db.add(bt)
    ghi_audit(db, nd.id, "GHI_CHI", "thanh_toan_thue_ngoai", t.id,
              moi={"thuc_nhan": _f(t.thuc_nhan), "hinh_thuc": t.hinh_thuc, "so_chung_tu": t.so_chung_tu})
    db.commit()
    return _tt_dict(t, ng)


@router.get("/thue-ngoai/tong-hop")
def tn_tong_hop(nam: int | None = None, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Tổng hợp theo tháng (cho tờ khai 05/KK-TNCN) + theo cá nhân (phụ lục 05-2/BK-QTT-TNCN cuối năm)."""
    nam = nam or date.today().year
    rows = db.query(ThanhToanThueNgoai, NhanSuThueNgoai).join(NhanSuThueNgoai, NhanSuThueNgoai.id == ThanhToanThueNgoai.thue_ngoai_id) \
        .filter(ThanhToanThueNgoai.ky.like(f"{nam}-%")).all()
    thang, ca_nhan = {}, {}
    for t, ng in rows:
        m = thang.setdefault(t.ky, {"ky": t.ky, "so_nguoi": set(), "so_lan": 0, "thu_nhap": 0.0, "thue": 0.0, "thuc_nhan": 0.0,
                                    "khau_tru": 0.0, "khong_khau_tru": 0.0, "da_chi": 0, "chua_chi": 0})
        m["so_nguoi"].add(ng.id); m["so_lan"] += 1
        m["thu_nhap"] += _f(t.thu_nhap); m["thue"] += _f(t.thue_tncn); m["thuc_nhan"] += _f(t.thuc_nhan)
        if _f(t.thue_tncn) > 0:
            m["khau_tru"] += _f(t.thu_nhap)
        else:
            m["khong_khau_tru"] += _f(t.thu_nhap)
        if t.trang_thai == "DA_CHI":
            m["da_chi"] += 1
        else:
            m["chua_chi"] += 1
        c = ca_nhan.setdefault(ng.id, {"id": ng.id, "ma": ng.ma, "ho_ten": ng.ho_ten, "ma_so_thue": ng.ma_so_thue, "cccd": ng.cccd,
                                       "cu_tru": bool(ng.cu_tru), "loai": TN_LOAI.get(ng.loai_hop_dong, ng.loai_hop_dong),
                                       "cam_ket_08": bool(ng.cam_ket_08), "so_lan": 0, "thu_nhap": 0.0, "thue": 0.0,
                                       "thuc_nhan": 0.0, "chung_tu_kt": 0, "thieu_chung_tu": 0})
        c["so_lan"] += 1; c["thu_nhap"] += _f(t.thu_nhap); c["thue"] += _f(t.thue_tncn); c["thuc_nhan"] += _f(t.thuc_nhan)
        if _f(t.thue_tncn) > 0:
            if (t.chung_tu_khau_tru or "").strip():
                c["chung_tu_kt"] += 1
            else:
                c["thieu_chung_tu"] += 1
    p = _tn_ts(db)
    nguong_nam = _f(p["gt_ban_than"] * 12)
    for c in ca_nhan.values():
        c["vuot_cam_ket"] = bool(c["cam_ket_08"] and c["thu_nhap"] > nguong_nam)
    out_thang = []
    for k in sorted(thang):
        m = thang[k]; m["so_nguoi"] = len(m["so_nguoi"]); out_thang.append(m)
    return {"nam": nam, "theo_thang": out_thang,
            "theo_ca_nhan": sorted(ca_nhan.values(), key=lambda x: -x["thu_nhap"]),
            "tong": {"thu_nhap": sum(m["thu_nhap"] for m in out_thang), "thue": sum(m["thue"] for m in out_thang),
                     "thuc_nhan": sum(m["thuc_nhan"] for m in out_thang), "so_nguoi": len(ca_nhan)},
            "nguong_cam_ket_nam": nguong_nam, "tham_so": {k: _f(v) for k, v in p.items()}}
