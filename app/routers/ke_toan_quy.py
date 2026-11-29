"""
KẾ TOÁN — Quản lý tiền mặt (quỹ/sổ quỹ) + Phiếu thu/chi có DUYỆT NHIỀU CẤP,
tự hạch toán kép vào sổ cái, cấn trừ công nợ, và TRUY VẾT theo MÃ HÀNG BÁN.

Luồng phiếu: NHAP -> CHO_DUYET -> DA_DUYET (theo hạn mức loại 'thu_chi') / TU_CHOI / HUY.
Chỉ phiếu ĐÃ DUYỆT mới: chuyển tiền quỹ + sinh bút toán + cấn trừ công nợ.
"""
from decimal import Decimal
from datetime import date, timedelta
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from ..database import get_db
from ..rbac import yeu_cau, kiem_han_muc, chi_vai_tro
from ..audit import ghi_audit
from ..deps import nhan_vien_id_cua
from ..models import (NguoiDung, TaiKhoanQuy, PhieuThuChi, ButToan, CongNo,
                      DonHang, DonMua, KhachHang, NhaCungCap, HoaDon)
from ..schemas import QuyVao, PhieuVao, DuyetPhieuVao, HoaDonVao, DatCocVao, DoanNhomVao
from ..hach_toan import hach_toan_hoa_don_ban, hach_toan_hoa_don_mua

router = APIRouter(prefix="/ke-toan", tags=["ke_toan_quy"])
MODULE = "ke_toan"
LOAI_DUYET = "thu_chi"

# Tên một số tài khoản để hiển thị cân đối phát sinh
TEN_TK = {
    "111": "Tiền mặt", "112": "Tiền gửi ngân hàng", "131": "Phải thu khách hàng",
    "331": "Phải trả người bán", "333": "Thuế phải nộp", "3331": "Thuế GTGT đầu ra",
    "511": "Doanh thu bán hàng", "632": "Giá vốn hàng bán", "642": "Chi phí QLDN",
    "627": "Chi phí sản xuất chung", "641": "Chi phí bán hàng", "711": "Thu nhập khác",
    "334": "Phải trả người lao động",
}


def _f(x):
    return float(x or 0)


# ---------- helpers ----------
def _quy_dict(q: TaiKhoanQuy):
    return {"id": q.id, "ma": q.ma, "ten": q.ten, "loai": q.loai, "so_tk": q.so_tk,
            "tk_ke_toan": q.tk_ke_toan, "so_du_dau": _f(q.so_du_dau), "so_du": _f(q.so_du)}


def _ten_doi_tac(db, p: PhieuThuChi):
    if p.khach_hang_id:
        kh = db.get(KhachHang, p.khach_hang_id)
        return kh.ten if kh else f"KH #{p.khach_hang_id}"
    if p.nha_cung_cap_id:
        nc = db.get(NhaCungCap, p.nha_cung_cap_id)
        return nc.ten if nc else f"NCC #{p.nha_cung_cap_id}"
    return None


def _ma_ban(db, don_hang_id):
    if not don_hang_id:
        return None
    dh = db.get(DonHang, don_hang_id)
    return (dh.so or f"DH-{dh.id}") if dh else None


def _ma_cua_phieu(db, p: PhieuThuChi):
    """Mã hàng bán của phiếu: đơn bán gắn trên phiếu → công nợ (PO / hóa đơn / nhập ngoài) → lệnh chi ngân hàng."""
    m = _ma_ban(db, p.don_hang_id)
    if m:
        return m
    from ..models import CongNo as _CNm, DonMua as _DMm, HoaDon as _HDm, LenhChiBank as _LCm

    def _ma_po(dm_id):
        dm = db.get(_DMm, dm_id) if dm_id else None
        if dm is None:
            return None
        return _ma_ban(db, dm.don_hang_id) or ((dm.ma_ban or "").strip() or None)

    def _ma_cn(cn_id):
        cn = db.get(_CNm, cn_id) if cn_id else None
        if cn is None:
            return None
        if cn.don_hang_id:
            return _ma_ban(db, cn.don_hang_id)
        if cn.don_mua_id:
            return _ma_po(cn.don_mua_id)
        if cn.hoa_don_id:
            hd = db.get(_HDm, cn.hoa_don_id)
            if hd is not None and hd.don_hang_id:
                return _ma_ban(db, hd.don_hang_id)
        return (cn.ma_ban_ngoai or "").strip() or None

    m = _ma_cn(p.cong_no_id)
    if m:
        return m
    lcb = db.get(_LCm, p.lenh_chi_id) if getattr(p, "lenh_chi_id", None) else None
    if lcb is not None:
        return _ma_po(lcb.don_mua_id) or _ma_cn(getattr(lcb, "cong_no_id", None))
    return None


def _phieu_dict(db, p: PhieuThuChi):
    q = db.get(TaiKhoanQuy, p.quy_id)
    return {"id": p.id, "so": p.so, "loai": p.loai, "ngay": str(p.ngay) if p.ngay else None,
            "quy_id": p.quy_id, "ten_quy": q.ten if q else None,
            "doi_tac_loai": p.doi_tac_loai, "ten_doi_tac": _ten_doi_tac(db, p),
            "khach_hang_id": p.khach_hang_id, "nha_cung_cap_id": p.nha_cung_cap_id,
            "so_tien": _f(p.so_tien), "dien_giai": p.dien_giai,
            "don_hang_id": p.don_hang_id, "ma_ban": _ma_ban(db, p.don_hang_id),
            "cong_no_id": p.cong_no_id, "tk_doi_ung": p.tk_doi_ung,
            "trang_thai": p.trang_thai, "but_toan_id": p.but_toan_id, "ghi_chu": p.ghi_chu,
            "la_tam_ung": bool(p.la_tam_ung), "da_can_tru": _f(p.da_can_tru),
            "con_lai_tam_ung": _f(p.so_tien) - _f(p.da_can_tru) if p.la_tam_ung else 0,
            # 💵 phiếu chi tạm ứng / cọc NCC đang đi cửa Duyệt chi Ngân Hàng → giao diện ẩn nút Duyệt tay
            "lenh_tam_ung": _tt_lenh_tam_ung(db, p)}


def _snapshot_so_quy(db, su_kien: str):
    """Ghi thêm số dư các quỹ tại thời điểm biến động vào MỘT file lũy kế
    So_quy_bien_dong.csv (Kho tệp dùng chung, nhóm "Sổ quỹ — CEO snapshot").
    Thời điểm là một cột; khối dòng mới nhất nằm TRÊN CÙNG. Lỗi snapshot không
    được làm hỏng nghiệp vụ chính."""
    try:
        from ..models import TepDinhKem
        from .. import luu_tru
        from ..nhac_viec_service import gio_hien_tai
        luc = gio_hien_tai()
        TEN = "So_quy_bien_dong.csv"
        HEADER = "\ufeffThời điểm,Sự kiện,Mã quỹ,Tên quỹ,Loại,Số dư đầu kỳ,Số dư tại thời điểm"

        def _c(v):
            return '"' + str(v if v is not None else "").replace('"', '""') + '"'

        ts = luc.strftime("%Y-%m-%d %H:%M:%S")
        moi = []
        tong = 0.0
        for q in db.query(TaiKhoanQuy).order_by(TaiKhoanQuy.id).all():
            tong += _f(q.so_du)
            moi.append(",".join([ts, _c(su_kien), _c(q.ma), _c(q.ten), _c(q.loai),
                                 str(_f(q.so_du_dau)), str(_f(q.so_du))]))
        moi.append(",".join([ts, _c(su_kien), "TONG", _c("TỔNG TẤT CẢ QUỸ"), "", "", str(tong)]))

        cu = []
        t_cu = db.query(TepDinhKem).filter_by(doi_tuong="SO_QUY", ten_file=TEN).first()
        if t_cu is not None:
            try:
                lines = luu_tru.doc(t_cu.duong_dan).decode("utf-8").splitlines()
                cu = [l for l in lines[1:] if l.strip()][:20000]   # giữ tối đa 20.000 dòng gần nhất
            except Exception:
                cu = []
            luu_tru.xoa(t_cu.duong_dan)
            db.delete(t_cu)
            db.flush()
        data = "\n".join([HEADER] + moi + cu).encode("utf-8")
        ref = luu_tru.luu(data, "so_quy", "bien_dong", TEN, "text/csv")
        t = TepDinhKem(doi_tuong="SO_QUY", doi_tuong_id=0, loai=(su_kien or "SNAPSHOT")[:20],
                       ten_file=TEN, duong_dan=ref, kich_thuoc=len(data), content_type="text/csv")
        db.add(t)
        return t
    except Exception:
        return None


# ---------- QUỸ TIỀN ----------
@router.get("/quy")
def ds_quy(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    return [_quy_dict(q) for q in db.query(TaiKhoanQuy).order_by(TaiKhoanQuy.id).all()]


@router.post("/quy", status_code=201)
def tao_quy(data: QuyVao, db: Session = Depends(get_db),
            nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    if data.ma:
        # Người dùng tự nhập mã → mã trùng là lỗi thật.
        ma = data.ma
        if db.query(TaiKhoanQuy).filter_by(ma=ma).first():
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Mã quỹ đã tồn tại")
    else:
        # Tự sinh mã theo ngày; nếu đã có quỹ tạo trong cùng ngày thì thêm hậu tố
        # -2, -3… để không bao giờ trùng (trước đây tạo quỹ thứ 2 cùng ngày bị lỗi).
        base = "Q" + date.today().strftime("%y%m%d")
        ma = base
        seq = 1
        while db.query(TaiKhoanQuy).filter_by(ma=ma).first():
            seq += 1
            ma = f"{base}-{seq}"
    q = TaiKhoanQuy(ma=ma, ten=data.ten, loai=data.loai, so_tk=data.so_tk,
                    tk_ke_toan=data.tk_ke_toan, so_du_dau=data.so_du_dau, so_du=data.so_du_dau)
    db.add(q); db.flush()
    ghi_audit(db, nd.id, "TAO", "tai_khoan_quy", q.id, moi={"ma": ma})
    _snapshot_so_quy(db, "TAO QUY " + ma)
    db.commit(); db.refresh(q)
    return _quy_dict(q)


@router.put("/quy/{quy_id}")
def sua_quy(quy_id: int, data: QuyVao, db: Session = Depends(get_db),
            nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN", "KTT"))):
    """Sửa quỹ: tên, loại, số TK, TK kế toán, số dư đầu — số dư hiện tại tự điều
    chỉnh theo chênh lệch số dư đầu (các phiếu đã duyệt giữ nguyên)."""
    q = db.get(TaiKhoanQuy, quy_id)
    if q is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy quỹ")
    if data.loai not in ("TIEN_MAT", "NGAN_HANG"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Loại phải là TIEN_MAT hoặc NGAN_HANG")
    if not (data.ten or "").strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập tên quỹ")
    cu = {"ten": q.ten, "loai": q.loai, "so_tk": q.so_tk,
          "so_du_dau": _f(q.so_du_dau), "so_du": _f(q.so_du)}
    delta = Decimal(data.so_du_dau or 0) - Decimal(q.so_du_dau or 0)
    q.ten = data.ten.strip()[:120]
    q.loai = data.loai
    q.so_tk = (data.so_tk or "").strip()[:40] or None
    q.tk_ke_toan = data.tk_ke_toan or ("112" if data.loai == "NGAN_HANG" else "111")
    q.so_du_dau = Decimal(data.so_du_dau or 0)
    q.so_du = Decimal(q.so_du or 0) + delta
    ghi_audit(db, nd.id, "SUA", "tai_khoan_quy", q.id, cu=cu,
              moi={"ten": q.ten, "loai": q.loai, "so_tk": q.so_tk,
                   "so_du_dau": _f(q.so_du_dau), "so_du": _f(q.so_du)})
    _snapshot_so_quy(db, "SUA QUY " + (q.ma or ""))
    db.commit(); db.refresh(q)
    return _quy_dict(q)


@router.post("/so-quy-snapshot")
def chup_so_quy(db: Session = Depends(get_db),
                nd: NguoiDung = Depends(yeu_cau(MODULE, "XEM"))):
    """CEO bấm chụp thủ công một bản snapshot sổ quỹ ngay bây giờ."""
    t = _snapshot_so_quy(db, "THU CONG")
    if t is None:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Không chụp được snapshot")
    ghi_audit(db, nd.id, "SNAPSHOT", "so_quy", 0, moi={"tep": t.ten_file})
    db.commit()
    return {"ok": True, "tep": t.ten_file}


@router.get("/quy/{quy_id}/so-quy")
def so_quy(quy_id: int, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Sổ quỹ: số dư đầu + các phiếu ĐÃ DUYỆT (thu +, chi −) với số dư lũy kế."""
    q = db.get(TaiKhoanQuy, quy_id)
    if q is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy quỹ")
    ps = (db.query(PhieuThuChi)
          .filter(PhieuThuChi.quy_id == quy_id, PhieuThuChi.trang_thai == "DA_DUYET")
          .order_by(PhieuThuChi.ngay, PhieuThuChi.id).all())
    dong = []
    sd = Decimal(q.so_du_dau or 0)
    for p in ps:
        delta = Decimal(p.so_tien) if p.loai == "THU" else -Decimal(p.so_tien)
        sd += delta
        dong.append({"id": p.id, "so": p.so, "ngay": str(p.ngay), "loai": p.loai,
                     "dien_giai": p.dien_giai or "", "ten_doi_tac": _ten_doi_tac(db, p),
                     "ma_ban": _ma_ban(db, p.don_hang_id),
                     "thu": _f(p.so_tien) if p.loai == "THU" else 0,
                     "chi": _f(p.so_tien) if p.loai == "CHI" else 0,
                     "so_du": _f(sd)})
    return {"quy": _quy_dict(q), "so_du_dau": _f(q.so_du_dau), "so_du_cuoi": _f(sd), "dong": dong}


# ---------- CÔNG NỢ ĐANG MỞ (để cấn trừ khi lập phiếu) ----------
@router.get("/cong-no-mo")
def cong_no_mo(loai: str | None = None, db: Session = Depends(get_db),
               _=Depends(yeu_cau(MODULE, "XEM"))):
    """Danh sách công nợ CHƯA tất toán, kèm tên đối tác — dùng cho ô cấn trừ phiếu.
    loai = PHAI_THU (nợ khách hàng) | PHAI_TRA (nợ nhà cung cấp)."""
    q = db.query(CongNo).filter(CongNo.so_tien > CongNo.da_thanh_toan)
    if loai:
        q = q.filter(CongNo.loai == loai)
    today = date.today()
    out = []
    for cn in q.order_by(CongNo.han, CongNo.id).all():
        con = float(cn.so_tien) - float(cn.da_thanh_toan)
        if cn.loai == "PHAI_THU":
            kh = db.get(KhachHang, cn.khach_hang_id) if cn.khach_hang_id else None
            ten, dtl, dtid = (kh.ten if kh else "Khách lẻ"), "KH", cn.khach_hang_id
        else:
            nc = db.get(NhaCungCap, cn.nha_cung_cap_id) if cn.nha_cung_cap_id else None
            ten, dtl, dtid = (nc.ten if nc else "NCC"), "NCC", cn.nha_cung_cap_id
        out.append({"id": cn.id, "loai": cn.loai, "doi_tac_loai": dtl, "doi_tac_id": dtid,
                    "ten_doi_tac": ten, "so_tien": _f(cn.so_tien),
                    "da_thanh_toan": _f(cn.da_thanh_toan), "con_lai": con,
                    "han": str(cn.han) if cn.han else None,
                    "qua_han": bool(cn.han and cn.han < today and con > 0)})
    return out


# ---------- PHIẾU THU / CHI ----------
@router.get("/phieu")
def ds_phieu(trang_thai: str | None = None, loai: str | None = None,
             don_hang_id: int | None = None, db: Session = Depends(get_db),
             _=Depends(yeu_cau(MODULE, "XEM"))):
    q = db.query(PhieuThuChi)
    if trang_thai:
        q = q.filter(PhieuThuChi.trang_thai == trang_thai)
    if loai:
        q = q.filter(PhieuThuChi.loai == loai)
    if don_hang_id:
        q = q.filter(PhieuThuChi.don_hang_id == don_hang_id)
    return [_phieu_dict(db, p) for p in q.order_by(PhieuThuChi.id.desc()).all()]


@router.post("/phieu", status_code=201)
def tao_phieu(data: PhieuVao, db: Session = Depends(get_db),
              nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    if data.loai not in ("THU", "CHI"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Loại phiếu phải là THU hoặc CHI")
    quy = db.get(TaiKhoanQuy, data.quy_id)
    if quy is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy quỹ")
    # kiểm tra cấn trừ công nợ (đúng loại + không vượt số còn lại)
    kh_id, ncc_id = data.khach_hang_id, data.nha_cung_cap_id
    # TỰ LIÊN KẾT: phiếu THU gắn mã hàng bán mà chưa chọn khách → lấy khách của đơn hàng
    if data.loai == "THU" and not kh_id and data.don_hang_id and not data.la_tam_ung:
        _dh0 = db.get(DonHang, data.don_hang_id)
        if _dh0 is not None:
            kh_id = _dh0.khach_hang_id
    if data.la_tam_ung:
        # TẠM ỨNG / TRẢ TRƯỚC: chưa có hóa đơn → bắt buộc gắn mã hàng bán, không cấn trừ công nợ
        if not data.don_hang_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Khoản tạm ứng/trả trước phải gắn mã hàng bán (đơn hàng).")
        dh = db.get(DonHang, data.don_hang_id)
        if data.loai == "THU":
            kh_id = kh_id or (dh.khach_hang_id if dh else None)
            if not kh_id:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tạm ứng thu cần khách hàng (theo đơn hàng).")
        else:
            if not ncc_id:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Trả trước cần nhà cung cấp.")
        data.cong_no_id = None
    if data.cong_no_id:
        cn = db.get(CongNo, data.cong_no_id)
        if cn is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy công nợ")
        if data.loai == "THU" and cn.loai != "PHAI_THU":
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Phiếu THU chỉ cấn trừ công nợ PHẢI THU (của khách hàng).")
        if data.loai == "CHI" and cn.loai != "PHAI_TRA":
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Phiếu CHI chỉ cấn trừ công nợ PHẢI TRẢ (cho nhà cung cấp).")
        con_lai = Decimal(cn.so_tien) - Decimal(cn.da_thanh_toan)
        if con_lai <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Khoản công nợ này đã tất toán.")
        if data.so_tien > con_lai:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"Vượt số công nợ còn lại ({con_lai:.0f})")
        # tự gán đối tác theo công nợ để hồ sơ phiếu khớp đối tác
        kh_id = kh_id or cn.khach_hang_id
        ncc_id = ncc_id or cn.nha_cung_cap_id
    doi_tac = data.doi_tac_loai or ("KH" if kh_id else ("NCC" if ncc_id else "KHAC"))
    p = PhieuThuChi(loai=data.loai, quy_id=data.quy_id, ngay=data.ngay or date.today(),
                    doi_tac_loai=doi_tac, khach_hang_id=kh_id,
                    nha_cung_cap_id=ncc_id, so_tien=data.so_tien,
                    dien_giai=data.dien_giai, don_hang_id=data.don_hang_id,
                    cong_no_id=data.cong_no_id, tk_doi_ung=data.tk_doi_ung,
                    trang_thai="CHO_DUYET" if data.trinh_luon else "NHAP",
                    nguoi_tao=nhan_vien_id_cua(db, nd.id), ghi_chu=data.ghi_chu,
                    la_tam_ung=bool(data.la_tam_ung))
    db.add(p); db.flush()
    p.so = f"{'PT' if p.loai == 'THU' else 'PC'}-{date.today():%Y%m%d}-{p.id}"
    _day_tam_ung_sang_duyet_chi(db, p, nd.id)
    ghi_audit(db, nd.id, "TAO", "phieu_thu_chi", p.id, moi={"so": p.so, "so_tien": _f(p.so_tien)})
    db.commit(); db.refresh(p)
    return _phieu_dict(db, p)


def _tt_lenh_tam_ung(db, p):
    if not (p.loai == "CHI" and (p.la_tam_ung or p.cong_no_id) and p.trang_thai in ("CHO_DUYET", "NHAP")):
        return None
    l = _lenh_tam_ung_cua_phieu(db, p)
    return {"id": l.id, "trang_thai": l.trang_thai} if l is not None else None


def _lenh_tam_ung_cua_phieu(db, p):
    from ..models import LenhChiBank
    return (db.query(LenhChiBank).filter(LenhChiBank.phieu_id == p.id)
            .order_by(LenhChiBank.id.desc()).first())


def _day_tam_ung_sang_duyet_chi(db, p: PhieuThuChi, nd_id) -> None:
    """💵 Phiếu CHI TẠM ỨNG / CỌC cho NCC (không gắn PO) đang CHỜ DUYỆT → sinh LỆNH CHI ở Duyệt chi Ngân Hàng:
    mọi khoản tiền ra cho NCC duyệt cùng MỘT CỬA; ✔ Đã chi ở đó thì phiếu tự ghi sổ."""
    from ..models import LenhChiBank
    from ..nhac_viec_service import gio_hien_tai
    if p.loai != "CHI" or p.trang_thai != "CHO_DUYET" or getattr(p, "lenh_chi_id", None):
        return
    la_tam_ung = bool(p.la_tam_ung and p.nha_cung_cap_id)
    cn_tra = None
    if p.cong_no_id and not la_tam_ung:            # phiếu chi CẤN CÔNG NỢ NCC (lập tay / đối chiếu sao kê)
        _c = db.get(CongNo, p.cong_no_id)
        cn_tra = _c if (_c is not None and _c.loai == "PHAI_TRA") else None
    if not la_tam_ung and cn_tra is None:
        return
    lcb = _lenh_tam_ung_cua_phieu(db, p)
    if lcb is not None and lcb.trang_thai in ("CHO_DUYET", "DA_DUYET", "DA_CHI"):
        return
    lcb = LenhChiBank(phieu_id=p.id, cong_no_id=(cn_tra.id if cn_tra is not None else None),
                      so_tien=p.so_tien, de_nghi_luc=gio_hien_tai(), nguoi_tao=nd_id,
                      ghi_chu=(("Tạm ứng / cọc NCC — " if la_tam_ung else "Trả công nợ (phiếu chi kế toán) — ")
                               + (p.dien_giai or p.so or ""))[:200])
    db.add(lcb); db.flush()
    p.lenh_chi_id = lcb.id


def _canh_bao_quy_am(db, quy_id):
    q = db.get(TaiKhoanQuy, quy_id) if quy_id else None
    if q is not None and Decimal(q.so_du or 0) < 0:
        return (f"⚠ QUỸ ÂM: '{q.ten}' còn {float(q.so_du):,.0f}đ trên sổ — tiền đã chi thật nên vẫn ghi; "
                "quỹ âm nghĩa là THIẾU GHI THU hoặc số dư đầu kỳ chưa đúng, cần bổ sung.")
    return None


def _tu_ghi_so_theo_lenh(db, p: PhieuThuChi, lcb, nd_id=None) -> None:
    """Phiếu chi của LỆNH CHI ĐÃ DUYỆT: thẩm quyền đã có ở bước Duyệt chi Ngân Hàng, tiền đã ra thật,
    công nợ đã trừ lúc ✔ Đã chi → ghi sổ quỹ + bút toán NGAY, không chờ duyệt lần hai."""
    bt = _hach_toan_phieu(db, p, cho_am_quy=True)
    p.trang_thai = "DA_DUYET"
    p.ngay_duyet = date.today()
    nguoi = getattr(lcb, "nguoi_duyet", None)
    p.nguoi_duyet = nhan_vien_id_cua(db, nguoi) if nguoi else None
    ten = None
    if nguoi:
        u = db.get(NguoiDung, nguoi)
        ten = (getattr(u, "ho_ten", None) or getattr(u, "email", None)) if u else None
    p.ghi_chu = ((p.ghi_chu + " | ") if p.ghi_chu else "") + (
        f"Tự ghi sổ theo lệnh chi #{lcb.id} đã duyệt" + (f" bởi {ten}" if ten else "")
        + (f" lúc {lcb.duyet_luc:%d/%m/%Y %H:%M}" if getattr(lcb, "duyet_luc", None) else ""))
    ghi_audit(db, nd_id, "TU_GHI_SO", "phieu_thu_chi", p.id,
              moi={"lenh_chi_id": lcb.id, "but_toan": bt.id, "so_tien": _f(p.so_tien)})


@router.post("/phieu/{pid}/trinh")
def trinh_phieu(pid: int, db: Session = Depends(get_db),
                nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    p = db.get(PhieuThuChi, pid)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu")
    if p.trang_thai != "NHAP":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ trình được phiếu ở trạng thái NHÁP")
    p.trang_thai = "CHO_DUYET"
    _day_tam_ung_sang_duyet_chi(db, p, nd.id)
    ghi_audit(db, nd.id, "TRINH", "phieu_thu_chi", p.id)
    db.commit(); db.refresh(p)
    return _phieu_dict(db, p)


def _hach_toan_phieu(db, p: PhieuThuChi, cho_am_quy: bool = False):
    """cho_am_quy=True: phiếu sinh từ LỆNH CHI ĐÃ DUYỆT (ngân hàng đã chi thật) — vẫn ghi sổ khi số dư quỹ
    trên sổ không đủ; quỹ âm = thiếu ghi thu / số dư đầu kỳ, được CẢNH BÁO chứ không che đi bằng cách chặn."""
    quy = db.query(TaiKhoanQuy).filter_by(id=p.quy_id).with_for_update().first()
    # ✅ KIỂM LẠI TẠI THỜI ĐIỂM DUYỆT (khóa hàng chống race / chống cấn vượt):
    if p.cong_no_id:
        cn0k = db.query(CongNo).filter_by(id=p.cong_no_id).with_for_update().first()
        if cn0k is not None:
            con_lai0 = Decimal(cn0k.so_tien or 0) - Decimal(cn0k.da_thanh_toan or 0)
            if Decimal(p.so_tien) > con_lai0:
                raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                    f"Phiếu {p.so or p.id}: số tiền vượt phần còn lại hiện tại của công nợ "
                                    f"({float(con_lai0):,.0f}đ) — khoản này có thể đã được thu/chi ở phiếu/lệnh khác")
    if p.loai == "CHI" and Decimal(quy.so_du or 0) < Decimal(p.so_tien) and not cho_am_quy:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Số dư quỹ '{quy.ten}' ({float(quy.so_du or 0):,.0f}đ) không đủ chi "
                            f"{float(p.so_tien):,.0f}đ — nạp/điều chuyển quỹ trước khi duyệt")
    if p.tk_doi_ung:
        tk_du = p.tk_doi_ung
    elif p.la_tam_ung:
        tk_du = "131" if p.loai == "THU" else "331"   # KH trả trước / trả trước NCC
    elif p.cong_no_id:
        cn0 = db.get(CongNo, p.cong_no_id)
        tk_du = "131" if (cn0 and cn0.loai == "PHAI_THU") else "331"
    elif p.loai == "THU":
        tk_du = "131" if p.khach_hang_id else "711"
    else:
        tk_du = "331" if p.nha_cung_cap_id else "642"
    if p.loai == "THU":
        tk_no, tk_co = quy.tk_ke_toan, tk_du
        quy.so_du = Decimal(quy.so_du) + Decimal(p.so_tien)
    else:
        tk_no, tk_co = tk_du, quy.tk_ke_toan
        quy.so_du = Decimal(quy.so_du) - Decimal(p.so_tien)
    bt = ButToan(ngay=p.ngay, tk_no=tk_no, tk_co=tk_co, so_tien=p.so_tien,
                 dien_giai=p.dien_giai or (("Thu" if p.loai == "THU" else "Chi") + f" {p.so}"),
                 don_hang_id=p.don_hang_id, quy_id=quy.id, nguon="PHIEU", nguon_id=p.id)
    db.add(bt); db.flush()
    p.but_toan_id = bt.id
    # cấn trừ công nợ
    if p.cong_no_id:
        cn = db.get(CongNo, p.cong_no_id)
        if cn is not None:
            cn.da_thanh_toan = Decimal(cn.da_thanh_toan) + Decimal(p.so_tien)
            du = Decimal(cn.da_thanh_toan) >= Decimal(cn.so_tien)
            if cn.loai == "PHAI_THU":
                cn.trang_thai = "THU_DU" if du else "THU_MOT_PHAN"
            else:
                cn.trang_thai = "DA_TRA" if du else "TRA_MOT_PHAN"
                # PO gắn khoản này trả đủ THẬT → tất toán, PO vào Kiểm soát
                if du and getattr(cn, "don_mua_id", None):
                    from ..models import DonMua as _DM
                    dmx = db.get(_DM, cn.don_mua_id)
                    if dmx is not None:
                        dmx.tt_du = True
                        if not dmx.ngay_tt_du:
                            dmx.ngay_tt_du = date.today()
    return bt


@router.post("/phieu/{pid}/duyet")
def duyet_phieu(pid: int, data: DuyetPhieuVao = DuyetPhieuVao(),
                db: Session = Depends(get_db),
                nd: NguoiDung = Depends(yeu_cau(MODULE, "DUYET"))):
    p = db.query(PhieuThuChi).filter_by(id=pid).with_for_update().first()
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu")
    if p.trang_thai not in ("CHO_DUYET", "NHAP"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Phiếu không ở trạng thái chờ duyệt")
    _ltu = _lenh_tam_ung_cua_phieu(db, p)
    if _ltu is not None and _ltu.trang_thai in ("CHO_DUYET", "DA_DUYET"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Phiếu chi cho NCC (tạm ứng / cọc / trả công nợ) duyệt ở «Nhà cung cấp → Duyệt chi Ngân Hàng» (một cửa duyệt chi): "
                            "duyệt lệnh ở đó, ngân hàng chi xong bấm ✔ Đã chi thì phiếu tự ghi sổ.")
    # DUYỆT THEO HẠN MỨC NHIỀU CẤP (bảng han_muc_duyet, loại 'thu_chi')
    kiem_han_muc(db, nd, LOAI_DUYET, Decimal(p.so_tien))
    bt = _hach_toan_phieu(db, p, cho_am_quy=bool(getattr(p, "lenh_chi_id", None)))
    p.trang_thai = "DA_DUYET"
    p.nguoi_duyet = nhan_vien_id_cua(db, nd.id)
    p.ngay_duyet = date.today()
    if data.ghi_chu:
        p.ghi_chu = (p.ghi_chu or "") + f" | Duyệt: {data.ghi_chu}"
    ghi_audit(db, nd.id, "DUYET", "phieu_thu_chi", p.id,
              moi={"but_toan": bt.id, "tk_no": bt.tk_no, "tk_co": bt.tk_co})
    _snapshot_so_quy(db, "DUYET " + (p.so or f"PC-{p.id}"))
    from ..fin_snapshot import snapshot_financial
    snapshot_financial(db, "DUYET " + (p.so or f"PC-{p.id}"))
    db.commit(); db.refresh(p)
    return _phieu_dict(db, p)


def _la_so_tam(so, ma_don, hd_id=None) -> bool:
    """Số hóa đơn bán đang là SỐ TẠM: trống · = mã đơn · dạng HD-<id> / DH-<id>."""
    import re as _re_st
    s = (so or "").strip().lower()
    return (not s) or s == (ma_don or "").strip().lower() or bool(_re_st.fullmatch(r"(hd|dh)-\d+", s))


def _don_bo_qua(db) -> dict:
    """Đơn được CEO / ADMIN / KTT cho BỎ QUA cảnh báo thiếu hóa đơn (mig 124): {don_hang_id: (lý do, lúc)}."""
    from sqlalchemy import text as _sqlb
    try:
        return {i: (ld, str(luc)[:10] if luc else None) for (i, ld, luc) in
                db.execute(_sqlb("SELECT don_hang_id, ly_do, tao_luc FROM don_bo_qua_hoa_don")).all()}
    except Exception:
        db.rollback()
        return {}


def _don_chua_hoa_don(db, chi_bo_qua: bool = False) -> list[dict]:
    """Đơn bán đã ở trạng thái ĐÃ XUẤT HÓA ĐƠN / HOÀN THÀNH mà CHƯA có hóa đơn bán nào bên Kế toán → doanh thu chưa được
    ghi nhận. Kèm lý do: đơn chưa có giá trị · đã có công nợ nhưng chưa có hóa đơn · chưa sinh gì.
    Mặc định LOẠI các đơn đã được cho bỏ qua; chi_bo_qua=True → chỉ trả các đơn đang bỏ qua (để xem / khôi phục)."""
    bo_qua = _don_bo_qua(db)
    co_hd = {i for (i,) in db.query(HoaDon.don_hang_id).filter(HoaDon.loai == "BAN",
                                                               HoaDon.don_hang_id.isnot(None)).all()}
    out = []
    for dh in (db.query(DonHang).filter(DonHang.trang_thai.in_(("DA_XUAT_HD", "HOAN_THANH")))
               .order_by(DonHang.ngay.desc(), DonHang.id.desc()).all()):
        if dh.id in co_hd:
            continue
        cn = (db.query(CongNo).filter(CongNo.loai == "PHAI_THU", CongNo.don_hang_id == dh.id)
              .order_by(CongNo.id.desc()).first())
        if cn is not None and cn.hoa_don_id:
            continue                                   # công nợ của đơn đã gắn một hóa đơn (hóa đơn gắn mã khác)
        if (dh.id in bo_qua) != chi_bo_qua:
            continue
        if (getattr(dh, "loai_don", None) or "").upper() == "DAU_TU":
            continue                                   # 🏗 đơn đầu tư – cho thuê: hóa đơn nằm ở các mã THÁNG
        tong = _f(dh.tong_tien) + _f(dh.tien_thue)
        kh = db.get(KhachHang, dh.khach_hang_id) if dh.khach_hang_id else None
        so_don = (dh.so_hoa_don or "").strip()
        out.append({"id": dh.id, "so": dh.so or f"DH-{dh.id}", "ngay": str(dh.ngay) if dh.ngay else None,
                    "trang_thai": dh.trang_thai, "khach": kh.ten if kh else None,
                    "truoc": _f(dh.tong_tien), "thue": _f(dh.tien_thue), "tong": tong,
                    "so_hoa_don": so_don if (so_don and not _la_so_tam(so_don, dh.so)) else None,
                    "cong_no_id": cn.id if cn else None, "cong_no_tien": _f(cn.so_tien) if cn else None,
                    "bo_qua_ly_do": bo_qua.get(dh.id, (None, None))[0], "bo_qua_luc": bo_qua.get(dh.id, (None, None))[1],
                    "ly_do": ("Đơn chưa có giá trị (0 đ) — nhập giá trị đơn ở Bán hàng trước" if tong <= 0 and cn is None
                              else ("Đã có công nợ nhưng chưa có hóa đơn" if cn is not None
                                    else "Chưa sinh hóa đơn + công nợ"))})
    return out


from pydantic import BaseModel as _BM_bq


@router.get("/don-chua-hoa-don")
def ds_don_chua_hoa_don(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    ds = _don_chua_hoa_don(db)
    return {"so_don": len(ds), "tong": sum(x["tong"] for x in ds), "ds": ds,
            "bo_qua": _don_chua_hoa_don(db, chi_bo_qua=True)}


class BoQuaDonVao(_BM_bq):
    ly_do: str | None = None


@router.post("/don-chua-hoa-don/{dh_id}/bo-qua")
def bo_qua_don_chua_hd(dh_id: int, data: BoQuaDonVao, db: Session = Depends(get_db),
                       nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN", "KTT"))):
    """🚫 CEO / ADMIN / KTT cho BỎ QUA cảnh báo thiếu hóa đơn của một đơn (VD đã hoàn tất, hóa đơn theo dõi ngoài hệ thống).
    Bắt buộc lý do. Đơn giữ nguyên trạng thái; chỉ thôi báo ở «Việc còn treo». Khôi phục bằng DELETE."""
    from sqlalchemy import text as _sqlb
    ly_do = (data.ly_do or "").strip()
    if len(ly_do) < 5:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập lý do bỏ qua (tối thiểu 5 ký tự)")
    if dh_id not in {x["id"] for x in _don_chua_hoa_don(db)}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đơn này không (còn) nằm trong bảng thiếu hóa đơn — tải lại bảng")
    db.execute(_sqlb("INSERT INTO don_bo_qua_hoa_don (don_hang_id, ly_do, nguoi_dung_id) VALUES (:i, :l, :n) "
                     "ON CONFLICT (don_hang_id) DO UPDATE SET ly_do = :l, nguoi_dung_id = :n, tao_luc = now()"),
               {"i": dh_id, "l": ly_do[:300], "n": nd.id})
    ghi_audit(db, nd.id, "BO_QUA_THIEU_HD", "don_hang", dh_id, moi={"ly_do": ly_do[:300]})
    db.commit()
    return {"ok": True}


@router.delete("/don-chua-hoa-don/{dh_id}/bo-qua")
def khoi_phuc_don_bo_qua(dh_id: int, db: Session = Depends(get_db),
                         nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN", "KTT"))):
    from sqlalchemy import text as _sqlb
    r = db.execute(_sqlb("DELETE FROM don_bo_qua_hoa_don WHERE don_hang_id = :i"), {"i": dh_id})
    ghi_audit(db, nd.id, "HUY_BO_QUA_THIEU_HD", "don_hang", dh_id, moi={"xoa": r.rowcount})
    db.commit()
    return {"ok": True, "xoa": r.rowcount}


from pydantic import BaseModel as _BM_lap


class LapHdDonVao(_BM_lap):
    so: str | None = None
    ngay: date | None = None


@router.post("/don-chua-hoa-don/{dh_id}/lap")
def lap_hoa_don_cho_don(dh_id: int, data: LapHdDonVao, db: Session = Depends(get_db),
                        nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """➕ Lập hóa đơn bán (GHI NHẬN, chưa hạch toán) cho đơn đã xuất HĐ / hoàn thành mà chưa có hóa đơn. Chưa có công nợ →
    mở luôn công nợ (tự nối công nợ nhập ngoài cùng mã nếu có — không sinh trùng); đã có công nợ → hóa đơn theo công nợ."""
    from ..lai_lo_ma import so_hd_chuan
    from .ban_hang import _dam_bao_cong_no_don
    dh = db.get(DonHang, dh_id)
    if dh is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đơn hàng")
    if dh_id not in {x["id"] for x in _don_chua_hoa_don(db)}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đơn này không (còn) thiếu hóa đơn — tải lại bảng")
    so = (data.so or "").strip()
    if so:
        khoa = so_hd_chuan(so)
        for (oso,) in db.query(HoaDon.so).filter(HoaDon.loai == "BAN").all():
            if khoa and so_hd_chuan(oso) == khoa:
                raise HTTPException(status.HTTP_409_CONFLICT, f"Số hóa đơn '{so}' đã dùng cho hóa đơn bán khác")
    cn = (db.query(CongNo).filter(CongNo.loai == "PHAI_THU", CongNo.don_hang_id == dh.id)
          .order_by(CongNo.id.desc()).first())
    if cn is None:
        if _f(dh.tong_tien) + _f(dh.tien_thue) <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Đơn chưa có giá trị — nhập giá trị đơn ở Bán hàng → Đơn hàng trước khi lập hóa đơn")
        cn = _dam_bao_cong_no_don(db, dh, so or None, nd, xong=(dh.trang_thai == "HOAN_THANH"))
        hd = db.get(HoaDon, cn.hoa_don_id) if (cn is not None and cn.hoa_don_id) else None
        if hd is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không lập được hóa đơn cho đơn này — kiểm tra giá trị đơn")
    else:                                              # đã có công nợ → hóa đơn đi theo công nợ (số phải thu thật)
        truoc, tong = Decimal(dh.tong_tien or 0), Decimal(cn.so_tien or 0)
        kq = None
        if truoc > 0:
            from types import SimpleNamespace as _NS
            kq = _khop_theo_cong_no(_NS(tien_truoc_thue=truoc), tong)
        if kq is None:                                 # không suy được VAT → lấy thuế trên công nợ (nếu có)
            thue = Decimal(getattr(cn, "tien_thue", 0) or 0)
            kq = (tong - thue, thue, tong)
        so_hd = so or (cn.so_ct or "").strip() or (dh.so_hoa_don or "").strip() or dh.so or f"DH-{dh.id}"
        hd = HoaDon(loai="BAN", don_hang_id=dh.id, khach_hang_id=dh.khach_hang_id or cn.khach_hang_id, so=so_hd[:40],
                    ngay=data.ngay or cn.ngay_ct or date.today(), tien_truoc_thue=kq[0], tien_thue=kq[1],
                    tong_tien=kq[2], hddt_trang_thai="CHUA_PHAT_HANH", da_hach_toan=False, trang_thai="GHI_NHAN",
                    dien_giai=f"Công nợ đơn {dh.so or dh.id} (lập bù hóa đơn)")
        db.add(hd); db.flush()
        cn.hoa_don_id = hd.id
        if so and (not (cn.so_ct or "").strip() or _la_so_tam(cn.so_ct, dh.so)):
            cn.so_ct = so[:60]
    if _la_so_tam(hd.so, dh.so, hd.id):              # ⛔ không lập hóa đơn mang số tạm nữa
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Nhập SỐ HÓA ĐƠN THẬT đã xuất cho đơn {dh.so or dh.id} — hệ thống không tìm thấy số thật "
                            f"nào (trên đơn / công nợ) để lấy thay.")
    if data.ngay:
        hd.ngay = data.ngay
    if so and (not (dh.so_hoa_don or "").strip() or _la_so_tam(dh.so_hoa_don, dh.so)):
        dh.so_hoa_don = so[:60]
    ghi_audit(db, nd.id, "LAP_HD_BU", "hoa_don", hd.id,
              moi={"don_hang": dh.so, "so": hd.so, "ngay": str(hd.ngay), "tong_tien": _f(hd.tong_tien),
                   "cong_no": cn.id if cn else None})
    db.commit()
    return _hd_dict(db, hd)


@router.post("/don-chua-hoa-don/{dh_id}/tra-ve")
def tra_don_chua_xuat_hd(dh_id: int, db: Session = Depends(get_db),
                         nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """↩ Đơn bị đánh dấu «Đã xuất hóa đơn / Hoàn thành» nhưng THỰC TẾ CHƯA XUẤT HÓA ĐƠN → trả về trạng thái trước
    (Đã xuất kho nếu đơn có phiếu xuất kho, còn lại Đang thực hiện). Chỉ khi đơn chưa có công nợ / hóa đơn nào."""
    from ..models import PhieuKho
    dh = db.get(DonHang, dh_id)
    if dh is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đơn hàng")
    x = next((d for d in _don_chua_hoa_don(db) if d["id"] == dh_id), None)
    if x is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đơn này không (còn) nằm trong bảng thiếu hóa đơn — tải lại bảng")
    if x["cong_no_id"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Đơn {dh.so or dh.id} đã có công nợ phải thu (CN-{x['cong_no_id']}) — không trả về được; "
                            f"nếu công nợ ghi nhầm thì xử lý công nợ trước.")
    cu = dh.trang_thai
    da_xuat_kho = db.query(PhieuKho).filter(PhieuKho.don_hang_id == dh.id).first() is not None
    dh.trang_thai = "DA_XUAT" if da_xuat_kho else "DANG_THUC_HIEN"
    ghi_audit(db, nd.id, "TRA_VE_CHUA_XUAT_HD", "don_hang", dh.id, cu={"trang_thai": cu},
              moi={"trang_thai": dh.trang_thai, "ly_do": "chưa xuất hóa đơn"})
    db.commit()
    return {"id": dh.id, "so": dh.so, "trang_thai": dh.trang_thai, "truoc": cu}


@router.get("/viec-treo")
def viec_ke_toan_treo(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """🔔 Việc kế toán còn treo — các con số dễ bị bỏ quên; giao diện hiện thành dãy chip
    đầu mục Kế toán, bấm chip nhảy thẳng đến bảng cần xử lý."""
    from datetime import timedelta
    from ..models import LenhChiBank, KtHoaDonCho, DonMua
    moc7 = date.today() - timedelta(days=7)
    hd_rows = db.query(HoaDon).filter(HoaDon.loai == "MUA",
                                      HoaDon.da_hach_toan.is_(False)).all()
    cn_rows = [c for c in db.query(CongNo).filter(CongNo.loai == "PHAI_TRA").all()
               if float(c.so_tien or 0) - float(c.da_thanh_toan or 0) > 0
               and not (c.so_ct or "").strip()]
    lenh = [r for r in db.query(LenhChiBank).filter(LenhChiBank.trang_thai == "DA_DUYET").all()
            if float(r.so_tien or 0) > 0]
    lenh_qua7 = len([r for r in lenh
                     if r.duyet_luc is not None and r.duyet_luc.date() < moc7])
    phieu = db.query(PhieuThuChi).filter(PhieuThuChi.trang_thai == "CHO_DUYET").all()
    po_qua_hen = (db.query(DonMua)
                  .filter(DonMua.da_dat_hang.is_(True),
                          DonMua.trang_thai_nhan != "DU",
                          DonMua.ngay_hen_giao.isnot(None),
                          DonMua.ngay_hen_giao < date.today()).count())
    don_thieu = _don_chua_hoa_don(db)
    return {
        "don_chua_hd": len(don_thieu),
        "don_chua_hd_tong": sum(x["tong"] for x in don_thieu),
        "hd_ban_so_tam": len([1 for (hid, so, dso) in
                              db.query(HoaDon.id, HoaDon.so, DonHang.so).outerjoin(DonHang, DonHang.id == HoaDon.don_hang_id)
                              .filter(HoaDon.loai == "BAN").all() if _la_so_tam(so, dso, hid)]),
        "hdc_cho": db.query(KtHoaDonCho).filter(KtHoaDonCho.trang_thai == "CHO_XAC_NHAN").count(),
        "hd_chua_ht": len(hd_rows),
        "hd_chua_ht_tong": sum(float(h.tong_tien or 0) for h in hd_rows),
        "phieu_cho": len(phieu),
        "phieu_cho_tong": sum(float(p0.so_tien or 0) for p0 in phieu),
        "cn_thieu_hd": len(cn_rows),
        "cn_thieu_hd_tong": sum(float(c.so_tien or 0) - float(c.da_thanh_toan or 0) for c in cn_rows),
        "lenh_cho": len(lenh),
        "lenh_cho_tong": sum(float(r.so_tien or 0) for r in lenh),
        "lenh_qua7": lenh_qua7,
        "po_qua_hen": po_qua_hen,
    }


def _mo_lai_lenh_cua_phieu(db, p) -> None:
    """Phiếu sinh từ ✔ Đã chi bị TỪ CHỐI/HỦY/XÓA → tiền chưa hề ra: mở lại lệnh về
    'Đã duyệt — chờ ngân hàng thực chi', đưa PO về bảng chờ, gỡ vết trên dòng sao kê."""
    if not getattr(p, "lenh_chi_id", None):
        return
    from ..models import LenhChiBank, DonMua, SaoKeDong
    lcb = db.get(LenhChiBank, p.lenh_chi_id)
    if lcb is not None and getattr(lcb, "phieu_id", None) == p.id:
        # lệnh TẠM ỨNG / CỌC của chính phiếu này: phiếu bị từ chối / hủy / xóa / đảo → lệnh đóng theo
        if lcb.trang_thai in ("CHO_DUYET", "DA_DUYET", "DA_CHI"):
            lcb.trang_thai = "TU_CHOI"
            lcb.ghi_chu = ((lcb.ghi_chu or "") + " | phiếu " + str(p.trang_thai))[:200]
        return
    if lcb is not None and lcb.trang_thai == "DA_CHI":
        lcb.trang_thai = "DA_DUYET"
        lcb.chi_luc = None
        if lcb.don_mua_id:
            dmx = db.get(DonMua, lcb.don_mua_id)
            if dmx is not None:
                dmx.cho_lenh_bank = True
                # phiếu kiểu mới (không gắn cong_no_id): công nợ đã cấn lúc ✔ Đã chi → HOÀN LẠI
                if not getattr(p, "cong_no_id", None):
                    from ..models import ThanhToan as _TT
                    cnx = db.query(CongNo).filter_by(don_mua_id=dmx.id).with_for_update().first()
                    if cnx is not None:
                        tt0 = (db.query(_TT).filter_by(cong_no_id=cnx.id, so_tien=p.so_tien)
                               .order_by(_TT.id.desc()).first())
                        if tt0 is not None:
                            db.delete(tt0)
                        cnx.da_thanh_toan = max(Decimal(cnx.da_thanh_toan or 0) - Decimal(p.so_tien or 0),
                                                Decimal(0))
                        _da = Decimal(cnx.da_thanh_toan or 0)
                        cnx.trang_thai = ("DA_TRA" if (Decimal(cnx.so_tien or 0) > 0 and _da >= Decimal(cnx.so_tien or 0))
                                          else ("TRA_MOT_PHAN" if _da > 0 else "CHUA_TRA"))
                        if _da < Decimal(cnx.so_tien or 0):
                            dmx.tt_du = False
                            dmx.ngay_tt_du = None
    d0 = db.query(SaoKeDong).filter_by(khop_loai="DA_CHI_SK", khop_id=p.id).first()
    if d0 is not None:
        d0.khop_loai = None
        d0.khop_id = None
        d0.khop_mo_ta = None


def _lenh_da_chi_cua_phieu(db, p: PhieuThuChi):
    """Lệnh chi ngân hàng ĐÃ CHI ứng với phiếu: theo lenh_chi_id; phiếu cũ chưa lưu lệnh → dò số PO trong diễn giải."""
    import re as _re_l
    from ..models import LenhChiBank, DonMua
    if getattr(p, "lenh_chi_id", None):
        lcb = db.get(LenhChiBank, p.lenh_chi_id)
        return lcb if (lcb is not None and lcb.trang_thai == "DA_CHI") else None
    m = _re_l.search(r"PO-\d{8}-\d+", p.dien_giai or "")
    if not m:
        return None
    dm = db.query(DonMua).filter(DonMua.so == m.group(0)).first()
    if dm is None:
        return None
    return (db.query(LenhChiBank).filter_by(don_mua_id=dm.id, trang_thai="DA_CHI")
            .order_by(LenhChiBank.id.desc()).first())


@router.post("/phieu/ghi-so-theo-lenh")
def ghi_so_theo_lenh(thuc_hien: bool = False, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(yeu_cau(MODULE, "DUYET"))):
    """📒 Đối chiếu phiếu CHI đang CHỜ DUYỆT với Duyệt chi Ngân Hàng: lệnh ĐÃ CHI → ghi sổ (quỹ + bút toán).
    thuc_hien=False chỉ trả bảng xem trước. Phiếu không khớp lệnh đã chi giữ nguyên chờ duyệt tay."""
    ds = (db.query(PhieuThuChi).filter(PhieuThuChi.trang_thai == "CHO_DUYET", PhieuThuChi.loai == "CHI")
          .order_by(PhieuThuChi.ngay, PhieuThuChi.id).all())
    khop, khong, loi = [], [], []
    for p in ds:
        lcb = _lenh_da_chi_cua_phieu(db, p)
        dong = {"id": p.id, "so": p.so, "ngay": str(p.ngay) if p.ngay else None, "so_tien": _f(p.so_tien),
                "dien_giai": (p.dien_giai or "")[:90], "ma_ban": _ma_cua_phieu(db, p),
                "lenh_id": lcb.id if lcb is not None else None}
        if lcb is None:
            khong.append(dong)
            continue
        if thuc_hien:
            try:
                with db.begin_nested():
                    if not getattr(p, "lenh_chi_id", None):
                        p.lenh_chi_id = lcb.id
                    _tu_ghi_so_theo_lenh(db, p, lcb, nd.id)
            except HTTPException as e:
                loi.append({**dong, "loi": str(e.detail)})
                continue
            except Exception as e:                    # noqa: BLE001 — một phiếu hỏng không chặn cả lô
                loi.append({**dong, "loi": str(e)[:200]})
                continue
        khop.append(dong)
    canh_bao = []
    if thuc_hien and khop:
        _snapshot_so_quy(db, f"TU GHI SO {len(khop)} phieu theo lenh")
        from ..fin_snapshot import snapshot_financial
        snapshot_financial(db, f"TU GHI SO {len(khop)} phieu theo lenh")
        db.commit()
        for q in db.query(TaiKhoanQuy).all():
            cb = _canh_bao_quy_am(db, q.id)
            if cb:
                canh_bao.append(cb)
    return {"thuc_hien": thuc_hien, "so_khop": len(khop), "tien_khop": sum(x["so_tien"] for x in khop),
            "so_khong_khop": len(khong), "tien_khong_khop": sum(x["so_tien"] for x in khong),
            "khop": khop, "khong_khop": khong, "loi": loi, "canh_bao_quy": canh_bao}


@router.post("/phieu/{pid}/dao")
def dao_phieu(pid: int, data: DuyetPhieuVao = DuyetPhieuVao(), db: Session = Depends(get_db),
              nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """↩ ĐẢO phiếu ĐÃ DUYỆT (ghi nhầm / ✔ Đã chi nhầm): sinh BÚT TOÁN ĐẢO, hoàn số dư quỹ, hoàn cấn trừ công nợ;
    phiếu theo lệnh chi → lệnh mở lại 'Đã duyệt — chờ ngân hàng thực chi'. Giữ nguyên vết, không xóa gì."""
    p = db.query(PhieuThuChi).filter_by(id=pid).with_for_update().first()
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu")
    if p.trang_thai != "DA_DUYET":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ đảo được phiếu ĐÃ DUYỆT")
    if p.la_tam_ung and Decimal(p.da_can_tru or 0) > 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Phiếu tạm ứng đã được cấn trừ một phần — gỡ cấn trừ trước khi đảo")
    quy = db.query(TaiKhoanQuy).filter_by(id=p.quy_id).with_for_update().first()
    bt0 = db.get(ButToan, p.but_toan_id) if p.but_toan_id else None
    if quy is not None:
        quy.so_du = Decimal(quy.so_du or 0) + (Decimal(p.so_tien) if p.loai == "CHI" else -Decimal(p.so_tien))
    if bt0 is not None:
        db.add(ButToan(ngay=date.today(), tk_no=bt0.tk_co, tk_co=bt0.tk_no, so_tien=bt0.so_tien,
                       dien_giai=("ĐẢO " + (bt0.dien_giai or p.so or ""))[:200],
                       don_hang_id=bt0.don_hang_id, quy_id=bt0.quy_id, nguon="PHIEU_DAO", nguon_id=p.id))
    if p.cong_no_id:                                  # phiếu kiểu cũ: công nợ cấn LÚC DUYỆT → hoàn lại
        cn = db.query(CongNo).filter_by(id=p.cong_no_id).with_for_update().first()
        if cn is not None:
            cn.da_thanh_toan = max(Decimal(cn.da_thanh_toan or 0) - Decimal(p.so_tien), Decimal(0))
            da, tong = Decimal(cn.da_thanh_toan), Decimal(cn.so_tien or 0)
            if cn.loai == "PHAI_THU":
                cn.trang_thai = "THU_DU" if (tong > 0 and da >= tong) else ("THU_MOT_PHAN" if da > 0 else "CHUA_THU")
            else:
                cn.trang_thai = "DA_TRA" if (tong > 0 and da >= tong) else ("TRA_MOT_PHAN" if da > 0 else "CHUA_TRA")
                if da < tong and getattr(cn, "don_mua_id", None):
                    from ..models import DonMua as _DMd
                    dmx = db.get(_DMd, cn.don_mua_id)
                    if dmx is not None:
                        dmx.tt_du = False
                        dmx.ngay_tt_du = None
    p.trang_thai = "DA_DAO"
    _mo_lai_lenh_cua_phieu(db, p)                     # phiếu theo lệnh: mở lại lệnh + hoàn công nợ đã cấn lúc ✔ Đã chi
    p.ghi_chu = ((p.ghi_chu + " | ") if p.ghi_chu else "") + "ĐẢO" + (f": {data.ghi_chu}" if data.ghi_chu else "")
    ghi_audit(db, nd.id, "DAO_PHIEU", "phieu_thu_chi", p.id,
              cu={"trang_thai": "DA_DUYET", "so_tien": _f(p.so_tien)}, moi={"trang_thai": "DA_DAO"})
    _snapshot_so_quy(db, "DAO " + (p.so or f"PC-{p.id}"))
    db.commit(); db.refresh(p)
    return _phieu_dict(db, p)


@router.post("/phieu/{pid}/tu-choi")
def tu_choi_phieu(pid: int, data: DuyetPhieuVao = DuyetPhieuVao(),
                  db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(yeu_cau(MODULE, "DUYET"))):
    p = db.get(PhieuThuChi, pid)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu")
    if p.trang_thai not in ("CHO_DUYET", "NHAP"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Phiếu không ở trạng thái chờ duyệt")
    p.trang_thai = "TU_CHOI"
    _mo_lai_lenh_cua_phieu(db, p)
    if data.ghi_chu:
        p.ghi_chu = (p.ghi_chu or "") + f" | Từ chối: {data.ghi_chu}"
    ghi_audit(db, nd.id, "TU_CHOI", "phieu_thu_chi", p.id)
    db.commit(); db.refresh(p)
    return _phieu_dict(db, p)


@router.post("/phieu/{pid}/huy")
def huy_phieu(pid: int, db: Session = Depends(get_db),
              nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    p = db.get(PhieuThuChi, pid)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu")
    if p.trang_thai not in ("NHAP", "CHO_DUYET"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ hủy được phiếu NHÁP/CHỜ DUYỆT")
    nv_toi = nhan_vien_id_cua(db, nd.id)
    if nd.vai_tro not in ("CEO", "ADMIN", "KTT") and getattr(p, "nguoi_tao", None) not in (None, nv_toi):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Chỉ người lập phiếu (hoặc KTT/CEO/ADMIN) mới hủy được phiếu này")
    p.trang_thai = "HUY"
    _mo_lai_lenh_cua_phieu(db, p)
    ghi_audit(db, nd.id, "HUY", "phieu_thu_chi", p.id)
    db.commit(); db.refresh(p)
    return _phieu_dict(db, p)


# ---------- DUYET: xóa phiếu thu/chi (chỉ phiếu CHƯA DUYỆT) ----------
@router.delete("/phieu/{pid}")
def xoa_phieu(pid: int, db: Session = Depends(get_db),
              nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    p = db.get(PhieuThuChi, pid)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu")
    if p.trang_thai == "DA_DUYET":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Phiếu '{p.so or pid}' ĐÃ DUYỆT (đã chuyển tiền quỹ, sinh bút toán) — không thể xóa để giữ vết kế toán.")
    so_cu = p.so
    _mo_lai_lenh_cua_phieu(db, p)
    ghi_audit(db, nd.id, "XOA", "phieu_thu_chi", pid,
              cu={"so": so_cu, "loai": p.loai, "so_tien": _f(p.so_tien), "trang_thai": p.trang_thai})
    db.delete(p)
    db.commit()
    return {"ok": True, "so": so_cu}


# ---------- DUYET: xóa quỹ (chỉ quỹ chưa có phiếu/bút toán) ----------
@router.delete("/quy/{quy_id}")
def xoa_quy(quy_id: int, db: Session = Depends(get_db),
            nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    q = db.get(TaiKhoanQuy, quy_id)
    if q is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy quỹ")
    so_phieu = db.query(func.count(PhieuThuChi.id)).filter_by(quy_id=quy_id).scalar() or 0
    so_bt = db.query(func.count(ButToan.id)).filter_by(quy_id=quy_id).scalar() or 0
    if so_phieu or so_bt:
        chi_tiet = ", ".join(x for x in
                             ([f"{so_phieu} phiếu thu/chi"] if so_phieu else []) +
                             ([f"{so_bt} bút toán"] if so_bt else []))
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Quỹ '{q.ten}' đang gắn với {chi_tiet} — không thể xóa để giữ vết kế toán.")
    ten_cu = q.ten
    ghi_audit(db, nd.id, "XOA", "tai_khoan_quy", quy_id,
              cu={"ma": q.ma, "ten": ten_cu, "so_du": _f(q.so_du)})
    db.delete(q)
    db.commit()
    return {"ok": True, "ten": ten_cu}


# ---------- DUYET: xóa hóa đơn (chưa phát hành HĐĐT, chưa thu/trả tiền) ----------
@router.delete("/hoa-don/{hd_id}")
def xoa_hoa_don(hd_id: int, db: Session = Depends(get_db),
                nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """Hủy hóa đơn ghi nhận nhầm: xóa kèm công nợ và bút toán do chính hóa đơn
    sinh ra. Chặn khi đã phát hành HĐĐT hoặc công nợ đã thu/trả một phần."""
    hd = db.get(HoaDon, hd_id)
    if hd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn")
    if hd.hddt_trang_thai == "DA_PHAT_HANH":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Hóa đơn '{hd.so}' đã phát hành HĐĐT — không thể xóa. Cần lập hóa đơn điều chỉnh/thay thế theo quy định.")
    cns = db.query(CongNo).filter_by(hoa_don_id=hd_id).all()
    if any(_f(cn.da_thanh_toan) > 0 for cn in cns):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Công nợ của hóa đơn '{hd.so}' đã thu/trả một phần — không thể xóa để giữ vết kế toán.")
    cn_ids = [cn.id for cn in cns]
    if cn_ids:
        so_p = db.query(func.count(PhieuThuChi.id)).filter(PhieuThuChi.cong_no_id.in_(cn_ids)).scalar() or 0
        if so_p:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"Hóa đơn '{hd.so}' có {so_p} phiếu thu/chi gắn công nợ — không thể xóa để giữ vết kế toán.")
    so_cu = hd.so
    so_bt = db.query(ButToan).filter_by(hoa_don_id=hd_id).delete()
    for cn in cns:
        db.delete(cn)
    ghi_audit(db, nd.id, "XOA", "hoa_don", hd_id,
              cu={"so": so_cu, "loai": hd.loai, "tong_tien": _f(hd.tong_tien),
                  "so_cong_no": len(cns), "so_but_toan": so_bt})
    db.delete(hd)
    db.commit()
    return {"ok": True, "so": so_cu}


# ---------- TỔNG QUAN ----------
@router.get("/tong-quan")
def tong_quan(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    tong_quy = _f(db.query(func.coalesce(func.sum(TaiKhoanQuy.so_du), 0)).scalar())
    pt = _f(db.query(func.coalesce(func.sum(CongNo.so_tien - CongNo.da_thanh_toan), 0))
            .filter(CongNo.loai == "PHAI_THU").scalar())
    ptr = _f(db.query(func.coalesce(func.sum(CongNo.so_tien - CongNo.da_thanh_toan), 0))
             .filter(CongNo.loai == "PHAI_TRA").scalar())
    cho_duyet = db.query(func.count(PhieuThuChi.id)).filter(PhieuThuChi.trang_thai == "CHO_DUYET").scalar()
    hd_chua_ht = db.query(func.count(HoaDon.id)).filter(HoaDon.da_hach_toan.is_(False)).scalar()
    hd_mua_chua_ht = db.query(func.count(HoaDon.id)) \
        .filter(HoaDon.da_hach_toan.is_(False), HoaDon.loai == "MUA").scalar()
    return {"tong_quy": tong_quy, "phai_thu": pt, "phai_tra": ptr,
            "phieu_cho_duyet": int(cho_duyet or 0),
            "hoa_don_chua_hach_toan": int(hd_chua_ht or 0),
            "hoa_don_mua_chua_hach_toan": int(hd_mua_chua_ht or 0),
            "quy": [_quy_dict(q) for q in db.query(TaiKhoanQuy).order_by(TaiKhoanQuy.id).all()]}


# ---------- THỐNG KÊ THU–CHI (dòng tiền) ----------
def _kd_vn(s: str) -> str:
    """Bỏ dấu tiếng Việt + thường hóa — để nhận diện diễn giải gõ có dấu lẫn không dấu."""
    import unicodedata
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").lower()


@router.get("/thong-ke-thu-chi")
def thong_ke_thu_chi(tu_ngay: str | None = None, den_ngay: str | None = None,
                     quy_id: int | None = None, don_hang_id: int | None = None,
                     db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Thống kê dòng tiền thu/chi (phiếu ĐÃ DUYỆT): theo kỳ (tháng), theo loại tài khoản
    đối ứng, theo quỹ, và theo mã hàng bán (kiểm soát tiền dự án)."""
    q = db.query(PhieuThuChi).filter(PhieuThuChi.trang_thai.in_(["DA_DUYET", "CHO_DUYET"]))
    if tu_ngay:
        q = q.filter(PhieuThuChi.ngay >= tu_ngay)
    if den_ngay:
        q = q.filter(PhieuThuChi.ngay <= den_ngay)
    if quy_id:
        q = q.filter(PhieuThuChi.quy_id == quy_id)
    if don_hang_id:
        q = q.filter(PhieuThuChi.don_hang_id == don_hang_id)
    tat_ca = q.order_by(PhieuThuChi.ngay, PhieuThuChi.id).all()
    rows = [p for p in tat_ca if p.trang_thai == "DA_DUYET"]      # số phiếu / tổng / tháng / TK / quỹ: chỉ ĐÃ GHI SỔ

    tong_thu = tong_chi = 0.0
    cho = {"so_phieu": 0, "thu": 0.0, "chi": 0.0}
    thang, loai, quy, maban = {}, {}, {}, {}
    quy_ten = {x.id: x.ten for x in db.query(TaiKhoanQuy).all()}
    for p in tat_ca:
        amt = _f(p.so_tien)
        da_duyet = p.trang_thai == "DA_DUYET"
        bt = db.get(ButToan, p.but_toan_id) if p.but_toan_id else None
        off = (bt.tk_co if p.loai == "THU" else bt.tk_no) if bt else \
            (p.tk_doi_ung or ("131" if p.loai == "THU" else "642"))
        ky = p.ngay.strftime("%Y-%m") if p.ngay else "—"
        mb = _ma_cua_phieu(db, p) or "(không gắn)"
        gm = maban.setdefault(mb, {"thu": 0.0, "chi": 0.0, "cho_thu": 0.0, "cho_chi": 0.0})
        if da_duyet:
            for d, k in ((thang, ky), (loai, off), (quy, p.quy_id)):
                g = d.setdefault(k, {"thu": 0.0, "chi": 0.0})
                g["thu" if p.loai == "THU" else "chi"] += amt
            gm["thu" if p.loai == "THU" else "chi"] += amt
            if p.loai == "THU":
                tong_thu += amt
            else:
                tong_chi += amt
        else:                                # phiếu CHỜ DUYỆT: tiền có thể đã ra/vào thật nhưng CHƯA ghi sổ quỹ
            gm["cho_thu" if p.loai == "THU" else "cho_chi"] += amt
            cho["so_phieu"] += 1
            cho["thu" if p.loai == "THU" else "chi"] += amt
        # 🔗 TỰ LIÊN KẾT chi tiết từng khoản: Đối tác (NCC/Khách) + Số hóa đơn
        import re as _re
        from ..models import CongNo as _CN, NhaCungCap as _NCC, KhachHang as _KH, DonHang as _DH
        cn0 = db.get(_CN, p.cong_no_id) if p.cong_no_id else None
        so_hd = cn0.so_ct if cn0 else None
        if not so_hd and p.dien_giai:                     # phiếu từ lệnh bank: số HĐ nằm trong diễn giải
            m2 = _re.search(r"HĐ\s*([A-Za-z0-9\-/\.]+)", p.dien_giai)
            if m2:
                so_hd = m2.group(1)
        doi_tac = None
        if p.loai == "CHI":
            _nid = p.nha_cung_cap_id or (cn0.nha_cung_cap_id if cn0 else None)
            if _nid:
                _x = db.get(_NCC, _nid)
                doi_tac = _x.ten if _x else None
        else:
            _kid = p.khach_hang_id or (cn0.khach_hang_id if cn0 else None)
            if not _kid and p.don_hang_id:
                _d2 = db.get(_DH, p.don_hang_id)
                _kid = _d2.khach_hang_id if _d2 else None
            if _kid:
                _x = db.get(_KH, _kid)
                doi_tac = _x.ten if _x else None
        canh_bao = None
        if doi_tac is None:
            # 🔁 TỰ NHẬN DIỆN giao dịch nội bộ (không có đối tác ngoài)
            _dg = _kd_vn(p.dien_giai or "")
            _qn = quy_ten.get(p.quy_id, "")
            if off == "113" or "chuyen tien noi bo" in _dg or "chuyen tien sang so quy" in _dg \
                    or "nhan tien chuyen" in _dg:
                doi_tac = f"🔁 Chuyển nội bộ ({_qn})"
                if off not in ("113", "111", "112"):
                    canh_bao = f"Chuyển nội bộ nên dùng TK 113 (tiền đang chuyển) — đang ghi TK {off}: làm phồng thu nhập/chi phí"
            elif ("rut tien" in _dg or "nop tien" in _dg) and "quy" in _dg:
                doi_tac = f"🏦 Nộp / rút tiền giữa quỹ ({_qn})"
                if off not in ("111", "112", "113"):
                    canh_bao = f"Nộp/rút giữa quỹ nên dùng TK 111/112 — đang ghi TK {off}: làm phồng thu nhập/chi phí"
            elif "phi chuyen" in _dg or "phi ngan hang" in _dg or "phi giao dich" in _dg:
                doi_tac = f"🏦 Phí ngân hàng ({_qn})"
        maban[mb].setdefault("ct", []).append({
            "pid": p.id,
            "ngay": str(p.ngay) if p.ngay else None, "so": p.so, "loai": p.loai,
            "so_tien": amt, "doi_tac": doi_tac, "so_hd": so_hd, "tk": off,
            "cho_duyet": not da_duyet,
            "canh_bao": canh_bao, "dien_giai": (p.dien_giai or "")[:90]})

    def _net(d):
        return {k: {**v, "rong": v["thu"] - v["chi"]} for k, v in d.items()}

    theo_thang = [{"ky": k, **v, "rong": v["thu"] - v["chi"]}
                  for k, v in sorted(thang.items())]
    theo_loai = sorted([{"tk": k, "ten_tk": TEN_TK.get(k, ""), **v} for k, v in loai.items()],
                       key=lambda x: -(x["thu"] + x["chi"]))
    theo_quy = [{"quy": quy_ten.get(k, f"Quỹ {k}"), **v} for k, v in quy.items()]
    # 💵 TIỀN THỰC TẾ theo SỔ CÔNG NỢ (lũy kế — không theo bộ lọc ngày/quỹ): mọi mã có tiền ra/vào đều lên bảng
    from ..lai_lo_ma import dong_tien_theo_ma
    try:
        thuc = dong_tien_theo_ma(db)
    except Exception:
        thuc = {}
    theo_khoa = {str(k).strip().lower(): k for k in maban}
    for k, t in thuc.items():
        if not (t["thu"] or t["chi"]):
            continue
        ten = theo_khoa.get(k)
        if ten is None:
            ten = t["ma"]
            maban[ten] = {"thu": 0.0, "chi": 0.0, "cho_thu": 0.0, "cho_chi": 0.0}
            theo_khoa[k] = ten
        maban[ten]["thuc_thu"] = t["thu"]
        maban[ten]["thuc_chi"] = t["chi"]
    for v in maban.values():
        v.setdefault("thuc_thu", 0.0)
        v.setdefault("thuc_chi", 0.0)
        v["thuc_rong"] = v["thuc_thu"] - v["thuc_chi"]
    theo_ma_ban = sorted([{"ma_ban": k, **v, "rong": v["thu"] - v["chi"]} for k, v in maban.items()],
                         key=lambda x: -max(x["thuc_thu"] + x["thuc_chi"],
                                            x["thu"] + x["chi"] + x["cho_thu"] + x["cho_chi"]))
    return {"tu_ngay": tu_ngay, "den_ngay": den_ngay, "so_phieu": len(rows),
            "cho_duyet": cho,
            "tong_thuc_thu": sum(v["thuc_thu"] for v in maban.values()),
            "tong_thuc_chi": sum(v["thuc_chi"] for v in maban.values()),
            "tong_thu": tong_thu, "tong_chi": tong_chi, "rong": tong_thu - tong_chi,
            "theo_thang": theo_thang, "theo_loai": theo_loai,
            "theo_quy": theo_quy, "theo_ma_ban": theo_ma_ban}


def _rut_link_tra_cuu(nd):
    """Tìm link tra cứu HĐĐT + mã tra cứu trong thân thư (MISA meInvoice/VNPT/Viettel/EasyInvoice…).
    Link: bỏ link quảng cáo (EasyPIT…) và link chỉ là trang chủ — app/hddt_doc_nhan.link_tra_cuu."""
    import re as _re
    from ..hddt_doc_nhan import link_tra_cuu as _ltc
    nd = nd or ""
    url = _ltc(nd)
    ma = None
    m2 = _re.search(r"m[ãa]\s*(?:s[ốo](?!\s*thu[ếe])|tra\s*c[ứu]u)\s*[:：]?\s*([A-Za-z0-9_\-]{6,30})",
                    nd, _re.I)
    if m2:
        ma = m2.group(1)[:40]
    return url, ma


def _rut_ngay_hd(nd):
    """Bắt 'Ngày: dd/mm/yyyy' trong thân thư thông báo HĐĐT."""
    import re as _re
    m2 = _re.search(r"Ng[àa]y[^0-9]{0,5}(\d{1,2})[/-](\d{1,2})[/-](\d{4})", nd or "", _re.I)
    if not m2:
        return None
    try:
        return date(int(m2.group(3)), int(m2.group(2)), int(m2.group(1)))
    except Exception:
        return None


# --- 🏢 Tự khớp hồ sơ NCC theo tên AI đọc / tên miền email ---
_DOMAIN_CHUNG = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.com.vn",
                 "hotmail.com", "outlook.com", "icloud.com", "watersolutions.company"}


def _ten_goc_ncc(s):
    """Chuẩn hóa tên NCC: bỏ dấu, bỏ từ pháp lý (Công ty CP/TNHH/SX-TM…) để so khớp."""
    import unicodedata
    import re as _re
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.replace("đ", "d").replace("Đ", "D").lower()
    s = _re.sub(r"[^a-z0-9 ]", " ", s)
    s = _re.sub(r"\b(trach nhiem huu han|mot thanh vien|cong ty|co phan|thuong mai|"
                r"san xuat|dich vu|xay dung|cty|tnhh|mtv|cp|sx|tm|dv|xd|va)\b", " ", s)
    return " ".join(s.split())


def _khop_ncc(ds_ncc, ten_ai, email=None):
    """Tìm NCC trong hồ sơ khớp tên AI đọc (đã bỏ dấu + từ pháp lý) hoặc tên miền
    email riêng của NCC. Trả về id hoặc None; ds_ncc = list NhaCungCap query sẵn."""
    ds_ncc = [n for n in ds_ncc if not _la_cong_ty_minh(n.ten)]     # mig 145: không khớp vào hồ sơ mang tên CHÍNH CÔNG TY
    dom = (email or "").split("@")[-1].strip().lower()
    if dom and "." in dom and dom not in _DOMAIN_CHUNG:
        for n in ds_ncc:
            if (n.email or "").split("@")[-1].strip().lower() == dom:
                return n.id
    goc = _ten_goc_ncc(ten_ai)
    if len(goc) < 4:
        return None
    tot, tot_diem = None, 0
    w1 = set(goc.split())
    for n in ds_ncc:
        g2 = _ten_goc_ncc(n.ten)
        if len(g2) < 4:
            continue
        if g2 == goc:
            return n.id
        w2 = set(g2.split())
        # khớp khi 1 tên chứa tên kia (chuỗi), hoặc tập từ tên ngắn nằm trọn trong tên dài
        khop = (g2 in goc) or (goc in g2) or (len(w1 & w2) >= 2 and (w1 <= w2 or w2 <= w1))
        if khop:
            diem = len(" ".join(w1 & w2))
            if diem > tot_diem:
                tot, tot_diem = n.id, diem
    return tot



# ---- 📤 mig 145: hóa đơn BÁN của CHÍNH CÔNG TY đến qua cổng HĐĐT (MISA meInvoice…) — không phải hóa đơn mua ----
_TEN_CTY_MINH = ("song viet", "songviet", "svws")
_MIEN_CONG_HDDT = ("meinvoice", "misa", "vnpt-invoice", "sinvoice", "viettel", "einvoice", "bkav", "cyberbill", "fpt", "mobifone",
                   "easyinvoice", "softdreams")          # EasyInvoice (Softdreams): hoadon-noreply@easyinvoice.vn / @softdreams.vn


def _la_cong_ty_minh(ten) -> bool:
    """Tên (bên bán AI đọc / tên hồ sơ NCC) chính là công ty mình?"""
    g = _ten_goc_ncc(ten)
    return bool(g) and any(t in g for t in _TEN_CTY_MINH)


def _tu_cong_hddt(email) -> bool:
    """Người gửi là cổng hóa đơn điện tử (no-reply@meinvoice.vn, VNPT, Viettel…)?"""
    dom = (email or "").split("@")[-1].strip().lower()
    return bool(dom) and any(k in dom for k in _MIEN_CONG_HDDT)


def _ben_ban_theo_tieu_de(tieu_de):
    """Thư cổng HĐĐT: «CÔNG TY X gửi hóa đơn điện tử số …» → X (bên bán, đã bỏ dấu)."""
    import re as _re
    m = _re.match(r"^\s*(.+?)\s+gui\s+hoa\s+don", _tkc_kd(tieu_de or ""))
    return m.group(1).strip() if m else None


# ---- 🔗 mig 141: hóa đơn AI đọc ↔ PO của NCC (gợi ý khi quét / liệt kê; ghi lan số HĐ lên PO + công nợ khi kế toán Ghi) ----
def _po_don_hang_id(db, dm):
    """Mã đơn bán (DonHang.id) của PO: gắn trực tiếp, hoặc tra theo mã ma_ban."""
    if dm is None:
        return None
    if dm.don_hang_id:
        return dm.don_hang_id
    from ..models import DonHang
    ma = (getattr(dm, "ma_ban", None) or "").strip()
    if ma:
        o = db.query(DonHang).filter(DonHang.so == ma).first()
        if o is not None:
            return o.id
    return None


def _hdc_do_po(db, ncc_id, so_hoa_don, tong, truoc, ngay_hd=None, ds_po=None, tru=()):
    """Dò PO của NCC khớp hóa đơn AI đọc. Ưu tiên: (0) PO đã ghi đúng số HĐ này; (1) PO CHƯA có số HĐ thật, cùng tổng
    ±1.000đ; (2) PO chưa có số HĐ thật, cùng tiền hàng trước thuế ±1.000đ (AI ước VAT). PO trong ±240 ngày quanh ngày HĐ.
    tru = PO đã gắn cho hàng chờ khác. Trả (DonMua | None, cách khớp, số ứng viên)."""
    from ..lai_lo_ma import so_hd_chuan, LECH_TRUNG
    from ..models import DonMua
    if not ncc_id:
        return None, None, 0
    so = so_hd_chuan(so_hoa_don)
    tong, truoc = float(tong or 0), float(truoc or 0)
    if ds_po is None:
        ds_po = db.query(DonMua).filter(DonMua.nha_cung_cap_id == ncc_id, DonMua.trang_thai != "TU_CHOI").all()
    moc = ngay_hd or date.today()
    uv = []
    for p in ds_po:
        if p.nha_cung_cap_id != ncc_id or p.trang_thai == "TU_CHOI" or p.id in tru:
            continue
        s_po = str(p.so_hoa_don or "").strip()
        hd_that = bool(s_po) and not s_po.upper().startswith("HDM-")
        if so and hd_that and so_hd_chuan(s_po) == so:
            uv.append((0, p))
            continue
        if hd_that:
            continue
        if p.ngay and abs((moc - p.ngay).days) > 240:
            continue
        if tong > 0 and abs(float(p.tong_tien or 0) - tong) <= LECH_TRUNG:
            uv.append((1, p))
            continue
        if truoc > 0 and abs(float(p.tien_hang or 0) - truoc) <= LECH_TRUNG:
            uv.append((2, p))
    if not uv:
        return None, None, 0
    uv.sort(key=lambda t: (t[0], -t[1].id))
    return uv[0][1], {0: "SO_HD", 1: "TIEN", 2: "TIEN_TRUOC"}[uv[0][0]], len(uv)


def _hdc_gan_po(db, r, dm, cach, n):
    r.don_mua_id = dm.id
    r.po_khop = (cach + (f"+{n - 1}" if n > 1 else ""))[:20]
    if not r.don_hang_id:
        r.don_hang_id = _po_don_hang_id(db, dm)


def _hd_nhap_cua_po(db, dm, tong=None):
    """Hóa đơn MUA nháp HDM-… tự sinh khi nhận hàng PO này (nhận ra qua công nợ của PO hoặc diễn giải «Nhận hàng PO …»).
    tong=None → list mọi nháp; tong → nháp cùng tiền ±1.000đ (ưu tiên nháp gắn công nợ) hoặc None."""
    from ..models import HoaDon as _HDn
    from ..lai_lo_ma import LECH_TRUNG
    if dm is None:
        return [] if tong is None else None
    ids = {c.hoa_don_id for c in db.query(CongNo).filter(CongNo.don_mua_id == dm.id).all() if c.hoa_don_id}
    dau = f"Nhận hàng PO {dm.so or dm.id} ("
    uv = [h for h in db.query(_HDn).filter(_HDn.loai == "MUA", _HDn.nha_cung_cap_id == dm.nha_cung_cap_id).all()
          if str(h.so or "").upper().startswith("HDM-") and (h.id in ids or dau in str(h.dien_giai or ""))]
    if tong is None:
        return uv
    for h in sorted(uv, key=lambda h: (0 if h.id in ids else 1, -h.id)):
        if abs(float(h.tong_tien or 0) - float(tong or 0)) <= LECH_TRUNG:
            return h
    return None


# ============ 📥 HÓA ĐƠN MUA TỪ EMAIL — chờ xác nhận trước khi vào bảng Hóa đơn ============
@router.post("/hoa-don-cho/quet")
def quet_hoa_don_mua_email(tu_ngay: date | None = None, chan_doan: bool = False, db: Session = Depends(get_db),
                           nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """🤖 Quét hộp thư công ty (ĐỒNG BỘ trong request — giữ cho tương thích; giao diện nay dùng /hoa-don-cho/quet-nen):
    thư hóa đơn của NCC (email trùng hồ sơ NCC / danh bạ dự án, hoặc tiêu đề có chữ hóa đơn/invoice) được AI đọc
    (cả PDF đính kèm) → hàng CHỜ XÁC NHẬN.
    chan_doan=1: trả thêm `mau_thu` — thân thư (2.000 ký tự đầu) + kết quả đọc nhãn của tối đa 6 thư hóa đơn, để xem máy chủ
    thực sự nhận được gì khi bộ đọc trả tiền 0 (không ghi gì thêm)."""
    return hdc_quet_lo(db, nd, tu_ngay or (date.today() - timedelta(days=30)), chan_doan=chan_doan)


@router.post("/hoa-don-cho/quet-nen")
def quet_hoa_don_mua_email_nen(tu_ngay: date | None = None, db: Session = Depends(get_db),
                               nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """⏳ «Quét ngay» ở LUỒNG NỀN (06/11/2026): trả {id, …} ngay; luồng riêng quét hộp thư từ `tu_ngay` (mặc định 8 ngày),
    mỗi lượt tối đa 25 thư mới, còn thư thì tự lặp tới 4 lượt; tiến độ xem ở GET /hoa-don-cho/quet-nen/{id}.
    Đang có lượt chạy → trả lượt đó (moi=false). Trước đây quét đồng bộ 30 ngày ≈ 1.000 thư làm Render cắt 502 sau ~100 giây."""
    from .. import hdc_quet_nen as hqn
    from .. import quet_mail_service as qm
    if qm.dang_chay(db):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Lượt 📬 quét thư hàng tuần đang chạy (cũng đọc hóa đơn mua) — chờ xong rồi bấm lại.")
    moc = tu_ngay or (date.today() - timedelta(days=8))
    if moc > date.today():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Mốc ngày không được sau hôm nay")
    v, moi = hqn.bat_dau(db, nd, moc)
    if moi:
        ghi_audit(db, nd.id, "HDC_QUET_NEN", "viec_nen", v.id, moi={"tu_ngay": str(moc)})
        db.commit()
    return {**hqn.to_dict(v), "moi": moi}


@router.get("/hoa-don-cho/quet-nen")
def quet_hoa_don_mua_email_nen_moi_nhat(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Lượt quét nền gần nhất (đang chạy / xong / lỗi) — bảng hàng chờ hiện tiến độ hoặc kết quả vừa xong; null nếu chưa có."""
    from .. import hdc_quet_nen as hqn
    v = hqn.moi_nhat(db)
    return hqn.to_dict(v) if v is not None else None


@router.get("/hoa-don-cho/quet-nen/{viec_id}")
def quet_hoa_don_mua_email_nen_xem(viec_id: int, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Tiến độ / kết quả một lượt quét nền (giao diện hỏi 5 giây/lần)."""
    from .. import hdc_quet_nen as hqn
    from ..models import ViecNen
    v = db.get(ViecNen, viec_id)
    if v is None or v.loai != hqn.LOAI:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy lượt quét")
    if v.trang_thai == "DANG_CHAY":
        hqn.dang_chay(db)                           # dòng kẹt quá hạn → đóng là LOI
        db.commit()
    return hqn.to_dict(v)


def _hdc_tieu_de_la_hd(tieu_de, noi_dung="") -> bool:
    """Thư là THƯ HÓA ĐƠN xét theo tiêu đề: có chữ «hóa đơn» / «invoice»; hoặc thư «Thông báo phát hành <tên công ty>» mà thân có
    đủ nhãn số hóa đơn + ký hiệu / mã tra cứu. Petrolimex (Petrolimex@Petrolimex.com.vn, 29/11/2026) gửi đúng dạng sau: tiêu đề
    không có chữ «hóa đơn», thân ghi «đã phát hành $invName điện tử» → trước đây 15 thư tháng 10–11 bị bỏ qua."""
    from ..hddt_doc_nhan import kd as _kd, doc_nhan as _dn
    t = _kd(tieu_de or "")
    if "hoa don" in t or "invoice" in t:
        return True
    if "phat hanh" in t:
        n = _dn(tieu_de or "", noi_dung or "") or {}
        return bool(n.get("so_hoa_don") and (n.get("ky_hieu") or n.get("ma_tra_cuu")))
    return False


def _hdc_vi_sao_chua_doc(thu: dict, tin_cay, them_email, mien_cty: str) -> list[str]:
    """Vì sao luồng quét hóa đơn mua KHÔNG đọc thư này — soi đúng các bước lọc của `_imap_lay_thu` + `hdc_quet_lo`
    (đổi bước lọc ở đó thì đổi cả ở đây). [] = thư đủ điều kiện, lượt quét có mốc ngày bao trùm thư sẽ đọc."""
    import unicodedata
    kd = "".join(c for c in unicodedata.normalize("NFD", thu.get("tieu_de") or "") if unicodedata.category(c) != "Mn")
    kd = kd.replace("đ", "d").replace("Đ", "D").lower()
    nguoi = (thu.get("tu_email") or "").strip().lower()
    ra = []
    if not str(thu.get("hop") or "").startswith("Hộp thư đến"):
        ra.append("thư không nằm trong Hộp thư đến (luồng quét chỉ đọc Hộp thư đến)")
    if thu.get("tu_dong"):
        ra.append("thư mang nhãn thư tự động (" + " · ".join(thu["tu_dong"]) + ") — luồng quét bỏ qua loại thư này")
    if mien_cty and nguoi.endswith("@" + mien_cty) and not any(x in kd for x in ("fw:", "fwd:", "chuyen tiep")):
        ra.append("thư do chính công ty gửi (không phải thư chuyển tiếp) — coi là hóa đơn bán, không phải hóa đơn mua")
    elif not (nguoi in tin_cay or nguoi in them_email or _hdc_tieu_de_la_hd(thu.get("tieu_de"), thu.get("noi_dung"))):
        ra.append("người gửi chưa có trong hồ sơ NCC / danh bạ và tiêu đề không có chữ «hóa đơn» / «invoice» "
                  "(cũng không phải thư «thông báo phát hành» có số hóa đơn + ký hiệu / mã tra cứu)")
    return ra


@router.get("/hoa-don-cho/tim-thu")
def tim_thu_hoa_don(tu_khoa: str, tu_ngay: date | None = None, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    """🔎 Tìm thư trong hộp thư nhận hóa đơn theo từ khóa (người gửi / tiêu đề / thân thư) và cho biết VÌ SAO thư chưa vào
    hàng chờ hóa đơn mua — tìm cả «Tất cả thư» và «Thư rác», cả thư tự động mà luồng quét đang bỏ qua. Chỉ đọc, không đổi
    gì trong hộp thư lẫn CSDL. Trả nội dung thư nên chỉ CEO / ADMIN. Mặc định tìm trong 90 ngày gần nhất."""
    import re as _re
    from ..inbound_gateway import tim_thu
    from ..models import KtHoaDonCho, NhaCungCap, CtNccEmail, KtHdGuiKhach
    from ..config import settings as _st
    tu_khoa = (tu_khoa or "").strip()
    if len(tu_khoa) < 3:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Từ khóa tìm thư cần ít nhất 3 ký tự")
    tu_ngay = tu_ngay or (date.today() - timedelta(days=90))
    try:
        thu = tim_thu(tu_khoa, tu_ngay)
    except Exception as e:                                               # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Không đọc được hộp thư: {str(e)[:150]}")
    tin_cay = {(n.email or "").strip().lower() for n in db.query(NhaCungCap).all() if (n.email or "").strip()}
    them_email = {(e.email or "").strip().lower() for e in db.query(CtNccEmail).all()}
    mien_cty = ((_st.email_from_ncc or _st.email_from or "").split("@")[-1] or "").strip().lower()
    ra = []
    for m in thu:
        mid = (m.get("message_id") or "").strip()[:250] or None
        hc = db.query(KtHoaDonCho).filter_by(message_id=mid).first() if mid else None
        ban = bool(mid and db.query(KtHdGuiKhach).filter_by(message_id=mid).first() is not None)
        link, ma = _rut_link_tra_cuu(m.get("noi_dung") or "")
        cong = sorted({h.lower() for h in _re.findall(r"https?://([A-Za-z0-9.\-]+)", m.get("noi_dung") or "")})[:8]
        ra.append({"hop": m["hop"], "ngay": m.get("ngay"), "tu_email": m.get("tu_email"), "den_email": m.get("den_email"),
                   "tieu_de": m.get("tieu_de"), "tu_dong": m.get("tu_dong") or [], "dinh_kem": m.get("dinh_kem") or [],
                   "noi_dung": (m.get("noi_dung") or "")[:1500],
                   "trong_hang_cho": ({"id": hc.id, "trang_thai": hc.trang_thai, "so_hoa_don": hc.so_hoa_don,
                                       "tong_tien": float(hc.tong_tien or 0)} if hc is not None else None),
                   "la_hd_ban": ban, "co_link_tra_cuu": bool(link), "co_ma_tra_cuu": bool(ma), "ten_mien_trong_thu": cong,
                   "vi_sao_chua_doc": [] if (hc is not None or ban) else _hdc_vi_sao_chua_doc(m, tin_cay, them_email, mien_cty)})
    return {"tu_khoa": tu_khoa, "tu_ngay": str(tu_ngay), "so_thu": len(ra), "thu": ra}


def hdc_quet_lo(db, nd, moc, chan_doan=False, bao_tien_do=None, den_ngay=None) -> dict:
    """Lõi quét hóa đơn mua từ email (một LƯỢT): lấy thư từ `moc` (tới trước `den_ngay` nếu có — cửa sổ của quét nền), đọc nhãn /
    AI, thêm hàng chờ; tối đa 25 thư mới mỗi lượt (con_lai = số thư mới chưa xử lý). `bao_tien_do(dict)` (tùy chọn) được gọi
    theo tiến độ (cả lúc lấy thư) để luồng nền ghi lại."""
    from ..inbound_gateway import lay_inbound_provider
    from ..ai_gateway import doc_hoa_don_email, doc_hoa_don_tep
    from ..models import KtHoaDonCho, NhaCungCap, CtNccEmail, KtHdGuiKhach as _KtGkM
    from ..nhac_viec_service import gio_hien_tai
    from .cho_thue_ops import _rut_hd_email
    import unicodedata

    def _kd2(s2):
        s2 = unicodedata.normalize("NFD", s2 or "")
        s2 = "".join(c for c in s2 if unicodedata.category(c) != "Mn")
        return s2.replace("đ", "d").replace("Đ", "D").lower()

    prov = lay_inbound_provider()
    quet_nen = den_ngay is not None or bool(bao_tien_do)
    # ⏩ quét nền: cổng thư chỉ hỏi Message-ID, thư ĐÃ BIẾT (đã ghi / bỏ qua / chờ nhưng đã đủ, hay là hóa đơn bán) trả bản
    # rút gọn không tải thân + đính kèm; dòng chờ còn thiếu tiền / link / ngày vẫn tải đủ để «✎ bổ sung» (06/11/2026)
    bo_qua_mid = _hdc_mid_da_biet(db) if quet_nen else None
    try:
        if quet_nen:
            thu = prov.lay_thu(moc, den_ngay=den_ngay,
                               bao=((lambda i, n, bo_qua=0: bao_tien_do({"buoc": "DANG_LAY_THU", "so_thu": n, "da_lay": i,
                                                                          "bo_qua_header": bo_qua}))
                                    if bao_tien_do else None),
                               bo_qua_mid=bo_qua_mid)
        else:
            thu = prov.lay_thu(moc) if hasattr(prov, "lay_thu") else prov.lay_thu_moi()
    except Exception as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Không đọc được hộp thư ({prov.ten}): {str(e)[:150]}")
    bo_qua_header = sum(1 for m in thu if m.get("rut_gon"))        # thư đã biết, cổng thư không tải thân
    ds_ncc = db.query(NhaCungCap).all()
    tin_cay = {}
    for n in ds_ncc:
        k = (n.email or "").strip().lower()
        if k and k not in tin_cay:
            tin_cay[k] = n.id
    them_email = {(e.email or "").strip().lower() for e in db.query(CtNccEmail).all()}
    from ..models import DonMua as _DMq                                   # 🔗 mig 141: dò PO gợi ý
    ds_po = db.query(_DMq).filter(_DMq.trang_thai != "TU_CHOI").all()
    po_da_gan = {x.don_mua_id for x in db.query(KtHoaDonCho).filter_by(trang_thai="CHO_XAC_NHAN").all() if x.don_mua_id}
    from ..config import settings as _st_mua
    from ..hddt_doc_nhan import doc_nhan as _doc_nhan, bo_mst_lam_tien as _bo_mst
    mien_cty = ((_st_mua.email_from_ncc or _st_mua.email_from or "").split("@")[-1] or "").strip().lower()
    ncc_theo_mst = {}
    for n in ds_ncc:
        k = (n.ma_so_thue or "").strip().replace("-", "")
        if k and k not in ncc_theo_mst:
            ncc_theo_mst[k] = n.id
    them = trung = dung_ai = khong_khop = con_lai = hd_ban = doc_nhan_n = trung_hd = sua_cu = 0
    import time as _t_tai
    tu_tai_n, tai_s = 0, 0.0                                   # ⬇ mig 171: số hóa đơn tự tải được + giây đã dùng cho tự tải
    tu_tai_bat = bool(getattr(_st_mua, "hdc_tu_tai", True))
    nd_id_tai = getattr(nd, "id", None)
    cong_ngung = set()                                         # cổng vừa báo giới hạn số lần gọi (HTTP 429 …) → thôi gọi trong lượt này

    def _thu_tu_tai(dong):
        """Tự tải file cho một dòng (trong ngân sách thời gian của lượt); lỗi gì cũng không làm hỏng lượt quét."""
        nonlocal tu_tai_n, tai_s
        if not (tu_tai_bat and (dong.link_tra_cuu or dong.ma_tra_cuu) and tai_s < _HDC_TAI_NGAN_SACH):
            return
        t0 = _t_tai.monotonic()
        try:
            if dong.id is None:
                db.flush()                                     # dòng mới: cần id + giá trị mặc định (trạng thái) trước khi tải
            if _hdc_can_tu_tai(dong) and _hdc_cong_tai(dong) not in cong_ngung:
                with db.begin_nested():                        # dòng tự tải hỏng → chỉ lùi phần của nó
                    k_tai = _hdc_tu_tai(db, dong, nd_id_tai, ncc_theo_mst=ncc_theo_mst)
                    if k_tai["ok"]:
                        tu_tai_n += 1
                    elif k_tai.get("tam_ngung"):
                        cong_ngung.add(k_tai.get("cong"))
        except Exception as e:                                 # noqa: BLE001
            print(f"[HDC] tự tải dòng {getattr(dong, 'id', '?')} lỗi: {type(e).__name__}: {str(e)[:120]}")
        tai_s += _t_tai.monotonic() - t0

    GIOI_HAN = 25
    mau_thu = []

    def _bao(buoc, da_xet):
        if bao_tien_do:
            bao_tien_do({"buoc": buoc, "so_thu": len(thu), "da_xet": da_xet, "da_them": them, "ai": dung_ai,
                         "doc_nhan": doc_nhan_n, "trung": trung, "khong_khop": khong_khop, "con_lai": con_lai,
                         "hd_ban": hd_ban, "bo_qua_header": bo_qua_header})

    _bao("DANG_DOC", 0)
    for i_thu, m in enumerate(thu, 1):
        if i_thu % 10 == 0:
            _bao("DANG_DOC", i_thu)
        mid = (m.get("message_id") or "").strip()[:250] or None
        if m.get("rut_gon"):
            trung += 1                                      # ⏩ thư đã biết (cổng thư chỉ lấy Message-ID) → như «đã xử lý trước»
            continue
        if chan_doan and len(mau_thu) < 6 and (_tu_cong_hddt(m.get("tu_email") or "") or "hoa don" in _kd2(m.get("tieu_de") or "")):
            _nd0 = m.get("noi_dung") or ""
            mau_thu.append({"tu": m.get("tu_email"), "tieu_de": (m.get("tieu_de") or "")[:120], "dai": len(_nd0),
                            "dinh_kem": [t.get("ten_file") for t in (m.get("dinh_kem") or [])], "nd": _nd0[:2000],
                            "nhan": _doc_nhan(m.get("tieu_de") or "", _nd0)})
        cu = db.query(KtHoaDonCho).filter_by(message_id=mid).first() if mid else None
        if cu is not None:
            # 🔗 bổ sung link tra cứu / ngày HĐ cho bản ghi cũ còn thiếu; 📧 đọc lại theo NHÃN để sửa tiền 0 / tiền = MST
            if cu.trang_thai == "CHO_XAC_NHAN":
                nd_cu = m.get("noi_dung") or ""
                if not getattr(cu, "link_tra_cuu", None):
                    l0, ma0 = _rut_link_tra_cuu(nd_cu)
                    if l0 or ma0:
                        cu.link_tra_cuu, cu.ma_tra_cuu = l0, ma0
                if cu.ngay_hd is None:
                    cu.ngay_hd = _rut_ngay_hd(nd_cu)
                if _hdc_bo_sung_nhan(cu, _doc_nhan(cu.tieu_de or m.get("tieu_de") or "", nd_cu), nd_cu, ncc_theo_mst):
                    sua_cu += 1
                if _hdc_tien_nghi(cu):
                    _thu_tu_tai(cu)                         # ⬇ thân thư không có tiền → tải file theo link / mã
            trung += 1
            continue
        if mid and db.query(_KtGkM).filter_by(message_id=mid).first() is not None:
            trung += 1                                      # 📤 mig 145: lượt trước đã nhận là hóa đơn BÁN của công ty
            continue
        if them >= GIOI_HAN:
            con_lai += 1
            continue
        nguoi = (m.get("tu_email") or "").strip().lower()
        tieu_de = (m.get("tieu_de") or "")[:250]
        if mien_cty and nguoi.endswith("@" + mien_cty) and not any(x in _kd2(tieu_de) for x in ("fw:", "fwd:", "chuyen tiep")):
            khong_khop += 1                                 # 📤 thư CÔNG TY gửi đi (Bcc về inf@ — hóa đơn BÁN cho khách) → không phải hóa đơn mua
            continue
        la_hd = _hdc_tieu_de_la_hd(tieu_de, m.get("noi_dung") or "")     # có chữ hóa đơn / invoice, hoặc thư «thông báo phát hành» đủ nhãn
        if not (nguoi in tin_cay or nguoi in them_email or la_hd):
            khong_khop += 1
            continue
        nd_thu = m.get("noi_dung") or ""
        link_tc, ma_tc = _rut_link_tra_cuu(nd_thu)
        # 📧 thư cổng HĐĐT (EasyInvoice / MISA / VNPT…) đọc THEO NHÃN trước — đủ số HĐ + tổng tiền thì khỏi nhờ AI
        nhan = _doc_nhan(tieu_de, nd_thu) or {}
        link_tc, ma_tc = (nhan.get("link_tra_cuu") or link_tc), (nhan.get("ma_tra_cuu") or ma_tc)
        nguon_doc = None
        if nhan.get("du") or nhan.get("thong_bao"):          # thong_bao: thư chỉ báo phát hành, không có tiền (Petrolimex) → khỏi nhờ AI
            info = {k: nhan.get(k) for k in ("ncc_ten", "nguoi_mua", "so_hoa_don", "ngay", "so_tien",
                                               "tien_truoc_thue", "tien_thue", "mo_ta")}
            nguon_doc = "NHAN"
            doc_nhan_n += 1
        else:
            info = doc_hoa_don_email(tieu_de, nd_thu)
            if info:
                dung_ai += 1
                nguon_doc = "AI"
            else:
                info = _rut_hd_email(tieu_de, nd_thu)
                nguon_doc = "REGEX"
            info = _bo_mst(info, nd_thu)                                   # MST 10 số đọc nhầm thành tiền → bỏ
            for k in ("ncc_ten", "so_hoa_don", "ngay", "so_tien", "tien_truoc_thue", "tien_thue"):
                if not info.get(k) and nhan.get(k):
                    info[k] = nhan[k]
        if not float(info.get("so_tien") or 0):
            for tep in (m.get("dinh_kem") or []):
                info2 = doc_hoa_don_tep(tep.get("data") or b"", tep.get("content_type") or "",
                                        tep.get("ten_file") or "")
                if info2 and float(info2.get("so_tien") or 0):
                    for k in ("ncc_ten", "so_hoa_don", "ngay", "so_tien",
                              "tien_truoc_thue", "tien_thue", "mo_ta"):
                        if info2.get(k):
                            info[k] = info2[k]
                    break
        # 📤 mig 145: bên bán là CHÍNH CÔNG TY (thư cổng HĐĐT MISA… gửi bản sao hóa đơn bán về hộp thư) → luồng hóa đơn gửi khách
        _bb = _ben_ban_theo_tieu_de(tieu_de) if _tu_cong_hddt(nguoi) else None
        if (_bb and _la_cong_ty_minh(_bb)) or (not _bb and nguoi not in tin_cay and nguoi not in them_email
                                               and _la_cong_ty_minh(info.get("ncc_ten"))):
            _gk, _moi = _ghi_hd_ban_tu_thu(db, m, info, nguon="HDDT")
            if _moi:
                hd_ban += 1
            continue
        tong = float(info.get("so_tien") or 0)
        truoc = float(info.get("tien_truoc_thue") or 0)
        thue = float(info.get("tien_thue") or 0)
        vat_uoc = False
        if not truoc and tong:
            truoc = round(tong / 1.08)
            thue = tong - truoc
            vat_uoc = True
        ts = round(thue / truoc * 100) if truoc > 0 and thue > 0 else 8
        if not tong:
            tong = round(truoc * (1 + ts / 100)) if truoc else 0
        ngay_hd = None
        try:
            if info.get("ngay"):
                ngay_hd = date.fromisoformat(str(info["ngay"])[:10])
        except Exception:
            pass
        # 🏷 TÀI KHOẢN chi phí: AI phân loại; thiếu thì luật dự phòng theo từ khóa
        tk_ai = str(info.get("tk_chi_phi") or "")
        if tk_ai not in ("632", "642", "641", "627"):
            nd_kd = _kd2((str(info.get("mo_ta") or "") + " " + tieu_de))
            tk_ai = "632" if any(w in nd_kd for w in
                                 ("hoa chat", "vat tu", "thiet bi", "hang hoa", "vat lieu",
                                  "pac", "naoh", "polymer", "loc", "bom")) else "642"
        # 🏢 NCC: ưu tiên email trùng hồ sơ → MST bên bán trùng hồ sơ (thư cổng HĐĐT) → khớp theo tên AI đọc / tên miền riêng
        mst_ban = (nhan.get("ncc_mst") or "").replace("-", "")
        ncc_id = tin_cay.get(nguoi) or ncc_theo_mst.get(mst_ban) or _khop_ncc(ds_ncc, str(info.get("ncc_ten") or ""), nguoi)
        so_hd_moi = (str(info.get("so_hoa_don") or "")[:60]) or None
        # 🔁 cùng hóa đơn đã có trong hàng chờ (cổng gửi 2 thư: báo phát hành + gửi hóa đơn) → bổ sung dòng cũ, không thêm dòng
        cu_trung = _hdc_tim_trung(db, ncc_id, info.get("ncc_ten"), mst_ban, so_hd_moi, nhan.get("ky_hieu"))
        if cu_trung is not None:
            if cu_trung.trang_thai == "CHO_XAC_NHAN":
                _hdc_bo_sung_nhan(cu_trung, nhan, nd_thu, ncc_theo_mst, tong=tong, truoc=truoc, ts=ts, ngay_hd=ngay_hd,
                                  link_tc=link_tc, ma_tc=ma_tc, ncc_id=ncc_id)
            trung_hd += 1
            continue
        _moi = KtHoaDonCho(
            tk_chi_phi=tk_ai,
            nha_cung_cap_id=ncc_id,
            tu_email=(m.get("tu_email") or "")[:160] or None,
            ncc_ten=(str(info.get("ncc_ten") or "")[:200]) or None,
            so_hoa_don=so_hd_moi,
            ngay_hd=ngay_hd,
            tien_truoc_thue=Decimal(str(int(truoc))), thue_suat=Decimal(str(int(ts))),
            tong_tien=Decimal(str(int(tong))),
            mo_ta=((("⚠ VAT ước 8% từ tổng — kiểm tra lại · " if vat_uoc else "")
                    + str(info.get("mo_ta") or ""))[:300]) or None,
            link_tra_cuu=link_tc, ma_tra_cuu=ma_tc,
            ky_hieu=(nhan.get("ky_hieu") or None), ncc_mst=(mst_ban or None), ma_cqt=(nhan.get("ma_cqt") or None),
            nguon_doc=nguon_doc,
            tieu_de=tieu_de or None, message_id=mid, tao_luc=gio_hien_tai())
        db.add(_moi)
        _thu_tu_tai(_moi)                                   # ⬇ mig 171: tải file theo link / mã → tiền chính xác + file kèm dòng
        ncc_id, tong, truoc, ngay_hd = (_moi.nha_cung_cap_id, float(_moi.tong_tien or 0),
                                        float(_moi.tien_truoc_thue or 0), _moi.ngay_hd)
        _dm, _cach, _n = _hdc_do_po(db, ncc_id, _moi.so_hoa_don, tong, truoc, ngay_hd, ds_po, po_da_gan)   # 🔗 mig 141
        if _dm is not None:
            _hdc_gan_po(db, _moi, _dm, _cach, _n)
            po_da_gan.add(_dm.id)
        them += 1
        _bao("DANG_DOC", i_thu)                                   # vừa thêm một hóa đơn → giao diện thấy số nhảy
    _bao("DANG_GHI", len(thu))
    # 🔁 Khớp lại các hàng chờ cũ chưa gắn NCC (quét trước khi có tự khớp theo tên)
    for r0 in db.query(KtHoaDonCho).filter_by(trang_thai="CHO_XAC_NHAN").all():
        if r0.nha_cung_cap_id is None and (r0.ncc_ten or r0.tu_email):
            m0 = _khop_ncc(ds_ncc, r0.ncc_ten or "", r0.tu_email)
            if m0:
                r0.nha_cung_cap_id = m0
        if r0.nha_cung_cap_id and not r0.don_mua_id and r0.po_khop != "BO":      # 🔗 mig 141: dò PO cho hàng chờ cũ
            _dm, _cach, _n = _hdc_do_po(db, r0.nha_cung_cap_id, r0.so_hoa_don, r0.tong_tien, r0.tien_truoc_thue,
                                        r0.ngay_hd, ds_po, po_da_gan)
            if _dm is not None:
                _hdc_gan_po(db, r0, _dm, _cach, _n)
                po_da_gan.add(_dm.id)
    gop = _hdc_gop_trung(db)                                   # 🔁 dòng trùng còn sót (cùng NCC + số HĐ) → BO_QUA, trỏ về dòng giữ
    db.commit()
    return {"ok": True, "che_do": prov.ten, "thu_moi": len(thu), "tu_ngay": str(moc),
            **({"den_ngay": str(den_ngay)} if den_ngay is not None else {}),
            "da_them": them, "trung_bo_qua": trung, "ai": dung_ai, "doc_nhan": doc_nhan_n, "hd_ban": hd_ban,
            "trung_hd": trung_hd + gop, "sua_cu": sua_cu, "tu_tai": tu_tai_n, "bo_qua_header": bo_qua_header,
            "khong_khop": khong_khop, "con_lai": con_lai, **({"mau_thu": mau_thu} if chan_doan else {})}


def _hdc_mid_da_biet(db) -> set:
    """⏩ Message-ID của thư ĐÃ BIẾT — quét nền đưa cho cổng thư để khỏi tải thân + đính kèm (06/11/2026):
    • hàng chờ hóa đơn mua đã ghi / bỏ qua (trạng thái khác CHO_XAC_NHAN);
    • dòng CHO_XAC_NHAN đã ĐỦ: tiền hợp lệ (_hdc_tien_nghi False), có link tra cứu (không phải link easy-pit), có ngày HĐ —
      không còn gì để «✎ bổ sung dòng cũ theo nhãn» (PR #25) nên không cần đọc lại thân thư; dòng còn thiếu KHÔNG đưa vào;
    • mọi thư đã nhận là hóa đơn BÁN của công ty (kt_hd_gui_khach, mig 145)."""
    from ..models import KtHoaDonCho, KtHdGuiKhach
    ra = set()
    for r in db.query(KtHoaDonCho.message_id, KtHoaDonCho.trang_thai, KtHoaDonCho.tong_tien, KtHoaDonCho.link_tra_cuu,
                      KtHoaDonCho.ngay_hd).filter(KtHoaDonCho.message_id.isnot(None)).all():
        if r.trang_thai != "CHO_XAC_NHAN":
            ra.add(r.message_id)
        elif (not _hdc_tien_nghi(r) and r.link_tra_cuu and "easy-pit" not in (r.link_tra_cuu or "") and r.ngay_hd is not None):
            ra.add(r.message_id)
    for (mid,) in db.query(KtHdGuiKhach.message_id).filter(KtHdGuiKhach.message_id.isnot(None)).all():
        ra.add(mid)
    ra.discard("")
    return ra


# ---- 📧 đọc thư cổng HĐĐT theo nhãn (mig 169, app/hddt_doc_nhan.py — anh Hiếu 05/11/2026) ----
def _hdc_so_hd_chuan(so) -> str:
    return str(so or "").strip().lstrip("0").lower()


def _hdc_cung_ncc(r, ncc_id, ncc_ten, mst) -> bool:
    """Hai dòng cùng bên bán: cùng MST, hoặc cùng hồ sơ NCC, hoặc cùng tên (đã bỏ dấu + từ pháp lý)."""
    r_mst = (getattr(r, "ncc_mst", None) or "").replace("-", "")
    if mst and r_mst:
        return mst == r_mst
    if ncc_id and r.nha_cung_cap_id:
        return r.nha_cung_cap_id == ncc_id
    g1, g2 = _ten_goc_ncc(ncc_ten or ""), _ten_goc_ncc(r.ncc_ten or "")
    return bool(g1) and bool(g2) and (g1 == g2 or g1 in g2 or g2 in g1)


def _hdc_tim_trung(db, ncc_id, ncc_ten, mst, so_hd, ky_hieu):
    """Dòng hàng chờ đã có của CÙNG hóa đơn (cùng bên bán + số HĐ; ký hiệu khác nhau thì là hóa đơn khác)."""
    from ..models import KtHoaDonCho
    so = _hdc_so_hd_chuan(so_hd)
    if not so or not (ncc_id or mst or ncc_ten or ky_hieu):
        return None
    for r in (db.query(KtHoaDonCho).filter(KtHoaDonCho.trang_thai != "BO_QUA").order_by(KtHoaDonCho.id).all()):
        if _hdc_so_hd_chuan(r.so_hoa_don) != so:
            continue
        kh = getattr(r, "ky_hieu", None)
        if ky_hieu and kh and ky_hieu.upper() != kh.upper():
            continue
        # cùng KÝ HIỆU mẫu số + số HĐ = cùng hóa đơn (ký hiệu mang mã của bên bán), kể cả khi một dòng chưa đọc được tên NCC
        if (ky_hieu and kh and ky_hieu.upper() == kh.upper()) or _hdc_cung_ncc(r, ncc_id, ncc_ten, mst):
            return r
    return None


def _hdc_tien_nghi(r) -> bool:
    """Tiền đáng ngờ: 0 đ, hay ≥ 1 tỷ mà bằng đúng một mã số thuế 10 số (bản thật 05/11: 13 dòng EasyInvoice)."""
    t = int(float(r.tong_tien or 0))
    return t <= 0 or (t >= 10 ** 9 and len(str(t)) in (10, 13))


def _hdc_bo_sung_nhan(r, nhan, noi_dung, ncc_theo_mst, tong=None, truoc=None, ts=None, ngay_hd=None,
                      link_tc=None, ma_tc=None, ncc_id=None) -> bool:
    """Điền vào dòng chờ đang thiếu / sai: tiền (khi 0 hay = MST), ngày, link, mã tra cứu, ký hiệu, MST, NCC theo MST.
    Không đụng dòng đã ghi / bỏ qua, không ghi đè tiền hợp lệ kế toán có thể đã sửa tay. → True khi có đổi."""
    nhan = nhan or {}
    doi = False
    if r.trang_thai != "CHO_XAC_NHAN":
        return False
    t_moi = tong if tong is not None else nhan.get("so_tien")
    if _hdc_tien_nghi(r) and t_moi and float(t_moi) > 0:
        tr = truoc if truoc is not None else nhan.get("tien_truoc_thue")
        th = nhan.get("tien_thue")
        if not tr and th is not None and float(t_moi) >= float(th):
            tr = float(t_moi) - float(th)
        if not tr:
            tr = round(float(t_moi) / 1.08)
        suat = ts if ts is not None else (nhan.get("thue_suat") or round((float(t_moi) - float(tr)) / float(tr) * 100) if tr else 8)
        r.tong_tien = Decimal(str(int(float(t_moi))))
        r.tien_truoc_thue = Decimal(str(int(float(tr))))
        r.thue_suat = Decimal(str(int(suat if 0 <= int(suat) <= 20 else 8)))
        r.mo_ta = ("📧 đọc lại theo nhãn thư cổng HĐĐT · " + str(r.mo_ta or "").replace("⚠ VAT ước 8% từ tổng — kiểm tra lại · ", ""))[:300]
        doi = True
    if r.ngay_hd is None:
        ng = ngay_hd
        if ng is None and nhan.get("ngay"):
            try:
                ng = date.fromisoformat(str(nhan["ngay"])[:10])
            except ValueError:
                ng = None
        if ng is not None:
            r.ngay_hd, doi = ng, True
    lk = link_tc or nhan.get("link_tra_cuu")
    if lk and (not r.link_tra_cuu or any(b in (r.link_tra_cuu or "") for b in ("easy-pit",))):
        r.link_tra_cuu, doi = lk[:300], True
    mt = ma_tc or nhan.get("ma_tra_cuu")
    if mt and not r.ma_tra_cuu:
        r.ma_tra_cuu, doi = mt[:40], True
    if nhan.get("ky_hieu") and not getattr(r, "ky_hieu", None):
        r.ky_hieu, doi = nhan["ky_hieu"][:20], True
    if nhan.get("ma_cqt") and not getattr(r, "ma_cqt", None):
        r.ma_cqt, doi = nhan["ma_cqt"][:40], True
    mst = (nhan.get("ncc_mst") or "").replace("-", "")
    if mst and not getattr(r, "ncc_mst", None):
        r.ncc_mst, doi = mst[:20], True
    if not r.ncc_ten and nhan.get("ncc_ten"):
        r.ncc_ten, doi = nhan["ncc_ten"][:200], True
    if not r.nha_cung_cap_id:
        nid = ncc_id or (ncc_theo_mst or {}).get(mst)
        if nid:
            r.nha_cung_cap_id, doi = nid, True
    if not r.so_hoa_don and nhan.get("so_hoa_don"):
        r.so_hoa_don, doi = str(nhan["so_hoa_don"])[:60], True
    if doi and getattr(r, "nguon_doc", None) in (None, "AI", "REGEX") and nhan.get("du"):
        r.nguon_doc = "NHAN"
    return doi


def _hdc_gop_trung(db) -> int:
    """Hàng chờ CHO_XAC_NHAN trùng nhau (cùng bên bán + số HĐ, cùng ký hiệu nếu có): giữ dòng đầu (id nhỏ, hay dòng có tiền),
    dòng sau → BO_QUA + trung_voi_id; tiền / ngày / link thiếu ở dòng giữ lấy từ dòng bỏ. → số dòng đã gộp."""
    from ..models import KtHoaDonCho
    rows = db.query(KtHoaDonCho).filter_by(trang_thai="CHO_XAC_NHAN").order_by(KtHoaDonCho.id).all()
    n = 0
    for i, a in enumerate(rows):
        if a.trang_thai != "CHO_XAC_NHAN" or not _hdc_so_hd_chuan(a.so_hoa_don):
            continue
        for b in rows[i + 1:]:
            if b.trang_thai != "CHO_XAC_NHAN" or _hdc_so_hd_chuan(b.so_hoa_don) != _hdc_so_hd_chuan(a.so_hoa_don):
                continue
            ka, kb = getattr(a, "ky_hieu", None), getattr(b, "ky_hieu", None)
            if ka and kb and ka.upper() != kb.upper():
                continue
            cung_kh = bool(ka and kb and ka.upper() == kb.upper())
            if not cung_kh and not _hdc_cung_ncc(b, a.nha_cung_cap_id, a.ncc_ten, (getattr(a, "ncc_mst", None) or "").replace("-", "")):
                continue
            giu, bo = (a, b) if (not _hdc_tien_nghi(a) or _hdc_tien_nghi(b)) else (b, a)
            for k in ("ngay_hd", "link_tra_cuu", "ma_tra_cuu", "ky_hieu", "ncc_mst", "ma_cqt", "ncc_ten", "nha_cung_cap_id"):
                if not getattr(giu, k, None) and getattr(bo, k, None):
                    setattr(giu, k, getattr(bo, k))
            if _hdc_tien_nghi(giu) and not _hdc_tien_nghi(bo):
                giu.tong_tien, giu.tien_truoc_thue, giu.thue_suat = bo.tong_tien, bo.tien_truoc_thue, bo.thue_suat
            bo.trang_thai = "BO_QUA"
            bo.trung_voi_id = giu.id
            bo.mo_ta = (f"🔁 Trùng với dòng #{giu.id} (cổng HĐĐT gửi 2 thư) · " + str(bo.mo_ta or ""))[:300]
            n += 1
            if bo is a:
                break
    return n


@router.get("/hoa-don-cho")
def ds_hoa_don_cho(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    from ..models import KtHoaDonCho, NhaCungCap
    from ..models import DonMua as _DMq
    from .ncc import _ma_ban_hang_po
    out = []
    ds_ncc = db.query(NhaCungCap).all()
    rows = db.query(KtHoaDonCho).order_by(KtHoaDonCho.id.desc()).limit(400).all()
    ds_po = db.query(_DMq).filter(_DMq.trang_thai != "TU_CHOI").all()
    po_da_gan = {x.don_mua_id for x in rows if x.don_mua_id and x.trang_thai == "CHO_XAC_NHAN"}
    tep_theo = _hdc_tep(db, [x.id for x in rows])                      # ⬇ mig 171: file hóa đơn đã tự tải
    doi = False
    for r in rows:
        n = db.get(NhaCungCap, r.nha_cung_cap_id) if r.nha_cung_cap_id else None
        goi_y = None
        if r.nha_cung_cap_id is None and r.trang_thai == "CHO_XAC_NHAN":
            goi_y = _khop_ncc(ds_ncc, r.ncc_ten or "", r.tu_email)
        # 🔗 mig 141: hàng chờ chưa gắn PO → dò theo NCC (hồ sơ / gợi ý) + số HĐ / số tiền, lưu lại để lần sau khỏi dò
        if r.trang_thai == "CHO_XAC_NHAN" and not r.don_mua_id and r.po_khop != "BO" and (r.nha_cung_cap_id or goi_y):
            _dm, _cach, _n = _hdc_do_po(db, r.nha_cung_cap_id or goi_y, r.so_hoa_don, r.tong_tien, r.tien_truoc_thue,
                                        r.ngay_hd, ds_po, po_da_gan)
            if _dm is not None:
                _hdc_gan_po(db, r, _dm, _cach, _n)
                po_da_gan.add(_dm.id)
                doi = True
        po = db.get(_DMq, r.don_mua_id) if r.don_mua_id else None
        out.append({"id": r.id, "nha_cung_cap_id": r.nha_cung_cap_id,
                    "goi_y_ncc_id": goi_y,
                    "ncc_ho_so": n.ten if n else None,
                    "tu_email": r.tu_email, "ncc_ten": r.ncc_ten,
                    "so_hoa_don": r.so_hoa_don,
                    "ngay_hd": str(r.ngay_hd) if r.ngay_hd else None,
                    "tien_truoc_thue": float(r.tien_truoc_thue or 0),
                    "thue_suat": float(r.thue_suat or 8),
                    "tong_tien": float(r.tong_tien or 0),
                    "mo_ta": r.mo_ta, "tieu_de": r.tieu_de,
                    "tk_chi_phi": getattr(r, "tk_chi_phi", None),
                    "link_tra_cuu": getattr(r, "link_tra_cuu", None),
                    "ma_tra_cuu": getattr(r, "ma_tra_cuu", None),
                    "ky_hieu": getattr(r, "ky_hieu", None), "ncc_mst": getattr(r, "ncc_mst", None),     # mig 169
                    "ma_cqt": getattr(r, "ma_cqt", None), "nguon_doc": getattr(r, "nguon_doc", None),
                    "trung_voi_id": getattr(r, "trung_voi_id", None),
                    "tep": tep_theo.get(r.id, []), "tai_tt": getattr(r, "tai_tt", None),
                    "tai_ghi_chu": getattr(r, "tai_ghi_chu", None), "tu_tai_duoc": _hdc_can_tu_tai(r),
                    "tu_tai_cong": _hdc_cong_tai(r),
                    "don_hang_id": getattr(r, "don_hang_id", None),
                    "don_mua_id": r.don_mua_id, "po_khop": r.po_khop,
                    "po_so": (po.so or f"PO-{po.id}") if po else None,
                    "po_tong": float(po.tong_tien or 0) if po else None,
                    "po_so_hd": po.so_hoa_don if po else None,
                    "po_ma": _ma_ban_hang_po(db, po) if po else None,
                    "po_hd_nhap": bool(po is not None and r.trang_thai == "CHO_XAC_NHAN" and _hd_nhap_cua_po(db, po)),
                    "hoa_don_id": r.hoa_don_id, "trang_thai": r.trang_thai,
                    "hd_ban_cty": bool(_la_cong_ty_minh(r.ncc_ten) or (n is not None and _la_cong_ty_minh(n.ten)))})
    if doi:
        db.commit()
    return out


_HDC_TEP_DT = "KT_HDC"          # tep_dinh_kem.doi_tuong của file hóa đơn tự tải (mig 171)
_HDC_TAI_NGAN_SACH = 150        # giây tối đa dành cho tự tải trong MỘT lượt quét thư


def _hdc_cong_tai(r) -> str | None:
    """Cổng HĐĐT app tự tải được cho dòng này ('MISA' · 'EASYINVOICE') hoặc None — theo link / mã tra cứu, không gọi mạng."""
    from ..hddt_tai_ve import cong_ho_tro
    if not (r.link_tra_cuu or r.ma_tra_cuu):
        return None
    return cong_ho_tro(r.link_tra_cuu, r.ma_tra_cuu, r.tu_email)


def _hdc_can_tu_tai(r) -> bool:
    """Dòng chờ còn nên TỰ TẢI: thuộc cổng đã hỗ trợ, chưa tải được, chưa thử quá 3 lần."""
    return (r.trang_thai == "CHO_XAC_NHAN" and getattr(r, "tai_tt", None) != "OK"
            and int(getattr(r, "tai_lan", 0) or 0) < 3 and _hdc_cong_tai(r) is not None)


# Giây nghỉ giữa hai lệnh gọi CÙNG một cổng khi tự tải hàng loạt. 28/11/2026: gọi MISA ~40 lệnh liền nhau (nghỉ 0,4 s) thì cổng
# trả HTTP 429 cho mọi lệnh sau đó trong vài phút.
_HDC_NGHI_CONG = {"MISA": 2.5, "EASYINVOICE": 1.0}
_HDC_VUA_LOI_S = 600            # dòng vừa lỗi thật trong 10 phút qua → lượt hàng loạt để sau, không thử dồn


def _hdc_vua_loi(r, nay) -> bool:
    """Dòng vừa tự tải HỎNG (lỗi thật, đã tính lượt) trong 10 phút qua. Dòng bị cổng tạm ngưng («⏳ …») không tính."""
    tl = getattr(r, "tai_luc", None)
    return bool(getattr(r, "tai_tt", None) == "LOI" and tl is not None
                and not str(getattr(r, "tai_ghi_chu", None) or "").startswith("⏳")
                and 0 <= (nay - tl).total_seconds() < _HDC_VUA_LOI_S)


def _hdc_cung_so(a, b) -> bool:
    """Hai số hóa đơn là một (bỏ số 0 đầu, hoa/thường; «1C26TTT-277» coi như «277»)."""
    a, b = _hdc_so_hd_chuan(a), _hdc_so_hd_chuan(b)
    return bool(a and b) and (a == b or a.endswith(b) or b.endswith(a))


def _hdc_tep(db, ids) -> dict:
    """{id dòng chờ: [{id, ten_file, loai}]} — file hóa đơn đã tự tải."""
    from ..models import TepDinhKem
    ra = {}
    ids = [i for i in ids if i]
    if not ids:
        return ra
    for t in (db.query(TepDinhKem).filter(TepDinhKem.doi_tuong == _HDC_TEP_DT, TepDinhKem.doi_tuong_id.in_(ids))
              .order_by(TepDinhKem.id).all()):
        ra.setdefault(t.doi_tuong_id, []).append({"id": t.id, "ten_file": t.ten_file, "loai": t.loai})
    return ra


def _hdc_tu_tai(db, r, nd_id=None, thu=False, phien=None, ncc_theo_mst=None) -> dict:
    """⬇ TỰ TẢI hóa đơn của MỘT dòng chờ theo link / mã tra cứu (app/hddt_tai_ve.py), rồi:
      • XML chuẩn cơ quan thuế → đọc THẲNG theo thẻ (không AI, không sai số); chỉ có PDF → AI đọc khi dòng còn thiếu số liệu;
      • file là hóa đơn SỐ KHÁC / bên bán khác → không dùng, không lưu, ghi lý do;
      • điền tiền khi dòng đang 0 đ / tiền đáng ngờ — KHÔNG ghi đè tiền hợp lệ (kế toán có thể đã sửa tay), lệch thì chỉ cảnh báo;
      • lưu file kèm dòng (tep_dinh_kem · KT_HDC) để mở xem ngay trong app.
    `thu=True`: chỉ thử tải + đọc, KHÔNG ghi gì. Không commit — nơi gọi commit."""
    import re as _re
    from ..hddt_tai_ve import tai_hoa_don, doc_xml_hoa_don
    from ..luu_tru import luu as _luu, xoa as _xoa_kho
    from ..models import TepDinhKem, NhaCungCap
    from ..nhac_viec_service import gio_hien_tai
    if not (r.link_tra_cuu or r.ma_tra_cuu):
        return {"ok": False, "id": r.id, "ho_tro": False, "ly_do": "Dòng này không có link / mã tra cứu để tải",
                "da_thu": [], "tep": [], "dien_tien": False}
    kq = tai_hoa_don(r.link_tra_cuu, r.ma_tra_cuu, r.tu_email, phien=phien)
    ra = {"ok": kq["ok"], "id": r.id, "cong": kq.get("cong"), "ho_tro": kq["ho_tro"], "ly_do": kq["ly_do"], "da_thu": kq["da_thu"],
          "tep": [{"loai": t["loai"], "kb": max(1, round(len(t["data"]) / 1024))} for t in kq["tep"]],
          "dien_tien": False, "nguon": None, "canh_bao": None,
          "tam_ngung": bool(kq.get("tam_ngung")), "cho_s": kq.get("cho_s")}
    xml = next((t for t in kq["tep"] if t["loai"] == "xml"), None)
    pdf = next((t for t in kq["tep"] if t["loai"] == "pdf"), None)
    info, nguon = None, None
    if xml is not None:
        try:
            info = doc_xml_hoa_don(xml["data"])              # dạng chuẩn cơ quan thuế hoặc dạng riêng của MISA
        except Exception as e:                               # noqa: BLE001 — XML hỏng / có DTD: giữ file, không lấy số liệu
            info, ra["canh_bao"] = None, f"không đọc được file XML ({str(e)[:100]})"
        if info:
            nguon = "XML"
        elif ra["canh_bao"] is None:
            ra["canh_bao"] = "file XML tải về không theo dạng hóa đơn app biết đọc — mở file kiểm tra"
    # số hóa đơn của dòng mà KHÔNG có chữ số nào (AI đọc nhầm chữ trong thư, vd «oice») = coi như chưa có số
    so_dong = r.so_hoa_don if _re.search(r"\d", str(r.so_hoa_don or "")) else None
    con_thieu = _hdc_tien_nghi(r) or not so_dong or r.ngay_hd is None
    if info is None and pdf is not None and not thu and r.trang_thai == "CHO_XAC_NHAN" and con_thieu:
        from ..ai_gateway import doc_hoa_don_tep
        i2 = doc_hoa_don_tep(pdf["data"], "application/pdf", "hoa_don.pdf")
        if i2:
            info = {k: i2.get(k) for k in ("ncc_ten", "so_hoa_don", "ngay", "so_tien", "tien_truoc_thue", "tien_thue", "mo_ta")}
            nguon = "PDF"
    ra["nguon"] = nguon
    lech = None
    if info:
        mst_f, mst_r = (info.get("ncc_mst") or ""), (getattr(r, "ncc_mst", None) or "").replace("-", "").strip()
        if info.get("so_hoa_don") and so_dong and not _hdc_cung_so(info["so_hoa_don"], so_dong):
            lech = f"file tải về là hóa đơn số {info['so_hoa_don']}, dòng này ghi số {so_dong}"
        elif mst_f and mst_r and mst_f != mst_r:
            lech = f"file tải về của bên bán MST {mst_f}, dòng này ghi MST {mst_r}"
        ra["doc"] = {k: info.get(k) for k in ("ncc_ten", "ncc_mst", "so_hoa_don", "ky_hieu", "ngay", "so_tien",
                                              "tien_truoc_thue", "tien_thue")}
    if lech:
        ra.update(ok=False, ly_do=lech)
    if thu:
        return ra
    if ra["tam_ngung"]:
        # cổng đang giới hạn số lần gọi / nghẽn (HTTP 429 …): không phải lỗi của hóa đơn → KHÔNG tính lượt thử, giữ nguyên trạng thái tải
        r.tai_luc = gio_hien_tai()
        r.tai_ghi_chu = ("⏳ " + (ra["ly_do"] or "cổng tạm ngưng phục vụ"))[:300]
        return ra
    r.tai_lan = int(getattr(r, "tai_lan", 0) or 0) + 1
    r.tai_luc = gio_hien_tai()
    if not ra["ok"]:
        r.tai_tt = "LOI" if ra["ho_tro"] else "KHONG_HT"
        r.tai_ghi_chu = (ra["ly_do"] or "không tải được")[:300]
        return ra
    # ---- điền số liệu (chỉ dòng còn chờ) ----
    if info and r.trang_thai == "CHO_XAC_NHAN":
        tong, truoc, thue = (float(info.get(k) or 0) for k in ("so_tien", "tien_truoc_thue", "tien_thue"))
        if tong <= 0 and truoc > 0:
            tong = truoc + thue
        if tong > 0:
            if truoc <= 0:
                truoc = (tong - thue) if 0 < thue < tong else round(tong / 1.08)
            ts = round((tong - truoc) / truoc * 100) if truoc > 0 else 8
            ts = ts if 0 <= ts <= 20 else 8
            nhan = "file XML tải từ cổng HĐĐT" if nguon == "XML" else "AI đọc file PDF tải từ cổng HĐĐT"
            if _hdc_tien_nghi(r):
                r.tong_tien, r.tien_truoc_thue = Decimal(str(int(round(tong)))), Decimal(str(int(round(truoc))))
                r.thue_suat = Decimal(str(int(ts)))
                r.mo_ta = (f"📄 tiền theo {nhan} · " + str(r.mo_ta or "").replace("⚠ VAT ước 8% từ tổng — kiểm tra lại · ", ""))[:300]
                r.nguon_doc = nguon
                ra["dien_tien"] = True
            elif abs(float(r.tong_tien or 0) - tong) > 1000:
                ra["canh_bao"] = (f"file ghi tổng {tong:,.0f} đ, dòng đang {float(r.tong_tien or 0):,.0f} đ — chưa đổi, "
                                  "kiểm tra lại").replace(",", ".")
            elif nguon == "XML" and "⚠ VAT ước 8% từ tổng" in str(r.mo_ta or ""):
                # tổng khớp, trước đây VAT chỉ ƯỚC → lấy tiền trước thuế + thuế suất thật từ XML
                r.tien_truoc_thue, r.thue_suat = Decimal(str(int(round(truoc)))), Decimal(str(int(ts)))
                r.mo_ta = ("📄 VAT theo file XML tải từ cổng HĐĐT · "
                           + str(r.mo_ta or "").replace("⚠ VAT ước 8% từ tổng — kiểm tra lại · ", ""))[:300]
        if not so_dong and info.get("so_hoa_don"):
            r.so_hoa_don = str(info["so_hoa_don"])[:60]
        if r.ngay_hd is None and info.get("ngay"):
            try:
                r.ngay_hd = date.fromisoformat(str(info["ngay"])[:10])
            except ValueError:
                pass
        if info.get("ky_hieu") and not getattr(r, "ky_hieu", None):
            r.ky_hieu = str(info["ky_hieu"])[:20]
        if info.get("ncc_mst") and not getattr(r, "ncc_mst", None):
            r.ncc_mst = str(info["ncc_mst"])[:20]
        if not r.ncc_ten and info.get("ncc_ten"):
            r.ncc_ten = str(info["ncc_ten"])[:200]
        if not r.mo_ta and info.get("mo_ta"):
            r.mo_ta = str(info["mo_ta"])[:300]
        if not r.nha_cung_cap_id and info.get("ncc_mst"):
            nid = (ncc_theo_mst or {}).get(info["ncc_mst"])
            if nid is None and ncc_theo_mst is None:
                for n in db.query(NhaCungCap).filter(NhaCungCap.ma_so_thue.isnot(None)).all():
                    if (n.ma_so_thue or "").replace("-", "").strip() == info["ncc_mst"] and not _la_cong_ty_minh(n.ten):
                        nid = n.id
                        break
            if nid:
                r.nha_cung_cap_id = nid
    # ---- lưu file kèm dòng ----
    so_ten = _re.sub(r"[^0-9A-Za-z_-]", "", str(r.so_hoa_don or "")) or f"dong{r.id}"      # r.so_hoa_don lúc này đã lấy từ file nếu trước đó sai
    kh_ten = _re.sub(r"[^0-9A-Za-z_-]", "", str(getattr(r, "ky_hieu", None) or ""))
    for t in kq["tep"]:
        loai = "HDDT_XML" if t["loai"] == "xml" else "HDDT_PDF"
        ten = f"HD_{so_ten}{('_' + kh_ten) if kh_ten else ''}.{t['loai']}"
        ref = _luu(t["data"], "hoa_don_cho", r.id, ten, t["content_type"])
        cu = db.query(TepDinhKem).filter_by(doi_tuong=_HDC_TEP_DT, doi_tuong_id=r.id, loai=loai).first()
        if cu is not None:
            try:
                _xoa_kho(cu.duong_dan)
            except Exception:
                pass
            cu.ten_file, cu.duong_dan, cu.kich_thuoc, cu.content_type = ten, ref, len(t["data"]), t["content_type"]
        else:
            db.add(TepDinhKem(doi_tuong=_HDC_TEP_DT, doi_tuong_id=r.id, loai=loai, ten_file=ten, duong_dan=ref,
                              kich_thuoc=len(t["data"]), content_type=t["content_type"]))
    r.tai_tt = "OK"
    ten_cong = {"MISA": "MISA meInvoice", "EASYINVOICE": "EasyInvoice"}.get(kq.get("cong") or "", "cổng HĐĐT")
    r.tai_ghi_chu = ("Đã tải " + " + ".join(t["loai"].upper() for t in kq["tep"]) + f" từ {ten_cong}"
                     + (f" · ⚠ {ra['canh_bao']}" if ra.get("canh_bao") else ""))[:300]
    ghi_audit(db, nd_id, "TU_TAI_HDC", "kt_hoa_don_cho", r.id,
              moi={"tep": [t["loai"] for t in kq["tep"]], "nguon": nguon, "dien_tien": ra["dien_tien"],
                   "tong": float(r.tong_tien or 0)})
    return ra


@router.post("/hoa-don-cho/tu-tai")
def tu_tai_hoa_don_cho_loat(toi_da: int = 10, db: Session = Depends(get_db),
                            nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """⬇ Tự tải hóa đơn cho các dòng CHỜ có link / mã tra cứu mà chưa có file — dòng thiếu tiền làm trước.
    Mỗi lần gọi ≤ `toi_da` dòng và ≤ 50 giây (Render cắt request ~100 giây); `con_lai` > 0 thì giao diện gọi tiếp.
    Gọi THƯA theo từng cổng (`_HDC_NGHI_CONG`). Cổng báo giới hạn số lần gọi (HTTP 429 …) → ngưng cổng đó trong lượt này,
    dòng KHÔNG bị tính lỗi, trả `tam_ngung` + `cho_s` để giao diện nghỉ rồi gọi tiếp. Dòng vừa lỗi thật trong 10 phút qua
    để lượt sau (`de_sau`) — không thử dồn 3 lần liền."""
    import time as _t
    from ..models import KtHoaDonCho
    from ..nhac_viec_service import gio_hien_tai
    nay = gio_hien_tai()
    tat_ca = [r for r in db.query(KtHoaDonCho).filter_by(trang_thai="CHO_XAC_NHAN").order_by(KtHoaDonCho.id.desc()).all()
              if _hdc_can_tu_tai(r)]
    ds = [r for r in tat_ca if not _hdc_vua_loi(r, nay)]
    ds.sort(key=lambda r: (not _hdc_tien_nghi(r), -r.id))
    toi_da = max(1, min(int(toi_da or 10), 15))
    t0 = _t.monotonic()
    kq = {"da_xet": 0, "tai_duoc": 0, "dien_tien": 0, "loi": 0, "khong_ho_tro": 0, "chi_tiet": []}
    ngung, lien_loi, lan_cuoi = {}, {}, {}                  # cổng tạm ngưng → giây nên chờ · số dòng hỏng kết nối liên tiếp · lúc gọi cuối
    for r in ds:
        if kq["da_xet"] >= toi_da or _t.monotonic() - t0 > 50:
            break
        cong = _hdc_cong_tai(r)
        if cong in ngung:
            continue
        nghi = _HDC_NGHI_CONG.get(cong, 1.0) - (_t.monotonic() - lan_cuoi[cong]) if cong in lan_cuoi else 0
        if nghi > 0:
            _t.sleep(nghi)                                  # không dồn dập lên cổng HĐĐT
        try:
            k = _hdc_tu_tai(db, r, nd.id)
        except Exception as e:                                           # noqa: BLE001 — một dòng hỏng không làm hỏng cả lượt
            db.rollback()
            k = {"ok": False, "ho_tro": True, "ly_do": f"{type(e).__name__}: {str(e)[:80]}", "dien_tien": False}
        else:
            db.commit()
        lan_cuoi[cong] = _t.monotonic()
        if k.get("tam_ngung"):
            ngung[cong] = int(k.get("cho_s") or 60)
            continue                                        # không tính là một dòng đã xét
        kq["da_xet"] += 1
        kq["tai_duoc"] += 1 if k["ok"] else 0
        kq["dien_tien"] += 1 if k.get("dien_tien") else 0
        kq["loi"] += 1 if (not k["ok"] and k.get("ho_tro")) else 0
        kq["khong_ho_tro"] += 1 if (not k["ok"] and not k.get("ho_tro")) else 0
        kq["chi_tiet"].append({"id": r.id, "so_hoa_don": r.so_hoa_don, "ok": k["ok"], "ly_do": k.get("ly_do"),
                               "canh_bao": k.get("canh_bao")})
        # cầu chì: 3 dòng liên tiếp của một cổng hỏng ở tầng kết nối («lỗi: …») → coi như cổng có sự cố, ngưng cổng trong lượt này
        lien_loi[cong] = lien_loi.get(cong, 0) + 1 if (not k["ok"] and str(k.get("ly_do") or "").startswith("lỗi:")) else 0
        if lien_loi[cong] >= 3:
            ngung[cong] = 60
    kq["tam_ngung"] = sorted(ngung)
    kq["cho_s"] = max(30, min(300, max(ngung.values()))) if ngung else 0
    kq["con_lai"] = max(0, len(ds) - kq["da_xet"])
    kq["de_sau"] = len(tat_ca) - len(ds)
    return kq


@router.post("/hoa-don-cho/{hdc_id}/tu-tai")
def tu_tai_hoa_don_cho(hdc_id: int, thu: bool = False, db: Session = Depends(get_db),
                       nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """⬇ Tự tải hóa đơn của MỘT dòng theo link / mã tra cứu (bấm tay — thử lại được dù trước đó đã lỗi).
    `thu=1`: chỉ thử tải + đọc, không ghi gì (để soi cổng trả gì)."""
    from ..models import KtHoaDonCho
    r = db.get(KtHoaDonCho, hdc_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn chờ")
    if not (r.link_tra_cuu or r.ma_tra_cuu):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dòng này không có link / mã tra cứu — tải file tay rồi bấm 📎 AI đọc")
    k = _hdc_tu_tai(db, r, nd.id, thu=bool(thu))
    if not thu:
        db.commit()
    k["tong_tien"], k["tien_truoc_thue"] = float(r.tong_tien or 0), float(r.tien_truoc_thue or 0)
    k["so_hoa_don"] = r.so_hoa_don
    return k


@router.get("/hoa-don-cho/tep/{tep_id}")
def tai_tep_hoa_don_cho(tep_id: int, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Mở / tải file hóa đơn (XML / PDF) app đã tự tải cho một dòng hàng chờ."""
    from ..luu_tru import phan_hoi_tai, ton_tai
    from ..models import TepDinhKem
    t = db.get(TepDinhKem, tep_id)
    if t is None or t.doi_tuong != _HDC_TEP_DT or not ton_tai(t.duong_dan):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy tệp")
    return phan_hoi_tai(t.duong_dan, t.ten_file, t.content_type)


@router.post("/hoa-don-cho/{hdc_id}/doc-tep")
def doc_tep_hoa_don_cho(hdc_id: int, file: UploadFile = File(...),
                        db: Session = Depends(get_db),
                        nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """📎 Kế toán tải file hóa đơn (PDF/XML/ảnh) lấy từ link tra cứu — AI đọc, điền tiền."""
    from ..models import KtHoaDonCho
    from ..ai_gateway import doc_hoa_don_tep
    r = db.get(KtHoaDonCho, hdc_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn chờ")
    if r.trang_thai == "DA_GHI":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Hóa đơn đã ghi — không sửa được nữa")
    data = file.file.read()
    if not data or len(data) > 8 * 1024 * 1024:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File trống hoặc lớn hơn 8MB")
    info = doc_hoa_don_tep(data, file.content_type or "", file.filename or "")
    if not info:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "AI không đọc được file này — kiểm tra lại file hóa đơn")
    tong = float(info.get("so_tien") or 0)
    truoc = float(info.get("tien_truoc_thue") or 0)
    thue = float(info.get("tien_thue") or 0)
    if not truoc and tong:
        truoc = round(tong / 1.08)
        thue = tong - truoc
    ts = round(thue / truoc * 100) if truoc > 0 and thue > 0 else int(float(r.thue_suat or 8))
    if truoc > 0:
        r.tien_truoc_thue = Decimal(str(int(truoc)))
        r.thue_suat = Decimal(str(int(ts)))
        r.tong_tien = Decimal(str(int(tong))) if tong else Decimal(str(round(truoc * (1 + ts / 100))))
    if info.get("so_hoa_don") and not r.so_hoa_don:
        r.so_hoa_don = str(info["so_hoa_don"])[:60]
    if info.get("ncc_ten") and not r.ncc_ten:
        r.ncc_ten = str(info["ncc_ten"])[:200]
    if info.get("ngay"):
        try:
            r.ngay_hd = date.fromisoformat(str(info["ngay"])[:10])
        except Exception:
            pass
    if info.get("mo_ta") and not r.mo_ta:
        r.mo_ta = str(info["mo_ta"])[:300]
    tk2 = str(info.get("tk_chi_phi") or "")
    if tk2 in ("632", "642", "641", "627"):
        r.tk_chi_phi = tk2
    ghi_audit(db, nd.id, "AI_DOC_TEP_HDC", "kt_hoa_don_cho", r.id,
              moi={"file": file.filename, "truoc": truoc, "tong": float(r.tong_tien or 0)})
    db.commit()
    return {"ok": True, "doc_duoc_tien": truoc > 0,
            "tien_truoc_thue": float(r.tien_truoc_thue or 0),
            "thue_suat": float(r.thue_suat or 8), "tong_tien": float(r.tong_tien or 0),
            "so_hoa_don": r.so_hoa_don, "ngay_hd": str(r.ngay_hd) if r.ngay_hd else None}


@router.post("/hoa-don-cho/{hdc_id}/tao-ncc")
def tao_ncc_tu_hoa_don_cho(hdc_id: int, db: Session = Depends(get_db),
                           nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """➕ Tạo nhanh hồ sơ Nhà cung cấp từ tên AI đọc + email người gửi, gắn vào hóa đơn chờ."""
    from ..models import KtHoaDonCho, NhaCungCap
    r = db.get(KtHoaDonCho, hdc_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn chờ")
    if r.nha_cung_cap_id:
        return {"ok": True, "nha_cung_cap_id": r.nha_cung_cap_id, "moi": False}
    ten = (r.ncc_ten or "").strip()
    if not ten:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "AI chưa đọc được tên NCC — vào mục Nhà cung cấp tạo hồ sơ thủ công")
    if _la_cong_ty_minh(ten):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Tên AI đọc là CHÍNH CÔNG TY MÌNH — đây là hóa đơn BÁN gửi khách qua cổng HĐĐT, "
                            "không phải hóa đơn mua. Bấm 📤 Chuyển sang HĐ bán.")
    ds_ncc = db.query(NhaCungCap).all()
    m = _khop_ncc(ds_ncc, ten, r.tu_email)
    if m:
        r.nha_cung_cap_id = m
        db.commit()
        return {"ok": True, "nha_cung_cap_id": m, "moi": False}
    n = NhaCungCap(ten=ten[:200], email=(r.tu_email or "")[:120] or None,
                   ghi_chu=("Tạo tự động từ email hóa đơn " + (r.so_hoa_don or "")).strip())
    db.add(n)
    db.flush()
    r.nha_cung_cap_id = n.id
    ghi_audit(db, nd.id, "TAO_NCC_TU_EMAIL", "nha_cung_cap", n.id,
              moi={"ten": ten, "email": r.tu_email, "hoa_don_cho_id": r.id})
    db.commit()
    return {"ok": True, "nha_cung_cap_id": n.id, "moi": True}


from pydantic import BaseModel as _BM_hdc


class HdBanSua(_BM_hdc):
    don_hang_id: int | None = None      # 0 = bỏ gắn đơn hàng
    khach_hang_id: int | None = None    # chỉ đổi khi > 0
    dien_giai: str | None = None


class HdMuaSua(_BM_hdc):
    don_hang_id: int | None = None      # 0 = bỏ gắn đơn hàng
    tk_chi_phi: str | None = None
    dien_giai: str | None = None


class KtHdcSua(_BM_hdc):
    nha_cung_cap_id: int | None = None
    ncc_ten: str | None = None
    so_hoa_don: str | None = None
    ngay_hd: date | None = None
    tien_truoc_thue: Decimal | None = None
    thue_suat: Decimal | None = None
    mo_ta: str | None = None
    tk_chi_phi: str | None = None
    don_hang_id: int | None = None
    don_mua_id: int | None = None      # mig 141: 0 = bỏ liên kết PO


@router.put("/hoa-don-cho/{h_id}")
def sua_hoa_don_cho(h_id: int, data: KtHdcSua, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    from ..models import KtHoaDonCho
    r = db.get(KtHoaDonCho, h_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy")
    if r.trang_thai == "DA_GHI":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đã ghi vào bảng Hóa đơn — không sửa được nữa")
    if data.nha_cung_cap_id is not None:
        r.nha_cung_cap_id = data.nha_cung_cap_id or None
    if data.ncc_ten is not None:
        r.ncc_ten = data.ncc_ten.strip()[:200] or None
    if data.so_hoa_don is not None:
        r.so_hoa_don = data.so_hoa_don.strip()[:60] or None
    if data.ngay_hd is not None:
        r.ngay_hd = data.ngay_hd
    if data.tien_truoc_thue is not None:
        r.tien_truoc_thue = data.tien_truoc_thue
    if data.thue_suat is not None:
        r.thue_suat = data.thue_suat
    if data.mo_ta is not None:
        r.mo_ta = data.mo_ta.strip()[:300] or None
    if data.tk_chi_phi is not None and data.tk_chi_phi in ("632", "642", "641", "627"):
        r.tk_chi_phi = data.tk_chi_phi
    if data.don_hang_id is not None:
        r.don_hang_id = data.don_hang_id or None
    if data.don_mua_id is not None:                                    # 🔗 mig 141: kế toán chọn / bỏ PO
        if data.don_mua_id:
            from ..models import DonMua as _DMs
            _dm = db.get(_DMs, data.don_mua_id)
            if _dm is None or (r.nha_cung_cap_id and _dm.nha_cung_cap_id != r.nha_cung_cap_id):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "PO không tồn tại hoặc không thuộc nhà cung cấp này")
            if r.don_mua_id != _dm.id:
                r.don_mua_id, r.po_khop = _dm.id, "TAY"
            if not r.don_hang_id:
                r.don_hang_id = _po_don_hang_id(db, _dm)
        else:
            r.don_mua_id, r.po_khop = None, "BO"
    elif r.don_mua_id and r.nha_cung_cap_id:                            # đổi NCC → PO cũ khác NCC thì bỏ liên kết
        from ..models import DonMua as _DMs
        _dm = db.get(_DMs, r.don_mua_id)
        if _dm is None or _dm.nha_cung_cap_id != r.nha_cung_cap_id:
            r.don_mua_id, r.po_khop = None, None
    r.tong_tien = (Decimal(r.tien_truoc_thue or 0) *
                   (1 + Decimal(r.thue_suat or 0) / 100)).quantize(Decimal("1"))
    ghi_audit(db, nd.id, "SUA_HD_CHO", "kt_hoa_don_cho", r.id,
              moi={"so_hoa_don": r.so_hoa_don, "truoc": float(r.tien_truoc_thue or 0),
                   "ts": float(r.thue_suat or 0), "ncc": r.nha_cung_cap_id})
    db.commit()
    return {"ok": True, "tong_tien": float(r.tong_tien)}


@router.post("/hoa-don-cho/{h_id}/ghi")
def ghi_hoa_don_cho(h_id: int, tao_cong_no: bool = False, hach_toan: bool = True,
                    bo_qua_trung: bool = False,
                    db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """XÁC NHẬN: chính thức tạo HÓA ĐƠN MUA (chứng từ + hạch toán + chi phí theo mã).
    🔒 KHÔNG sinh công nợ — công nợ phải trả đi 1 CHIỀU từ mục NCC (nhận hàng PO /
    nhập ngoài) sang kế toán, tránh 'đã chi nhưng vẫn treo nợ'. tao_cong_no bị bỏ qua.
    Có chốt CHỐNG GHI TRÙNG chi phí: (a) cùng email đã ghi bên Chi phí vận hành cho thuê;
    (b) đã có hóa đơn MUA cùng NCC cùng số tiền (thường là hóa đơn tự sinh khi nhận hàng PO)."""
    from ..models import KtHoaDonCho, HoaDon as _HD, CtHoaDonDauVao as _CT
    r = db.query(KtHoaDonCho).filter_by(id=h_id).with_for_update().first()
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy")
    if r.trang_thai == "DA_GHI":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Hóa đơn này đã ghi rồi")
    if not r.nha_cung_cap_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chọn nhà cung cấp (khớp hồ sơ NCC) trước khi ghi")
    _nccx = db.get(NhaCungCap, r.nha_cung_cap_id)
    if _la_cong_ty_minh(r.ncc_ten) or (_nccx is not None and _la_cong_ty_minh(_nccx.ten)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Hóa đơn này do CHÍNH CÔNG TY phát hành (hóa đơn BÁN gửi khách qua cổng HĐĐT) — "
                            "không ghi thành hóa đơn MUA. Bấm 📤 Chuyển sang HĐ bán.")
    if float(r.tien_truoc_thue or 0) <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tiền trước thuế phải lớn hơn 0")
    # trùng số hóa đơn CÙNG NCC → chặn cứng (2 NCC khác nhau trùng số là chuyện bình thường)
    if r.so_hoa_don and db.query(_HD).filter_by(so=r.so_hoa_don,
                                                nha_cung_cap_id=r.nha_cung_cap_id).first():
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Số hóa đơn '{r.so_hoa_don}' của NCC này đã có trong bảng Hóa đơn — trùng.")
    # 🔗 mig 141: PO gợi ý / kế toán chọn — phải cùng NCC; PO đã có hóa đơn nháp HDM-… cùng tiền → điền số thật vào nháp
    from ..models import DonMua as _DMg
    from ..lai_lo_ma import so_hd_chuan as _shc
    from .ncc import _ma_ban_hang_po, _trung_hoa_don_ncc, _bao_trung_hoa_don
    dm = db.get(_DMg, r.don_mua_id) if r.don_mua_id else None
    if dm is not None and dm.nha_cung_cap_id != r.nha_cung_cap_id:
        dm = None
    hd_nhap = _hd_nhap_cua_po(db, dm, r.tong_tien) if dm is not None else None
    so_moi = (r.so_hoa_don or "").strip()
    # 🛡 CHỐNG GHI TRÙNG CHI PHÍ — kế toán xác nhận rõ ràng mới được bỏ qua
    if not bo_qua_trung:
        canh = []
        if r.message_id:
            ct = (db.query(_CT).filter_by(message_id=r.message_id)
                  .filter(_CT.trang_thai == "DA_GHI").first())
            if ct is not None:
                canh.append("email này ĐÃ GHI vào Chi phí vận hành dự án cho thuê "
                            f"(HĐ {ct.so_hoa_don or '—'}, {float(ct.so_tien or 0):,.0f}đ) — ghi tiếp sẽ đếm chi phí 2 lần")
        nghi = None
        for _h in (db.query(_HD).filter(_HD.loai == "MUA",
                                        _HD.nha_cung_cap_id == r.nha_cung_cap_id,
                                        _HD.tong_tien == Decimal(str(int(float(r.tong_tien or 0)))))
                   .order_by(_HD.id.desc()).all()):
            if hd_nhap is None or _h.id != hd_nhap.id:      # hóa đơn nháp của PO đang gắn thì KHÔNG phải trùng — sẽ điền số thật vào
                nghi = _h
                break
        if nghi is not None:
            canh.append(f"đã có hóa đơn MUA '{nghi.so}' cùng NCC cùng số tiền "
                        f"{float(nghi.tong_tien or 0):,.0f}đ (có thể là hóa đơn tự sinh khi nhận hàng PO)")
        _cpv = _cp_vh_cung_khoan(db, r.so_hoa_don, r.tong_tien)
        if _cpv is not None and _cpv.hoa_don_id is None:
            canh.append(f"hóa đơn số {r.so_hoa_don} ({float(_cpv.so_tien or 0):,.0f}đ) ĐÃ GHI ở Chi phí vận hành cho thuê "
                        f"(mã {_cpv.ma_ban_hang}) — ghi tiếp hệ thống sẽ NỐI hai bản ghi, không tính 2 lần")
        if dm is not None and hd_nhap is None:
            _nhaps = _hd_nhap_cua_po(db, dm)
            if _nhaps:
                canh.append(f"PO {dm.so or dm.id} đã có hóa đơn nháp {', '.join(str(h.so) for h in _nhaps[:3])} tự sinh khi nhận hàng "
                            f"nhưng KHÁC tiền ({float(r.tong_tien or 0):,.0f}đ) — ghi tiếp sẽ tính chi phí 2 lần; nên sửa số hóa đơn nháp ở bảng Hóa đơn")
        if dm is not None and so_moi and _shc(so_moi) != _shc(dm.so_hoa_don):
            _tr = _trung_hoa_don_ncc(db, r.nha_cung_cap_id, _shc(so_moi), bo_po_id=dm.id)
            if _tr:
                canh.append(_bao_trung_hoa_don(so_moi, _tr))
        if canh:
            raise HTTPException(status.HTTP_409_CONFLICT, "⚠TRÙNG: " + "; ".join(canh))
    so_nhap_cu = None
    if hd_nhap is not None:
        # ✏️ PO đã có hóa đơn nháp HDM-… cùng tiền → điền SỐ THẬT + ngày + TK + mã vào hóa đơn nháp (KHÔNG tạo hóa đơn thứ hai)
        so_nhap_cu = hd_nhap.so
        if so_moi:
            hd_nhap.so = so_moi[:40]
        if r.ngay_hd:
            hd_nhap.ngay = r.ngay_hd
        if getattr(r, "tk_chi_phi", None):
            hd_nhap.tk_chi_phi = r.tk_chi_phi
        if not hd_nhap.don_hang_id and r.don_hang_id:
            hd_nhap.don_hang_id = r.don_hang_id
        hd_nhap.dien_giai = ((hd_nhap.dien_giai or "") + f" · HĐ {so_moi or '—'} từ email")[:200]
        if hach_toan and not hd_nhap.da_hach_toan:
            hach_toan_hoa_don_mua(db, hd_nhap)
            hd_nhap.da_hach_toan = True
            hd_nhap.trang_thai = "DA_HACH_TOAN"
        r.trang_thai = "DA_GHI"
        r.hoa_don_id = hd_nhap.id
        kq = {"id": hd_nhap.id, "so": hd_nhap.so}
    else:
        data = HoaDonVao(loai="MUA", nha_cung_cap_id=r.nha_cung_cap_id,
                         so=r.so_hoa_don or None, ngay=r.ngay_hd,
                         don_hang_id=getattr(r, "don_hang_id", None),
                         tk_chi_phi=(getattr(r, "tk_chi_phi", None) or None),
                         tien_truoc_thue=Decimal(r.tien_truoc_thue or 0),
                         thue_suat=Decimal(r.thue_suat or 8),
                         dien_giai=(r.mo_ta or f"Hóa đơn email {r.tu_email or ''}")[:200] or None,
                         tao_cong_no=False, hach_toan_luon=hach_toan)
        r.trang_thai = "DA_GHI"          # đặt TRƯỚC khi tạo — cùng 1 commit với hóa đơn, hết khe hở ghi đúp
        kq = tao_hoa_don(data, db, nd)
        r.hoa_don_id = (kq or {}).get("id") if isinstance(kq, dict) else None
    # 🔗 NỐI với chi phí vận hành cho thuê cùng khoản (đã ghi từ email bên Cho thuê) → không tính chi phí 2 lần
    _cpv = _cp_vh_cung_khoan(db, r.so_hoa_don, r.tong_tien) if r.hoa_don_id else None
    if _cpv is not None and _cpv.hoa_don_id is None:
        _cpv.hoa_don_id = r.hoa_don_id
        _hdm = db.get(HoaDon, r.hoa_don_id)
        if _hdm is not None and not _hdm.don_hang_id and _cpv.don_hang_id:
            _hdm.don_hang_id = _cpv.don_hang_id      # hóa đơn MUA chưa gắn mã → nhận mã của khoản vận hành
    # 🔗 mig 141: GHI LAN lên PO + công nợ phải trả của PO — PO hết «chưa có hóa đơn»; PO chưa gắn mã → nhận mã của hóa đơn
    po_kq = None
    if dm is not None:
        s_cu = str(dm.so_hoa_don or "").strip()
        ghi_so = bool(so_moi) and (not s_cu or s_cu.upper().startswith("HDM-"))
        if ghi_so:
            dm.so_hoa_don = so_moi[:60]
        n_cn = 0
        for cn in db.query(CongNo).filter(CongNo.don_mua_id == dm.id).all():
            if so_moi and (not str(cn.so_ct or "").strip() or str(cn.so_ct).upper().startswith("HDM-")):
                cn.so_ct = so_moi[:60]
                n_cn += 1
            if cn.hoa_don_id is None and r.hoa_don_id:
                cn.hoa_don_id = r.hoa_don_id
        _hdo = db.get(HoaDon, r.hoa_don_id) if r.hoa_don_id else None
        if _hdo is not None:
            if not _hdo.don_hang_id and dm.don_hang_id:
                _hdo.don_hang_id = dm.don_hang_id
            elif not dm.don_hang_id and _hdo.don_hang_id:
                dm.don_hang_id = _hdo.don_hang_id
        po_kq = {"id": dm.id, "so": dm.so or f"PO-{dm.id}", "ghi_so_hd": ghi_so, "cong_no": n_cn,
                 "ma": _ma_ban_hang_po(db, dm), "noi_hd_nhap": so_nhap_cu}
    ghi_audit(db, nd.id, "GHI_HD_EMAIL_MUA", "kt_hoa_don_cho", r.id,
              moi={"hoa_don_id": r.hoa_don_id, "tong": float(r.tong_tien or 0),
                   "bo_qua_canh_bao_trung": bool(bo_qua_trung), "po": po_kq, "hd_nhap_cu": so_nhap_cu})
    db.commit()
    return {"ok": True, "hoa_don_id": r.hoa_don_id,
            "so": (kq or {}).get("so") if isinstance(kq, dict) else r.so_hoa_don,
            "po": po_kq, "noi_hd_nhap": so_nhap_cu}


@router.get("/hoa-don-cho/{h_id}/po-ung-vien")
def hdc_po_ung_vien(h_id: int, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """🔗 mig 141: PO của NCC (hồ sơ / gợi ý) để kế toán chọn khi Ghi — đánh dấu PO khớp số HĐ / tiền, PO đã có HĐ thật,
    PO có hóa đơn nháp HDM-…; PO trong 400 ngày (PO đang gắn thì luôn có)."""
    from ..models import KtHoaDonCho, NhaCungCap, DonMua as _DMu
    from ..lai_lo_ma import so_hd_chuan, LECH_TRUNG
    from .ncc import _ma_ban_hang_po
    from datetime import timedelta as _td
    r = db.get(KtHoaDonCho, h_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy")
    ncc_id = r.nha_cung_cap_id or _khop_ncc(db.query(NhaCungCap).all(), r.ncc_ten or "", r.tu_email)
    if not ncc_id:
        return {"ncc_id": None, "don_mua_id": r.don_mua_id, "po": []}
    so, tong, truoc = so_hd_chuan(r.so_hoa_don), float(r.tong_tien or 0), float(r.tien_truoc_thue or 0)
    moc = date.today() - _td(days=400)
    out = []
    for p in (db.query(_DMu).filter(_DMu.nha_cung_cap_id == ncc_id, _DMu.trang_thai != "TU_CHOI")
              .order_by(_DMu.id.desc()).all()):
        if p.ngay and p.ngay < moc and p.id != r.don_mua_id:
            continue
        s_po = str(p.so_hoa_don or "").strip()
        hd_that = bool(s_po) and not s_po.upper().startswith("HDM-")
        khop = None
        if so and hd_that and so_hd_chuan(s_po) == so:
            khop = "SO_HD"
        elif not hd_that and tong > 0 and abs(float(p.tong_tien or 0) - tong) <= LECH_TRUNG:
            khop = "TIEN"
        elif not hd_that and truoc > 0 and abs(float(p.tien_hang or 0) - truoc) <= LECH_TRUNG:
            khop = "TIEN_TRUOC"
        out.append({"id": p.id, "so": p.so or f"PO-{p.id}", "ngay": str(p.ngay or "")[:10],
                    "tong": float(p.tong_tien or 0), "so_hoa_don": p.so_hoa_don, "hd_that": hd_that,
                    "ma": _ma_ban_hang_po(db, p), "don_hang_id": _po_don_hang_id(db, p), "khop": khop,
                    "hd_nhap": bool(_hd_nhap_cua_po(db, p))})
        if len(out) >= 80:
            break
    thu_tu = {"SO_HD": 0, "TIEN": 1, "TIEN_TRUOC": 2}
    out.sort(key=lambda x: (thu_tu.get(x["khop"], 3), 1 if x["hd_that"] else 0, -x["id"]))
    return {"ncc_id": ncc_id, "don_mua_id": r.don_mua_id, "po": out}


@router.post("/hoa-don-cho/{h_id}/bo-qua")
def bo_qua_hoa_don_cho(h_id: int, db: Session = Depends(get_db),
                       nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    from ..models import KtHoaDonCho
    r = db.get(KtHoaDonCho, h_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy")
    if r.trang_thai == "DA_GHI":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Đã ghi — không bỏ qua được")
    r.trang_thai = "BO_QUA"
    ghi_audit(db, nd.id, "BO_QUA_HD_CHO", "kt_hoa_don_cho", r.id,
              cu={"so_hoa_don": r.so_hoa_don, "tong": float(r.tong_tien or 0),
                  "tu_email": r.tu_email})
    db.commit()
    return {"ok": True}


class HdcBoQuaNhieuVao(_BM_hdc):
    ids: list[int]


@router.post("/hoa-don-cho/bo-qua-hang-loat")
def bo_qua_hoa_don_cho_hang_loat(data: HdcBoQuaNhieuVao, db: Session = Depends(get_db),
                                 nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """☑ Bỏ qua NHIỀU dòng chờ một lần (dọn hàng chờ): chỉ dòng đang CHỜ XÁC NHẬN; đã ghi / đã bỏ qua thì giữ nguyên."""
    from ..models import KtHoaDonCho
    ids = sorted({int(i) for i in (data.ids or []) if i})[:500]
    if not ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chưa chọn dòng nào")
    n, dong = 0, []
    for r in db.query(KtHoaDonCho).filter(KtHoaDonCho.id.in_(ids)).order_by(KtHoaDonCho.id).all():
        if r.trang_thai != "CHO_XAC_NHAN":
            continue
        r.trang_thai = "BO_QUA"
        n += 1
        if len(dong) < 100:
            dong.append({"id": r.id, "so_hoa_don": r.so_hoa_don, "tong": float(r.tong_tien or 0), "tu_email": r.tu_email})
    ghi_audit(db, nd.id, "BO_QUA_HD_CHO_LOAT", "kt_hoa_don_cho", None, cu={"so_dong": n, "dong": dong})
    db.commit()
    return {"ok": True, "da_bo_qua": n, "khong_hop_le": len(ids) - n}


@router.delete("/hoa-don-cho/{h_id}")
def xoa_hoa_don_cho(h_id: int, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    from ..models import KtHoaDonCho
    r = db.get(KtHoaDonCho, h_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy")
    ghi_audit(db, nd.id, "XOA", "kt_hoa_don_cho", h_id,
              cu={"tieu_de": r.tieu_de, "trang_thai": r.trang_thai})
    from ..models import TepDinhKem as _TepX
    from ..luu_tru import xoa as _xoa_kho_x
    for t in db.query(_TepX).filter_by(doi_tuong=_HDC_TEP_DT, doi_tuong_id=h_id).all():      # file hóa đơn đã tự tải
        try:
            _xoa_kho_x(t.duong_dan)
        except Exception:
            pass
        db.delete(t)
    db.delete(r)
    db.commit()
    return {"ok": True}


@router.put("/phieu/{p_id}/tk-doi-ung")
def sua_tk_doi_ung(p_id: int, tk: str, db: Session = Depends(get_db),
                   nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN", "KTT"))):
    """Sửa TÀI KHOẢN ĐỐI ỨNG của một phiếu (kể cả ĐÃ DUYỆT) — chỉ đổi chân định khoản
    phi tiền mặt, KHÔNG đổi số tiền/quỹ nên số dư quỹ giữ nguyên. Bút toán sửa theo."""
    tk = (tk or "").strip()[:20]
    TK_HOP_LE = {"111", "112", "113", "131", "141", "211", "214", "242", "331", "334",
                 "338", "3383", "3384", "3385", "1331", "3331", "511", "515", "632",
                 "635", "641", "642", "627", "711", "811"}
    if tk not in TK_HOP_LE:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Tài khoản '{tk}' không thuộc danh mục TK cho phép: "
                            + ", ".join(sorted(TK_HOP_LE)))
    p = db.get(PhieuThuChi, p_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy phiếu")
    cu = {"tk_doi_ung": p.tk_doi_ung}
    p.tk_doi_ung = tk
    if p.but_toan_id:
        bt = db.get(ButToan, p.but_toan_id)
        if bt is not None:
            cu["but_toan"] = {"tk_no": bt.tk_no, "tk_co": bt.tk_co}
            if p.loai == "THU":
                bt.tk_co = tk
            else:
                bt.tk_no = tk
    ghi_audit(db, nd.id, "SUA_TK_DOI_UNG", "phieu_thu_chi", p.id, cu=cu, moi={"tk": tk})
    db.commit()
    return {"ok": True, "so": p.so, "tk": tk}


# ---------- CÂN ĐỐI PHÁT SINH (trial balance) ----------
@router.get("/can-doi-phat-sinh")
def can_doi_phat_sinh(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    no = dict(db.query(ButToan.tk_no, func.sum(ButToan.so_tien)).group_by(ButToan.tk_no).all())
    co = dict(db.query(ButToan.tk_co, func.sum(ButToan.so_tien)).group_by(ButToan.tk_co).all())
    tks = sorted(set(list(no.keys()) + list(co.keys())))
    rows = [{"tk": tk, "ten_tk": TEN_TK.get(tk, ""), "ps_no": _f(no.get(tk, 0)),
             "ps_co": _f(co.get(tk, 0))} for tk in tks]
    return {"rows": rows, "tong_no": _f(sum(no.values())), "tong_co": _f(sum(co.values()))}


# ---------- HÓA ĐƠN MUA / BÁN ----------
def _cong_no_cua_hd(db, hd_id):
    cn = db.query(CongNo).filter(CongNo.hoa_don_id == hd_id).first()
    if cn is None:
        return None
    return {"id": cn.id, "loai": cn.loai, "so_tien": _f(cn.so_tien),
            "da_thanh_toan": _f(cn.da_thanh_toan),
            "con_lai": _f(cn.so_tien) - _f(cn.da_thanh_toan), "trang_thai": cn.trang_thai,
            "so_ct": cn.so_ct, "ngay_ct": str(cn.ngay_ct) if cn.ngay_ct else None}


def _khop_theo_cong_no(hd: HoaDon, so_tien_cn):
    """Tiền hóa đơn BÁN khớp theo công nợ (số phải thu thật): công nợ = trước thuế → VAT 0 (khách chế xuất / không VAT);
    công nợ = trước thuế + VAT 5/8/10% → thuế = phần chênh. Không suy được → None (kiểm tra tay)."""
    truoc, cn = Decimal(hd.tien_truoc_thue or 0), Decimal(so_tien_cn or 0)
    if truoc <= 0 or cn <= 0:
        return None
    if abs(cn - truoc) <= 1000:
        return truoc, Decimal(0), truoc
    if any(abs(float(cn / truoc) - (1 + v)) <= 0.002 for v in (0.05, 0.08, 0.10)):
        return truoc, cn - truoc, cn
    return None


def _hd_dict(db, hd: HoaDon):
    if hd.khach_hang_id:
        kh = db.get(KhachHang, hd.khach_hang_id); ten = kh.ten if kh else None
    elif hd.nha_cung_cap_id:
        nc = db.get(NhaCungCap, hd.nha_cung_cap_id); ten = nc.ten if nc else None
    elif hd.don_hang_id:
        dh = db.get(DonHang, hd.don_hang_id)
        kh = db.get(KhachHang, dh.khach_hang_id) if dh and dh.khach_hang_id else None
        ten = kh.ten if kh else None
    else:
        ten = None
    return {"id": hd.id, "so": hd.so or f"HD-{hd.id}", "loai": hd.loai,
            "ngay": str(hd.ngay) if hd.ngay else None, "ten_doi_tac": ten,
            "khach_hang_id": hd.khach_hang_id, "nha_cung_cap_id": hd.nha_cung_cap_id,
            "don_hang_id": hd.don_hang_id, "ma_ban": _ma_ban(db, hd.don_hang_id),
            "tien_truoc_thue": _f(hd.tien_truoc_thue), "tien_thue": _f(hd.tien_thue),
            "tong_tien": _f(hd.tong_tien), "tk_chi_phi": hd.tk_chi_phi,
            "nhom_chi_phi": hd.nhom_chi_phi,
            "dien_giai": hd.dien_giai, "da_hach_toan": bool(hd.da_hach_toan),
            "trang_thai": hd.trang_thai, "hddt_trang_thai": hd.hddt_trang_thai,
            "hddt_ma_tra_cuu": hd.hddt_ma_tra_cuu, "cong_no": _cong_no_cua_hd(db, hd.id),
            "gui_khach_luc": str(hd.gui_khach_luc)[:16] if getattr(hd, "gui_khach_luc", None) else None,
            "gui_khach_den": getattr(hd, "gui_khach_den", None), "gui_khach_nguon": getattr(hd, "gui_khach_nguon", None)}


@router.post("/hoa-don/{hd_id}/khop-cong-no")
def khop_hoa_don_theo_cong_no(hd_id: int, db: Session = Depends(get_db),
                              nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """↔ Hóa đơn BÁN lệch tiền so với công nợ (công nợ đã sửa tổng / gộp bản gồm VAT mà hóa đơn không đổi theo) →
    khớp THUẾ + TỔNG của hóa đơn theo công nợ. Chỉ khi CHƯA hạch toán và chưa phát hành HĐĐT."""
    hd = db.get(HoaDon, hd_id)
    if hd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn")
    if hd.loai != "BAN":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ áp dụng hóa đơn BÁN")
    if hd.da_hach_toan or hd.hddt_trang_thai == "DA_PHAT_HANH":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"'{hd.so}' đã hạch toán / đã phát hành HĐĐT — không tự khớp được, cần lập hóa đơn điều chỉnh")
    cn = db.query(CongNo).filter(CongNo.hoa_don_id == hd.id).first()
    if cn is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Hóa đơn này chưa gắn công nợ")
    kq = _khop_theo_cong_no(hd, cn.so_tien)
    if kq is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Công nợ {_f(cn.so_tien):,.0f} đ không khớp trước thuế {_f(hd.tien_truoc_thue):,.0f} đ theo mức VAT "
                            f"0/5/8/10% — kiểm tra lại giá trị đơn / công nợ rồi sửa tay")
    cu = {"tien_thue": _f(hd.tien_thue), "tong_tien": _f(hd.tong_tien)}
    _, hd.tien_thue, hd.tong_tien = kq
    if hasattr(cn, "tien_thue"):
        cn.tien_thue = hd.tien_thue
    ghi_audit(db, nd.id, "KHOP_HD_CONG_NO", "hoa_don", hd.id, cu=cu,
              moi={"tien_thue": _f(hd.tien_thue), "tong_tien": _f(hd.tong_tien), "cong_no": cn.id})
    db.commit()
    return _hd_dict(db, hd)


def _cp_vh_cung_khoan(db, so_hoa_don, tong_tien):
    """Khoản chi phí vận hành cho thuê (hóa đơn email / ghi tay) cùng SỐ HĐ + cùng tiền (±1.000đ) với hóa đơn đang ghi."""
    from ..models import ChiPhiVanHanh as _CPV
    from ..lai_lo_ma import so_hd_chuan, LECH_TRUNG
    so = so_hd_chuan(so_hoa_don)
    if not so:
        return None
    for c in db.query(_CPV).filter(_CPV.so_hoa_don.isnot(None)).all():
        if so_hd_chuan(c.so_hoa_don) == so and abs(float(c.so_tien or 0) - float(tong_tien or 0)) <= LECH_TRUNG:
            return c
    return None


@router.post("/chi-phi/doan-nhom")
def doan_nhom_chi_phi_hd(data: DoanNhomVao, _=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """AI đoán 1 trong 12 nhóm chi phí từ diễn giải + đối tác + số tiền (cho hóa đơn mua)."""
    from ..ai_gateway import doan_nhom_chi_phi
    return doan_nhom_chi_phi(data.dien_giai, data.ten_doi_tac, data.so_tien)


@router.get("/hoa-don")
def ds_hoa_don(loai: str | None = None, db: Session = Depends(get_db),
               _=Depends(yeu_cau(MODULE, "XEM"))):
    from ..models import KtHoaDonCho
    tu_email = {r[0] for r in db.query(KtHoaDonCho.hoa_don_id)
                .filter(KtHoaDonCho.hoa_don_id.isnot(None)).all()}
    q = db.query(HoaDon)
    if loai:
        q = q.filter(HoaDon.loai == loai)
    out = []
    for h in q.order_by(HoaDon.id.desc()).all():
        d = _hd_dict(db, h)
        d["tu_email"] = h.id in tu_email
        out.append(d)
    return out


class HdSoNgayVao(_BM_hdc):
    so: str | None = None
    ngay: date | None = None
    # theo FILE hóa đơn (XML / PDF): tiền trước thuế · thuế · tổng — chỉ áp khi hóa đơn CHƯA hạch toán
    tien_truoc_thue: Decimal | None = None
    tien_thue: Decimal | None = None
    tong_tien: Decimal | None = None


@router.put("/hoa-don/{hd_id}/so-ngay")
def sua_so_ngay_hoa_don(hd_id: int, data: HdSoNgayVao, db: Session = Depends(get_db),
                        nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """🔢 Nhập SỐ + NGÀY hóa đơn THẬT cho hóa đơn bán đang mang số tạm (= mã đơn). Đồng bộ: công nợ (số CT, ngày CT),
    đơn hàng (số hóa đơn), bút toán đã sinh (ngày). Khóa khi đã phát hành HĐĐT; chặn trùng số với hóa đơn bán khác."""
    from ..lai_lo_ma import so_hd_chuan
    hd = db.get(HoaDon, hd_id)
    if hd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn")
    if hd.hddt_trang_thai == "DA_PHAT_HANH":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"'{hd.so}' đã phát hành HĐĐT — không sửa được số / ngày")
    so_moi = (data.so or "").strip()
    if not so_moi and data.ngay is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nhập số hóa đơn hoặc ngày hóa đơn")
    cu = {"so": hd.so, "ngay": str(hd.ngay) if hd.ngay else None}
    so_cu = (hd.so or "").strip()
    if so_moi and so_moi != so_cu:
        khoa = so_hd_chuan(so_moi)
        for (oid, oso) in db.query(HoaDon.id, HoaDon.so).filter(HoaDon.loai == hd.loai, HoaDon.id != hd.id).all():
            if khoa and so_hd_chuan(oso) == khoa:
                raise HTTPException(status.HTTP_409_CONFLICT,
                                    f"Số hóa đơn '{so_moi}' đã dùng cho hóa đơn khác ('{oso}') — kiểm tra lại")
        hd.so = so_moi[:40]
        for cn in db.query(CongNo).filter_by(hoa_don_id=hd.id).all():
            if not (cn.so_ct or "").strip() or (cn.so_ct or "").strip().lower() == so_cu.lower():
                cn.so_ct = so_moi[:60]
        if hd.don_hang_id:
            dh = db.get(DonHang, hd.don_hang_id)
            if dh is not None and (not (dh.so_hoa_don or "").strip()
                                   or (dh.so_hoa_don or "").strip().lower() in (so_cu.lower(), (dh.so or "").strip().lower())):
                dh.so_hoa_don = so_moi[:60]
    if data.ngay is not None and data.ngay != hd.ngay:
        ngay_cu = hd.ngay
        hd.ngay = data.ngay
        for bt in db.query(ButToan).filter_by(hoa_don_id=hd.id).all():
            bt.ngay = data.ngay                     # bút toán doanh thu theo đúng NGÀY HÓA ĐƠN
        for cn in db.query(CongNo).filter_by(hoa_don_id=hd.id).all():
            if not cn.ngay_ct or cn.ngay_ct == ngay_cu:   # ngày CT công nợ đang đi theo ngày hóa đơn → đổi theo
                cn.ngay_ct = data.ngay
    tien = None
    if data.tong_tien is not None or data.tien_truoc_thue is not None:
        t_thue = Decimal(data.tien_thue or 0)
        t_truoc = Decimal(data.tien_truoc_thue) if data.tien_truoc_thue is not None else Decimal(data.tong_tien) - t_thue
        t_tong = Decimal(data.tong_tien) if data.tong_tien is not None else t_truoc + t_thue
        cn0 = db.query(CongNo).filter_by(hoa_don_id=hd.id).first()
        if (abs(t_truoc - Decimal(hd.tien_truoc_thue or 0)) <= 1000 and abs(t_thue - Decimal(hd.tien_thue or 0)) <= 1000
                and abs(t_tong - Decimal(hd.tong_tien or 0)) <= 1000):
            tien = "GIU_NGUYEN"
        elif hd.da_hach_toan:
            tien = "BO_QUA: hóa đơn đã hạch toán — tiền không đổi theo file"
        elif not (abs(t_truoc - Decimal(hd.tien_truoc_thue or 0)) <= 1000 or abs(t_tong - Decimal(hd.tong_tien or 0)) <= 1000
                  or (cn0 is not None and abs(t_tong - Decimal(cn0.so_tien or 0)) <= 1000)):
            tien = "BO_QUA: tiền trên file khác hẳn hóa đơn / công nợ — kiểm tra tay"
        else:
            cu["tien"] = [_f(hd.tien_truoc_thue), _f(hd.tien_thue), _f(hd.tong_tien)]
            hd.tien_truoc_thue, hd.tien_thue, hd.tong_tien = t_truoc, t_thue, t_tong
            if cn0 is not None and abs(t_tong - Decimal(cn0.so_tien or 0)) <= 1000 and hasattr(cn0, "tien_thue"):
                cn0.tien_thue = t_thue
            tien = "DA_AP"
    ghi_audit(db, nd.id, "SUA_SO_NGAY_HD", "hoa_don", hd.id, cu=cu,
              moi={"so": hd.so, "ngay": str(hd.ngay) if hd.ngay else None, "tien": tien,
                   "tong_tien": _f(hd.tong_tien)})
    db.commit()
    return {**_hd_dict(db, hd), "tien": tien}


@router.post("/hoa-don-ban/doc-tep")
def doc_tep_hoa_don_ban(file: UploadFile = File(...), db: Session = Depends(get_db),
                        _=Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """🤖 Đọc 1 FILE hóa đơn bán đã xuất (XML hóa đơn điện tử: đọc thẳng · PDF / ảnh: AI) → số, ngày, tiền; khớp với hóa đơn
    bán đang có. CHỈ XEM TRƯỚC — chưa lưu gì; áp dụng qua PUT /hoa-don/{id}/so-ngay. (def thường → chạy threadpool.)"""
    from .. import hoa_don_ban_doc as _hdb
    from ..lai_lo_ma import so_hd_chuan
    data = file.file.read()
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File trống")
    if len(data) > _hdb.GIOI_HAN:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File quá lớn (> 8 MB)")
    tt, nguon = None, None
    if _hdb.la_xml(data, file.content_type, file.filename):
        try:
            tt = _hdb.doc_xml(data)
        except ValueError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
        nguon = "XML" if tt else None
    if tt is None:
        from ..ai_gateway import doc_hoa_don_ban_tep
        tt = doc_hoa_don_ban_tep(data, file.content_type, file.filename)
        nguon = "AI" if tt else None
    if not tt or not str(tt.get("so_hoa_don") or "").strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Không đọc được số hóa đơn từ file này. File XML hóa đơn điện tử đọc chắc chắn nhất; "
                            "PDF / ảnh cần AI đang bật trên máy chủ.")
    tt["so_hoa_don"] = str(tt["so_hoa_don"]).strip().lstrip("0") or str(tt["so_hoa_don"]).strip()
    hds = []
    for hd in db.query(HoaDon).filter(HoaDon.loai == "BAN").all():
        dh = db.get(DonHang, hd.don_hang_id) if hd.don_hang_id else None
        kh_id = hd.khach_hang_id or (dh.khach_hang_id if dh else None)
        kh = db.get(KhachHang, kh_id) if kh_id else None
        cn = db.query(CongNo).filter_by(hoa_don_id=hd.id).first()
        hds.append({"id": hd.id, "so": hd.so, "ma_ban": dh.so if dh else None, "kh_ten": kh.ten if kh else None,
                    "kh_mst": getattr(kh, "ma_so_thue", None) if kh else None, "truoc": _f(hd.tien_truoc_thue),
                    "thue": _f(hd.tien_thue), "tong": _f(hd.tong_tien), "cn_so_tien": _f(cn.so_tien) if cn else None,
                    "da_hach_toan": bool(hd.da_hach_toan), "khoa": hd.hddt_trang_thai == "DA_PHAT_HANH",
                    "so_tam": _la_so_tam(hd.so, dh.so if dh else None, hd.id)})
    uv, chon = _hdb.khop(tt, [h for h in hds if not h["khoa"]], so_hd_chuan)
    canh_bao = []
    if "song viet" in _hdb.ten_chuan(tt.get("ten_nguoi_mua")) or "song viet" in _hdb._khong_dau(tt.get("ten_nguoi_mua")):
        canh_bao.append("Người MUA trên file là Sóng Việt — đây có vẻ là hóa đơn MUA VÀO, không phải hóa đơn bán")
    khoa = so_hd_chuan(tt["so_hoa_don"])
    trung = [h for h in hds if khoa and not h["so_tam"] and so_hd_chuan(h["so"]) == khoa]
    if trung and (chon is None or all(h["id"] != chon for h in trung)):
        canh_bao.append(f"Số {tt['so_hoa_don']} đã gắn cho hóa đơn {trung[0]['ma_ban'] or trung[0]['so']} — chọn đúng dòng đó nếu "
                        f"chỉ muốn cập nhật ngày / tiền")
    if not uv:
        canh_bao.append("Không tìm thấy hóa đơn bán nào cùng tiền / cùng mã — đơn này có thể chưa sinh hóa đơn "
                        "(xem ô «Đơn chưa có hóa đơn» ở Việc còn treo)")
    tt.pop("_toan_van", None)
    return {"ten_file": file.filename, "nguon": nguon, "tt": tt, "ung_vien": uv, "chon": chon, "canh_bao": canh_bao}


@router.put("/hoa-don/{hd_id}/sua-ban")
def sua_hoa_don_ban(hd_id: int, data: HdBanSua, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """✏️ Sửa hóa đơn BÁN: khách hàng / mã đơn hàng / diễn giải — đồng bộ bút toán
    (don_hang_id) + công nợ (khach_hang_id). Khóa khi đã phát hành HĐĐT."""
    hd = db.get(HoaDon, hd_id)
    if hd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn")
    if hd.loai != "BAN":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Endpoint này chỉ sửa hóa đơn BÁN")
    if hd.hddt_trang_thai == "DA_PHAT_HANH":
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"'{hd.so}' đã phát hành HĐĐT — không sửa được, cần lập hóa đơn điều chỉnh/thay thế")
    cu = {"don_hang_id": hd.don_hang_id, "khach_hang_id": hd.khach_hang_id, "dien_giai": hd.dien_giai}
    if data.don_hang_id is not None:
        moi_dh = data.don_hang_id or None
        if moi_dh and db.get(DonHang, moi_dh) is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không tìm thấy đơn hàng")
        hd.don_hang_id = moi_dh
        for bt in db.query(ButToan).filter_by(hoa_don_id=hd.id).all():
            bt.don_hang_id = moi_dh
    if data.khach_hang_id and data.khach_hang_id != hd.khach_hang_id:
        if db.get(KhachHang, data.khach_hang_id) is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không tìm thấy khách hàng")
        cns = db.query(CongNo).filter_by(hoa_don_id=hd.id).all()
        if any(_f(cn.da_thanh_toan) > 0 for cn in cns):
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"Công nợ của '{hd.so}' đã thu một phần — không đổi được khách hàng")
        hd.khach_hang_id = data.khach_hang_id
        for cn in cns:
            cn.khach_hang_id = data.khach_hang_id
    if data.dien_giai is not None and data.dien_giai.strip():
        hd.dien_giai = data.dien_giai.strip()[:300]
    ghi_audit(db, nd.id, "SUA_HD_BAN", "hoa_don", hd.id, cu=cu,
              moi={"don_hang_id": hd.don_hang_id, "khach_hang_id": hd.khach_hang_id})
    db.commit()
    return _hd_dict(db, hd)


@router.put("/hoa-don/{hd_id}/sua-mua")
def sua_hoa_don_mua(hd_id: int, data: HdMuaSua, db: Session = Depends(get_db),
                    nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """✏️ Sửa hóa đơn MUA: mã đơn hàng / TK chi phí / diễn giải.
    Bút toán đã sinh được đồng bộ theo (đổi don_hang_id + tài khoản Nợ chi phí)."""
    hd = db.get(HoaDon, hd_id)
    if hd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn")
    if hd.loai != "MUA":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ sửa được hóa đơn MUA")
    cu = {"don_hang_id": hd.don_hang_id, "tk_chi_phi": hd.tk_chi_phi, "dien_giai": hd.dien_giai}
    if data.don_hang_id is not None:
        moi_dh = data.don_hang_id or None
        if moi_dh and db.get(DonHang, moi_dh) is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không tìm thấy đơn hàng")
        hd.don_hang_id = moi_dh
        for bt in db.query(ButToan).filter_by(hoa_don_id=hd.id).all():
            bt.don_hang_id = moi_dh
    if data.tk_chi_phi is not None and data.tk_chi_phi in ("632", "642", "641", "627") \
            and hd.tk_chi_phi != data.tk_chi_phi:
        for bt in db.query(ButToan).filter_by(hoa_don_id=hd.id, tk_no=hd.tk_chi_phi or "642").all():
            bt.tk_no = data.tk_chi_phi
        hd.tk_chi_phi = data.tk_chi_phi
    if data.dien_giai is not None and data.dien_giai.strip():
        hd.dien_giai = data.dien_giai.strip()[:300]
    ghi_audit(db, nd.id, "SUA_HD_MUA", "hoa_don", hd.id, cu=cu,
              moi={"don_hang_id": hd.don_hang_id, "tk_chi_phi": hd.tk_chi_phi})
    db.commit()
    return _hd_dict(db, hd)


@router.post("/hoa-don/{hd_id}/tra-ve-cho")
def tra_hoa_don_ve_cho(hd_id: int, db: Session = Depends(get_db),
                       nd: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN", "KTT"))):
    """↩ Trả hóa đơn MUA (tạo từ email) về bảng chờ xác nhận: hủy hóa đơn + công nợ
    + bút toán (chỉ khi chưa thanh toán đồng nào) rồi mở lại hàng chờ để sửa/Ghi lại."""
    from ..models import KtHoaDonCho, LenhChiBank
    hd = db.get(HoaDon, hd_id)
    if hd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn")
    if hd.loai != "MUA":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ trả về được hóa đơn MUA")
    hdc = db.query(KtHoaDonCho).filter_by(hoa_don_id=hd_id).first()
    if hdc is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Hóa đơn này nhập tay, không tạo từ email — nếu ghi nhầm dùng nút 🗑 Xóa")
    cns = db.query(CongNo).filter_by(hoa_don_id=hd_id).all()
    if any(_f(cn.da_thanh_toan) > 0 for cn in cns):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Công nợ của '{hd.so}' đã trả một phần — không thể trả về để giữ vết kế toán")
    cn_ids = [cn.id for cn in cns]
    if cn_ids:
        so_p = db.query(func.count(PhieuThuChi.id)).filter(PhieuThuChi.cong_no_id.in_(cn_ids)).scalar() or 0
        if so_p:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"'{hd.so}' có {so_p} phiếu thu/chi gắn công nợ — không thể trả về")
        so_l = db.query(func.count(LenhChiBank.id)).filter(LenhChiBank.cong_no_id.in_(cn_ids)).scalar() or 0
        if so_l:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"'{hd.so}' có {so_l} lệnh chi ngân hàng gắn công nợ — hủy lệnh chi trước")
    so_cu = hd.so
    db.query(ButToan).filter_by(hoa_don_id=hd_id).delete()
    for cn in cns:
        db.delete(cn)
    hdc.trang_thai = "CHO_XAC_NHAN"
    hdc.hoa_don_id = None
    ghi_audit(db, nd.id, "TRA_VE_CHO", "hoa_don", hd_id,
              cu={"so": so_cu, "tong_tien": _f(hd.tong_tien), "so_cong_no": len(cns)})
    db.delete(hd)
    db.commit()
    return {"ok": True, "so": so_cu}


@router.post("/hoa-don", status_code=201)
def tao_hoa_don(data: HoaDonVao, db: Session = Depends(get_db),
                nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    if data.loai not in ("BAN", "MUA"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Loại hóa đơn phải là BAN hoặc MUA")
    if data.loai == "MUA" and not data.nha_cung_cap_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Hóa đơn mua cần nhà cung cấp")
    truoc = Decimal(data.tien_truoc_thue or 0)
    thue = (truoc * Decimal(data.thue_suat or 0) / 100).quantize(Decimal("1"))
    tong = truoc + thue
    kh_id = data.khach_hang_id
    if data.loai == "BAN" and not kh_id and data.don_hang_id:
        dh = db.get(DonHang, data.don_hang_id)
        kh_id = dh.khach_hang_id if dh else None
    hd = HoaDon(loai=data.loai, don_hang_id=data.don_hang_id, ngay=data.ngay or date.today(),
                tien_truoc_thue=truoc, tien_thue=thue, tong_tien=tong,
                khach_hang_id=kh_id, nha_cung_cap_id=data.nha_cung_cap_id,
                tk_chi_phi=data.tk_chi_phi,
                nhom_chi_phi=(data.nhom_chi_phi if data.loai == "MUA" else None),
                dien_giai=data.dien_giai,
                hddt_trang_thai="CHUA_PHAT_HANH" if data.loai == "BAN" else None,
                trang_thai="GHI_NHAN")
    db.add(hd); db.flush()
    hd.so = data.so or f"{'HDB' if data.loai == 'BAN' else 'HDM'}-{date.today():%Y%m%d}-{hd.id}"
    # 🔗 Đồng bộ số HĐ về đơn hàng bán — đơn tự rời bảng "chưa có PO/HĐ"
    if data.loai == "BAN" and data.don_hang_id:
        _dh = db.get(DonHang, data.don_hang_id)
        if _dh is not None and not str(_dh.so_hoa_don or "").strip():
            _dh.so_hoa_don = hd.so
    # sinh công nợ — 🔒 CHỈ hóa đơn BÁN (phải thu). Hóa đơn MUA KHÔNG sinh công nợ:
    # phải trả đi 1 CHIỀU từ mục NCC (nhận hàng PO / nhập ngoài) sang kế toán,
    # tránh 'đã chi nhưng vẫn treo nợ' khi ghi hóa đơn cho khoản đã thanh toán.
    cn = None
    if data.tao_cong_no and data.loai == "BAN":
        from datetime import timedelta
        han = date.today() + timedelta(days=int(data.han_ngay or 30))
        # chép SỐ HÓA ĐƠN + ngày chứng từ sang công nợ để đối chiếu thu-chi theo số HĐ
        cn = CongNo(loai="PHAI_THU", hoa_don_id=hd.id, khach_hang_id=kh_id,
                    so_ct=(hd.so or None), ngay_ct=hd.ngay,
                    so_tien=tong, da_thanh_toan=0, han=han, trang_thai="CHUA_THU")
        db.add(cn); db.flush()
    # TỰ CẤN TRỪ TẠM ỨNG/TRẢ TRƯỚC cùng mã hàng bán vào công nợ vừa sinh
    da_cap_tru_tu_ung = Decimal(0)
    if cn is not None and data.don_hang_id:
        side = "THU" if data.loai == "BAN" else "CHI"
        advs = (db.query(PhieuThuChi)
                .filter(PhieuThuChi.don_hang_id == data.don_hang_id,
                        PhieuThuChi.la_tam_ung.is_(True), PhieuThuChi.loai == side,
                        PhieuThuChi.trang_thai == "DA_DUYET",
                        PhieuThuChi.so_tien > PhieuThuChi.da_can_tru)
                .order_by(PhieuThuChi.id).with_for_update().all())
        for adv in advs:
            con_cn = Decimal(cn.so_tien) - Decimal(cn.da_thanh_toan)
            if con_cn <= 0:
                break
            con_ung = Decimal(adv.so_tien) - Decimal(adv.da_can_tru)
            ap = min(con_ung, con_cn)
            if ap <= 0:
                continue
            adv.da_can_tru = Decimal(adv.da_can_tru) + ap
            cn.da_thanh_toan = Decimal(cn.da_thanh_toan) + ap
            da_cap_tru_tu_ung += ap
        if da_cap_tru_tu_ung > 0 and cn.loai == "PHAI_TRA":
            from ..models import ChiNgoaiLenh as _CNLk
            db.add(_CNLk(don_mua_id=getattr(cn, "don_mua_id", None), cong_no_id=cn.id, so_tien=da_cap_tru_tu_ung,
                         nguon="CAN_TRU", ly_do="Cấn trừ tạm ứng NCC vào công nợ", nguoi_dung_id=nd.id))
        if da_cap_tru_tu_ung > 0:
            du = Decimal(cn.da_thanh_toan) >= Decimal(cn.so_tien)
            if cn.loai == "PHAI_THU":
                cn.trang_thai = "THU_DU" if du else "THU_MOT_PHAN"
            else:
                cn.trang_thai = "DA_TRA" if du else "TRA_MOT_PHAN"
    # hạch toán doanh thu / chi phí + thuế
    if data.hach_toan_luon:
        (hach_toan_hoa_don_ban if data.loai == "BAN" else hach_toan_hoa_don_mua)(db, hd)
        hd.da_hach_toan = True; hd.trang_thai = "DA_HACH_TOAN"
    ghi_audit(db, nd.id, "TAO", "hoa_don", hd.id,
              moi={"so": hd.so, "loai": hd.loai, "tong_tien": _f(tong),
                   "tam_ung_cap_tru": _f(da_cap_tru_tu_ung)})
    db.commit(); db.refresh(hd)
    return _hd_dict(db, hd)


@router.post("/hoa-don/{hd_id}/hach-toan")
def hach_toan_hd(hd_id: int, db: Session = Depends(get_db),
                 nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    hd = db.get(HoaDon, hd_id)
    if hd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn")
    if hd.da_hach_toan:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Hóa đơn đã hạch toán")
    (hach_toan_hoa_don_ban if hd.loai == "BAN" else hach_toan_hoa_don_mua)(db, hd)
    hd.da_hach_toan = True; hd.trang_thai = "DA_HACH_TOAN"
    ghi_audit(db, nd.id, "HACH_TOAN", "hoa_don", hd.id)
    db.commit(); db.refresh(hd)
    return _hd_dict(db, hd)


# ---------- TRUY VẾT THEO MÃ HÀNG BÁN ----------
def _lai_lo_1(db, dh: DonHang):
    # CÔNG THỨC CHUNG (app/lai_lo_ma.py) — cùng con số với Kiểm soát, Overall Financial, Bán hàng
    from ..lai_lo_ma import chi_phi_ma
    cp = chi_phi_ma(db, dh)
    doanh_thu = cp["doanh_thu"]          # CHƯA VAT (31/10/2026) — cùng cơ sở với chi phí
    gia_von = cp["gia_von_po"]           # Σ tổng PO đã duyệt (nghĩa vụ cam kết)
    chi_phi = cp["chi_phi_khac"]         # nhập ngoài + hóa đơn mua ngoài PO gắn mã
    da_thu = cp["da_thu"]
    # Tạm ứng/trả trước theo mã hàng bán
    tu_thu = _f(db.query(func.coalesce(func.sum(PhieuThuChi.so_tien), 0))
                .filter(PhieuThuChi.don_hang_id == dh.id, PhieuThuChi.loai == "THU",
                        PhieuThuChi.la_tam_ung.is_(True),
                        PhieuThuChi.trang_thai == "DA_DUYET").scalar())
    tu_thu_clt = _f(db.query(func.coalesce(func.sum(PhieuThuChi.so_tien - PhieuThuChi.da_can_tru), 0))
                    .filter(PhieuThuChi.don_hang_id == dh.id, PhieuThuChi.loai == "THU",
                            PhieuThuChi.la_tam_ung.is_(True),
                            PhieuThuChi.trang_thai == "DA_DUYET").scalar())
    tu_chi = _f(db.query(func.coalesce(func.sum(PhieuThuChi.so_tien), 0))
                .filter(PhieuThuChi.don_hang_id == dh.id, PhieuThuChi.loai == "CHI",
                        PhieuThuChi.la_tam_ung.is_(True),
                        PhieuThuChi.trang_thai == "DA_DUYET").scalar())
    tu_chi_clt = _f(db.query(func.coalesce(func.sum(PhieuThuChi.so_tien - PhieuThuChi.da_can_tru), 0))
                    .filter(PhieuThuChi.don_hang_id == dh.id, PhieuThuChi.loai == "CHI",
                            PhieuThuChi.la_tam_ung.is_(True),
                            PhieuThuChi.trang_thai == "DA_DUYET").scalar())
    hd_ban = _f(db.query(func.coalesce(func.sum(HoaDon.tong_tien), 0))
                .filter(HoaDon.don_hang_id == dh.id, HoaDon.loai == "BAN").scalar())
    loi_nhuan = cp["loi_nhuan"]
    # Cam kết đặt cọc (khách hàng) vs đã ứng
    ty = float(dh.ty_le_dat_coc or 0)
    dc_dk = round(doanh_thu * ty / 100)
    if ty <= 0:
        coc_tt = "KHONG"
    elif tu_thu < dc_dk * 0.999:
        coc_tt = "THIEU"
    elif tu_thu > dc_dk * 1.001:
        coc_tt = "VUOT"
    else:
        coc_tt = "DU"
    return {"don_hang_id": dh.id, "ma_ban": dh.so or f"DH-{dh.id}",
            "la_dau_tu": bool(cp.get("la_dau_tu")), "von_dau_tu": cp.get("von_dau_tu") or 0,
            "gia_tri_hd": cp.get("gia_tri_hd") or 0, "tai_san_cho_thue_id": cp.get("tai_san_cho_thue_id"),
            "doanh_thu": doanh_thu, "gia_von": gia_von, "chi_phi_khac": chi_phi,
            "thanh_toan_mua": gia_von, "cong_no_phai_tra": chi_phi,
            "gia_von_thuc": cp["gia_von_thuc"], "po_cho_duyet": cp["po_cho_duyet"],
            "chi_ngoai_cn": cp["chi_ngoai_cn"], "chi_hd_ngoai_po": cp["chi_hd_ngoai_po"],
            "trung_po": cp.get("trung_po") or [], "tien_trung_po": cp.get("tien_trung_po") or 0,
            "chenh_trung_po": cp.get("chenh_trung_po") or 0,
            "da_tra_ncc": cp["da_tra_ncc"], "con_phai_tra": cp["con_phai_tra"],
            "tong_chi_phi": cp["tong_chi_phi"], "loi_nhuan": loi_nhuan,
            "ty_suat": cp["ty_suat"],
            "da_thu": da_thu, "con_phai_thu": cp["con_phai_thu"],
            "da_thu_cong_no": cp.get("da_thu_cong_no") or 0, "da_thu_coc_don": cp.get("da_thu_coc_don") or 0,
            "da_thu_tam_ung": cp.get("da_thu_tam_ung") or 0,
            "tam_ung_thu": tu_thu, "tam_ung_thu_con_lai": tu_thu_clt,
            "tam_ung_chi": tu_chi, "tam_ung_chi_con_lai": tu_chi_clt,
            "da_xuat_hd_ban": hd_ban,
            "ty_le_dat_coc": ty, "dat_coc_du_kien": dc_dk,
            "dat_coc_da_ung": tu_thu, "coc_trang_thai": coc_tt,
            "coc_chenh_lech": tu_thu - dc_dk}


@router.get("/tam-ung")
def ds_tam_ung(don_hang_id: int | None = None, loai: str | None = None,
               db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Danh sách khoản tạm ứng/trả trước (đã duyệt) kèm phần còn lại chưa cấn trừ vào hóa đơn."""
    q = db.query(PhieuThuChi).filter(PhieuThuChi.la_tam_ung.is_(True),
                                     PhieuThuChi.trang_thai == "DA_DUYET")
    if don_hang_id:
        q = q.filter(PhieuThuChi.don_hang_id == don_hang_id)
    if loai:
        q = q.filter(PhieuThuChi.loai == loai)
    return [_phieu_dict(db, p) for p in q.order_by(PhieuThuChi.id.desc()).all()]


@router.get("/lai-lo-ma-ban")
def lai_lo_ma_ban(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    dhs = db.query(DonHang).order_by(DonHang.id.desc()).all()
    return [_lai_lo_1(db, dh) for dh in dhs]


@router.put("/ma-ban/{don_hang_id}/dat-coc")
def dat_ty_le_coc(don_hang_id: int, data: DatCocVao, db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    dh = db.get(DonHang, don_hang_id)
    if dh is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy mã hàng bán")
    dh.ty_le_dat_coc = Decimal(data.ty_le)
    ghi_audit(db, nd.id, "DAT_COC", "don_hang", dh.id, moi={"ty_le": float(data.ty_le)})
    db.commit()
    return _lai_lo_1(db, dh)


@router.get("/bao-cao-tra-truoc")
def bao_cao_tra_truoc(db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Tổng hợp khoản trả trước CÒN TREO (chưa cấn trừ) theo từng khách/NCC,
    và tình trạng đặt cọc của các đơn có cam kết."""
    advs = (db.query(PhieuThuChi)
            .filter(PhieuThuChi.la_tam_ung.is_(True), PhieuThuChi.trang_thai == "DA_DUYET",
                    PhieuThuChi.so_tien > PhieuThuChi.da_can_tru).all())
    nhom = {}
    for p in advs:
        con = _f(p.so_tien) - _f(p.da_can_tru)
        if p.loai == "THU":
            key = ("KH", p.khach_hang_id)
            ten = (db.get(KhachHang, p.khach_hang_id).ten if p.khach_hang_id else "Khách lẻ")
        else:
            key = ("NCC", p.nha_cung_cap_id)
            ten = (db.get(NhaCungCap, p.nha_cung_cap_id).ten if p.nha_cung_cap_id else "NCC")
        g = nhom.setdefault(key, {"doi_tac_loai": key[0], "ten": ten, "so_khoan": 0, "con_treo": 0.0})
        g["so_khoan"] += 1; g["con_treo"] += con
    theo_doi_tac = sorted(nhom.values(), key=lambda x: -x["con_treo"])
    treo_thu = sum(g["con_treo"] for g in theo_doi_tac if g["doi_tac_loai"] == "KH")
    treo_chi = sum(g["con_treo"] for g in theo_doi_tac if g["doi_tac_loai"] == "NCC")
    # Đơn có cam kết đặt cọc
    theo_don = []
    for dh in db.query(DonHang).filter(DonHang.ty_le_dat_coc > 0).order_by(DonHang.id.desc()).all():
        r = _lai_lo_1(db, dh)
        theo_don.append({"don_hang_id": dh.id, "ma_ban": r["ma_ban"], "gia_tri": r["doanh_thu"],
                         "ty_le_dat_coc": r["ty_le_dat_coc"], "dat_coc_du_kien": r["dat_coc_du_kien"],
                         "dat_coc_da_ung": r["dat_coc_da_ung"], "coc_chenh_lech": r["coc_chenh_lech"],
                         "coc_trang_thai": r["coc_trang_thai"]})
    return {"theo_doi_tac": theo_doi_tac, "tong_treo_thu": treo_thu, "tong_treo_chi": treo_chi,
            "theo_don": theo_don}


@router.get("/the-ma-ban/{don_hang_id}")
def the_ma_ban(don_hang_id: int, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    """Thẻ truy vết liên tục theo MÃ HÀNG BÁN: doanh thu, giá vốn (PO), phiếu thu/chi, bút toán."""
    dh = db.get(DonHang, don_hang_id)
    if dh is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy mã hàng bán")
    kh = db.get(KhachHang, dh.khach_hang_id) if dh.khach_hang_id else None
    pos = db.query(DonMua).filter(DonMua.don_hang_id == dh.id).all()
    phieus = (db.query(PhieuThuChi)
              .filter(PhieuThuChi.don_hang_id == dh.id)
              .order_by(PhieuThuChi.id).all())
    bts = (db.query(ButToan).filter(ButToan.don_hang_id == dh.id)
           .order_by(ButToan.id).all())
    return {
        "don_hang": {"id": dh.id, "so": dh.so or f"DH-{dh.id}", "ngay": str(dh.ngay),
                     "khach_hang": kh.ten if kh else None, "tong_tien": _f(dh.tong_tien),
                     "trang_thai": dh.trang_thai},
        "tom_tat": _lai_lo_1(db, dh),
        "don_mua": [{"id": p.id, "so": p.so, "tong_tien": _f(p.tong_tien),
                     "trang_thai": p.trang_thai} for p in pos],
        "phieu": [_phieu_dict(db, p) for p in phieus],
        "but_toan": [{"id": b.id, "ngay": str(b.ngay), "tk_no": b.tk_no, "tk_co": b.tk_co,
                      "so_tien": _f(b.so_tien), "dien_giai": b.dien_giai} for b in bts],
    }


# ============ 🏦 SAO KÊ — DANH MỤC THANH TOÁN (Kế toán → Thống kê thu-chi) ============
@router.post("/sao-ke", status_code=201)
def tai_sao_ke_kt(ngan_hang: str = "", bo_qua_trung: bool = False, file: UploadFile = File(...),
                  db: Session = Depends(get_db),
                  nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """📥 Kế toán tải file sao kê — dùng chung lõi AI đọc với Overall Financial."""
    from .tai_chinh import tai_sao_ke as _core
    return _core(ngan_hang=ngan_hang, bo_qua_trung=bo_qua_trung, file=file, db=db, nd=nd)


@router.get("/sao-ke-doi-chieu")
def sao_ke_doi_chieu(sk_id: int, db: Session = Depends(get_db),
                     _=Depends(yeu_cau(MODULE, "XEM"))):
    """DANH MỤC THANH TOÁN: từng dòng sao kê đối chiếu THEO NGÀY + số tiền với
    ① lệnh chi ĐÃ DUYỆT — chờ ngân hàng thực chi (tiền ra) và
    ② khoản THU công nợ bán hàng đã ghi (tiền vào) + gợi ý công nợ còn phải thu."""
    from datetime import timedelta as _td
    from ..models import (SaoKeBank, SaoKeDong, LenhChiBank, DonMua, DonHang, KhachHang)
    sk = db.get(SaoKeBank, sk_id)
    if sk is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy sao kê")
    import traceback as _tb
    try:
        return _sao_ke_doi_chieu_lo(db, sk, sk_id)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            f"DBG {type(e).__name__}: {str(e)[:160]} | {_tb.format_exc().splitlines()[-3][:160]}")


def _sao_ke_doi_chieu_lo(db, sk, sk_id):
    from datetime import timedelta as _td
    from ..models import (SaoKeDong, LenhChiBank, DonMua, DonHang, KhachHang,
                          ThanhToan, CongNo, NhaCungCap)
    import itertools
    import unicodedata
    import re as _re
    dongs = (db.query(SaoKeDong).filter_by(sao_ke_id=sk_id)
             .order_by(SaoKeDong.ngay, SaoKeDong.id).all())
    tu = (sk.tu_ngay or date.today()) - _td(days=5)
    den = (sk.den_ngay or date.today()) + _td(days=5)

    def _ma_dh(dh_id):
        dh = db.get(DonHang, dh_id) if dh_id else None
        return dh.so if dh else None

    def _kd(s2):
        s2 = unicodedata.normalize("NFD", s2 or "")
        s2 = "".join(c for c in s2 if unicodedata.category(c) != "Mn")
        return s2.replace("đ", "d").replace("Đ", "D").lower()

    def _phan_loai(dg):
        k = " " + _kd(dg) + " "
        if "chuyen noi bo" in k or " noi bo" in k:
            return "NOI_BO"
        if "rut tien" in k or "nhap quy" in k or "nop tien mat" in k:
            return "NOP_RUT"
        if "chi luong" in k or "luong thang" in k or "thanh toan luong" in k or "luong t" in k:
            return "LUONG"
        if "bhxh" in k or "bao hiem xa hoi" in k:
            return "BHXH"
        if "nop thue" in k or "thue gtgt" in k or "thue tndn" in k or "thue mon bai" in k:
            return "THUE"
        if (" phi " in k or k.strip().startswith("phi ") or "phi chuyen" in k
                or "phi phat hanh" in k or "phi quan ly" in k or "bao lanh" in k
                or "phi thuong nien" in k or "thu no tk" in k or "sao ke tin dung" in k):
            return "PHI_NH"
        if ("tien dien" in k or "tien nuoc" in k or "internet" in k or "vien thong" in k
                or "thue xuong" in k or "thue van phong" in k or "thue nha" in k
                or "thue mat bang" in k):
            return "CHI_CHUNG"
        return None

    # ---------- CÁC NGUỒN ----------
    ra_ung = []      # lệnh ĐÃ DUYỆT chờ thực chi (số đợt) — hành động ✔ Đã chi
    duyet_ids = {r.don_mua_id for r in db.query(LenhChiBank)
                 .filter(LenhChiBank.trang_thai == "DA_DUYET").all() if r.don_mua_id}
    for dm in db.query(DonMua).filter(DonMua.cho_lenh_bank.is_(True)).all():
        if dm.id not in duyet_ids:
            continue
        da_chi = float(db.query(func.coalesce(func.sum(LenhChiBank.so_tien), 0))
                       .filter(LenhChiBank.don_mua_id == dm.id,
                               LenhChiBank.trang_thai == "DA_CHI").scalar() or 0)
        so_dot = max(float(dm.lenh_bank_tien or 0) - da_chi, 0.0)
        if so_dot <= 0:
            continue
        ra_ung.append({"key": f"po{dm.id}", "don_mua_id": dm.id, "so": dm.so or f"PO-{dm.id}",
                       "so_tien": so_dot, "ma_ban": _ma_dh(dm.don_hang_id),
                       "ncc_id": dm.nha_cung_cap_id,
                       "ngay": dm.lenh_bank_luc.date() if dm.lenh_bank_luc else None})
    # Lệnh trả CÔNG NỢ đã duyệt — chờ ngân hàng thực chi (đồng nhất luồng với PO)
    for r0 in db.query(LenhChiBank).filter(LenhChiBank.trang_thai == "DA_DUYET").all():
        if r0.don_mua_id or not getattr(r0, "cong_no_id", None):
            continue
        cn0 = db.get(CongNo, r0.cong_no_id)
        if cn0 is None:
            continue
        ma0 = _ma_dh(cn0.don_hang_id) or cn0.ma_ban_ngoai
        if not ma0 and cn0.don_mua_id:
            dmx0 = db.get(DonMua, cn0.don_mua_id)
            ma0 = _ma_dh(dmx0.don_hang_id) if dmx0 else None
        ra_ung.append({"key": f"cn{r0.id}", "lcb_id": r0.id, "don_mua_id": None,
                       "cong_no_id": cn0.id,
                       "so": ("CN-" + str(cn0.id) + ((" · " + cn0.so_ct) if cn0.so_ct else "")),
                       "so_tien": float(r0.so_tien or 0), "ma_ban": ma0,
                       "ncc_id": cn0.nha_cung_cap_id,
                       "ngay": r0.ngay_tt or (r0.duyet_luc.date() if r0.duyet_luc else None)})
    ra_dachi = []    # lệnh ĐÃ CHI trong kỳ — đã xử lý
    for r0 in db.query(LenhChiBank).filter(LenhChiBank.trang_thai == "DA_CHI").all():
        ng = r0.ngay_tt or (r0.chi_luc.date() if r0.chi_luc else None)
        if ng is None or ng < tu or ng > den:
            continue
        dm0 = db.get(DonMua, r0.don_mua_id) if r0.don_mua_id else None
        ra_dachi.append({"id": r0.id, "ngay": ng, "so_tien": float(r0.so_tien or 0),
                         "mo_ta": f"Lệnh đã chi — {dm0.so if dm0 else ('CN' + str(r0.cong_no_id or ''))}",
                         "ma_ban": _ma_dh(dm0.don_hang_id) if dm0 else None})
    quy_nh = {q.id for q in db.query(TaiKhoanQuy).filter(TaiKhoanQuy.loai == "NGAN_HANG").all()}
    phieu_ra, phieu_vao = [], []
    for p0 in db.query(PhieuThuChi).filter(PhieuThuChi.trang_thai == "DA_DUYET",
                                           PhieuThuChi.ngay >= tu, PhieuThuChi.ngay <= den).all():
        if p0.quy_id not in quy_nh:
            continue
        it0 = {"id": p0.id, "ngay": p0.ngay, "so_tien": float(p0.so_tien or 0),
               "mo_ta": f"Phiếu {p0.so or p0.id} — {(p0.dien_giai or '')[:45]}",
               "ma_ban": _ma_dh(p0.don_hang_id)}
        (phieu_ra if p0.loai == "CHI" else phieu_vao).append(it0)
    vao_thu = []     # thu công nợ bán đã ghi
    for tt, cn in (db.query(ThanhToan, CongNo).join(CongNo, ThanhToan.cong_no_id == CongNo.id)
                   .filter(CongNo.loai == "PHAI_THU",
                           ThanhToan.ngay >= tu, ThanhToan.ngay <= den).all()):
        kh = db.get(KhachHang, cn.khach_hang_id) if cn.khach_hang_id else None
        vao_thu.append({"thanh_toan_id": tt.id, "ngay": tt.ngay,
                        "so_tien": float(tt.so_tien or 0),
                        "ma_ban": _ma_dh(cn.don_hang_id) or cn.ma_ban_ngoai,
                        "khach": kh.ten if kh else None, "cong_no_id": cn.id})
    # công nợ CÒN LẠI (flat, đủ thuộc tính cho chấm điểm 4 yếu tố)
    ds_ncc = db.query(NhaCungCap).all()
    ds_kh = db.query(KhachHang).all()
    cn_tra_flat, cn_thu_flat = [], []
    cn_tra_ncc = {}

    def _khoa_so(s0):
        runs = _re.findall(r"\d+", str(s0 or ""))
        return runs[-1].lstrip("0") if runs else None

    hd_map = {}      # khóa số hóa đơn → [{ma, ncc_id, loai}] (MỌI trạng thái — để suy mã)
    for cn in db.query(CongNo).all():
        con = float(cn.so_tien or 0) - float(cn.da_thanh_toan or 0)
        ma0 = _ma_dh(cn.don_hang_id) or cn.ma_ban_ngoai
        if not ma0 and cn.don_mua_id:
            dmx = db.get(DonMua, cn.don_mua_id)
            ma0 = _ma_dh(dmx.don_hang_id) if dmx else None
        k0 = _khoa_so(cn.so_ct)
        if k0:
            hd_map.setdefault(k0, []).append({"ma": ma0, "ncc_id": cn.nha_cung_cap_id,
                                              "kh_id": cn.khach_hang_id, "loai": cn.loai,
                                              "tong": float(cn.so_tien or 0), "con_lai": con})
        if con <= 0:
            continue
        if cn.loai == "PHAI_TRA":
            nc0 = next((n for n in ds_ncc if n.id == cn.nha_cung_cap_id), None)
            muc = {"cong_no_id": cn.id, "con_lai": con, "so_ct": cn.so_ct, "ma_ban": ma0,
                   "ncc_id": cn.nha_cung_cap_id, "ncc_ten": nc0.ten if nc0 else None,
                   "han": cn.han}
            cn_tra_flat.append(muc)
            if cn.nha_cung_cap_id:
                cn_tra_ncc.setdefault(cn.nha_cung_cap_id, []).append(muc)
        else:
            kh0 = db.get(KhachHang, cn.khach_hang_id) if cn.khach_hang_id else None
            cn_thu_flat.append({"cong_no_id": cn.id, "con_lai": con, "ma_ban": ma0,
                                "kh_id": cn.khach_hang_id,
                                "khach": kh0.ten if kh0 else None, "han": cn.han})
    ds_ma = [dh.so for dh in db.query(DonHang).all() if dh.so and len(dh.so) >= 6]
    # + mã "nhập ngoài" trên công nợ (không có đơn hàng trong app nhưng vẫn là mã hàng bán)
    for (mn,) in db.query(CongNo.ma_ban_ngoai).filter(CongNo.ma_ban_ngoai.isnot(None)).distinct().all():
        if mn and len(mn) >= 6 and mn not in ds_ma:
            ds_ma.append(mn)
    ds_ma_kd = [(_kd(m0).upper(), m0) for m0 in ds_ma]

    def _to_hop(khoans, target):
        eps = max(1000.0, target * 0.005)
        ks = khoans[:12]
        for r2 in (1, 2, 3):
            for combo in itertools.combinations(ks, r2):
                if abs(sum(c["con_lai"] for c in combo) - target) <= eps:
                    return list(combo)
        return None

    dung_ra, dung_vao, dung_dachi, dung_pra, dung_pvao = set(), set(), set(), set(), set()
    out = []
    for d in dongs:
        vao = float(d.tien_vao or 0)
        ra = float(d.tien_ra or 0)
        r = {"id": d.id, "ngay": str(d.ngay) if d.ngay else None, "dien_giai": d.dien_giai,
             "tien_vao": vao, "tien_ra": ra, "ghi_chu": getattr(d, "ghi_chu", None),
             "da_ghi": d.khop_loai in ("DA_CHI_SK", "GHI_THU_SK", "PHIEU_SK"),
             "khop_mo_ta": d.khop_mo_ta, "phan_loai": _phan_loai(d.dien_giai),
             "duyet_chi": None, "thu": None, "goi_y_thu": None, "goi_y_chi": None,
             "goi_y_chi_phan": None, "goi_y_thu_phan": None,
             "da_xu_ly": None, "ma_ban": None, "so_sanh_ma": None}
        # 🔎 quét MÃ trong diễn giải TRƯỚC — dùng làm 1 trong 4 yếu tố chấm điểm
        dgU = _kd(d.dien_giai or "").upper()
        for ma_kd, ma_goc in ds_ma_kd:
            if ma_kd in dgU:
                r["ma_ban"] = ma_goc
                break
        # 🔎 suy mã từ SỐ HÓA ĐƠN trong diễn giải — CHỈ khi có bằng chứng phụ:
        #    tên đối tác khớp, HOẶC số tiền khớp đúng khoản, HOẶC số HĐ dài (≥3 số) duy nhất 1 mã.
        #    Số HĐ ngắn (1-2 chữ số) rất dễ trùng giữa các NCC — không đoán bừa.
        r["hd_thieu"] = []
        for grp0 in _re.findall(r"H[DĐ]\.?\s*([0-9][0-9\-/,\. ]{0,40})", (d.dien_giai or "").upper()):
            for tk0 in _re.split(r"[\-/,\. ]+", grp0):
                k00 = tk0.lstrip("0")
                if k00 and k00 not in hd_map and k00 not in r["hd_thieu"]:
                    r["hd_thieu"].append(k00)
        r["hd_thieu"] = r["hd_thieu"][:5]
        if not r["ma_ban"]:
            doi_tac0 = (_khop_ncc(ds_ncc, d.dien_giai or "") if ra > 0
                        else _khop_ncc(ds_kh, d.dien_giai or ""))
            so_gd0 = ra if ra > 0 else vao
            eps0 = max(0.5, so_gd0 * 0.005)
            for grp in _re.findall(r"H[DĐ]\.?\s*([0-9][0-9\-/,\. ]{0,40})", (d.dien_giai or "").upper()):
                for tk3 in _re.split(r"[\-/,\. ]+", grp):
                    k0 = tk3.lstrip("0")
                    if not k0 or k0 not in hd_map:
                        continue
                    # đúng chiều: tiền ra → công nợ PHẢI TRẢ; tiền vào → PHẢI THU
                    hits = [h for h in hd_map[k0]
                            if h["loai"] == ("PHAI_TRA" if ra > 0 else "PHAI_THU")]
                    if not hits:
                        continue
                    loc_dt = [h for h in hits if doi_tac0
                              and (h["ncc_id"] == doi_tac0 if ra > 0 else h["kh_id"] == doi_tac0)]
                    tien_ok = [h for h in hits
                               if abs((h.get("tong") or 0) - so_gd0) <= eps0
                               or abs((h.get("con_lai") or 0) - so_gd0) <= eps0]
                    chon = None
                    if loc_dt:
                        chon = loc_dt
                    elif tien_ok:
                        chon = tien_ok
                    elif len(k0) >= 3:
                        mas_all = sorted({h["ma"] for h in hits if h["ma"]})
                        if len(mas_all) == 1:
                            chon = hits
                    if chon:
                        mas = sorted({h["ma"] for h in chon if h["ma"]})
                        if len(mas) == 1:
                            r["ma_ban"] = mas[0]
                    if r["ma_ban"]:
                        break
                if r["ma_ban"]:
                    break
        # 🔎 khớp TIỀN TỐ mã (ngân hàng ghi mã cụt: "TM-SIC-0726" thay vì "TM-SIC-0726-02-LOC")
        if not r["ma_ban"]:
            for tok in _re.findall(r"[A-Z]{2,4}-[A-Z0-9]{2,8}-[0-9A-Z]{3,6}[A-Z0-9\-]*", dgU):
                if len(tok) < 8:
                    continue
                cands = [m0 for _, m0 in ds_ma_kd
                         if _kd(m0).upper().startswith(tok) or tok.startswith(_kd(m0).upper())]
                if len(set(cands)) == 1:
                    r["ma_ban"] = cands[0]
                    break

        def _lech(ng):
            try:
                return abs((ng - d.ngay).days) if (ng and d.ngay) else 99
            except Exception:
                return 99

        def _tim(pool, so, dung, gioi_han):
            best0 = None
            for u in pool:
                if u["id"] in dung or abs(u["so_tien"] - so) > 0.5:
                    continue
                le = _lech(u.get("ngay"))
                if le > gioi_han:
                    continue
                if best0 is None or le < best0[0]:
                    best0 = (le, u)
            return best0[1] if best0 else None

        so_gd = ra if ra > 0 else vao
        # ---------- KHỚP CHẮC (chứng từ đã có, đúng tiền + gần ngày) ----------
        if ra > 0:
            best = None
            for u0 in ra_ung:
                if u0["key"] in dung_ra or abs(u0["so_tien"] - ra) > 0.5:
                    continue
                le = _lech(u0["ngay"])
                if u0["ngay"] is not None and le > 7:
                    continue
                if best is None or le < best[0]:
                    best = (le, u0)
            if best is not None:
                dung_ra.add(best[1]["key"])
                r["duyet_chi"] = best[1]
                r["ma_ban"] = r["ma_ban"] or best[1]["ma_ban"]
            else:
                u = _tim(ra_dachi, ra, dung_dachi, 3)
                if u is None:
                    u = _tim(phieu_ra, ra, dung_pra, 3)
                    if u is not None:
                        dung_pra.add(u["id"])
                else:
                    dung_dachi.add(u["id"])
                if u is not None:
                    r["da_xu_ly"] = {"mo_ta": u["mo_ta"], "ngay": str(u["ngay"]) if u.get("ngay") else None}
                    r["ma_ban"] = r["ma_ban"] or u.get("ma_ban")
        elif vao > 0:
            best = None
            for u0 in vao_thu:
                if u0["thanh_toan_id"] in dung_vao or abs(u0["so_tien"] - vao) > 0.5:
                    continue
                le = _lech(u0["ngay"])
                if le > 3:
                    continue
                if best is None or le < best[0]:
                    best = (le, u0)
            if best is not None:
                dung_vao.add(best[1]["thanh_toan_id"])
                r["thu"] = best[1]
                r["ma_ban"] = r["ma_ban"] or best[1]["ma_ban"]
            else:
                u = _tim(phieu_vao, vao, dung_pvao, 3)
                if u is not None:
                    dung_pvao.add(u["id"])
                    r["da_xu_ly"] = {"mo_ta": u["mo_ta"], "ngay": str(u["ngay"]) if u.get("ngay") else None}
                    r["ma_ban"] = r["ma_ban"] or u.get("ma_ban")

        # ---------- 🎯 CHẤM ĐIỂM 4 YẾU TỐ trên CÔNG NỢ còn lại ----------
        chua_khop = not (r["duyet_chi"] or r["thu"] or r["da_xu_ly"] or r["da_ghi"])
        if chua_khop and so_gd > 0 and r["phan_loai"] is None:
            if ra > 0:
                ncc_dg = _khop_ncc(ds_ncc, d.dien_giai or "")
                # GỘP nhiều hóa đơn của NCC nhận diện được (đúng tổng)
                if ncc_dg and ncc_dg in cn_tra_ncc:
                    combo = _to_hop(cn_tra_ncc[ncc_dg], ra)
                    if combo and len(combo) > 1:
                        nc0 = next((n for n in ds_ncc if n.id == ncc_dg), None)
                        r["goi_y_chi"] = {"ncc_id": ncc_dg, "ncc_ten": nc0.ten if nc0 else "",
                                          "cong_no_ids": [c["cong_no_id"] for c in combo],
                                          "so_hd": ", ".join(str(c["so_ct"] or ("CN" + str(c["cong_no_id"]))) for c in combo)[:80],
                                          "tong": sum(c["con_lai"] for c in combo),
                                          "han": (lambda hs: str(min(hs)) if hs else None)([c["han"] for c in combo if c.get("han")])}
                if not r["goi_y_chi"]:
                    best, so_exact = None, 0
                    for c in cn_tra_flat:
                        exact = abs(c["con_lai"] - ra) <= max(0.5, ra * 0.005)
                        phan = (not exact) and (ra < c["con_lai"] - 0.5)
                        if not exact and not phan:
                            continue
                        diem = 40 if exact else 25
                        if exact:
                            so_exact += 1
                        if ncc_dg:
                            diem += 30 if c["ncc_id"] == ncc_dg else -15
                        if r["ma_ban"] and c["ma_ban"]:
                            diem += 10 if c["ma_ban"] == r["ma_ban"] else -5
                        if c.get("han") and d.ngay and _lech(c["han"]) <= 7:
                            diem += 8
                        diem += 5
                        if best is None or diem > best[0]:
                            best = (diem, c, exact)
                    if best is not None:
                        diem, c, exact = best
                        du_diem = diem >= 55 or (exact and so_exact == 1 and diem >= 45)
                        if du_diem and exact:
                            r["goi_y_chi"] = {"ncc_id": c["ncc_id"], "ncc_ten": c["ncc_ten"] or "",
                                              "cong_no_ids": [c["cong_no_id"]],
                                              "so_hd": str(c["so_ct"] or ("CN" + str(c["cong_no_id"]))),
                                              "tong": c["con_lai"], "han": str(c["han"]) if c.get("han") else None}
                        elif du_diem:
                            r["goi_y_chi_phan"] = {"cong_no_id": c["cong_no_id"], "con_lai": c["con_lai"],
                                                   "ncc_ten": c["ncc_ten"] or "", "so_ct": c["so_ct"],
                                                   "diem": diem, "han": str(c["han"]) if c.get("han") else None}
                        if du_diem:
                            r["ma_ban"] = r["ma_ban"] or c["ma_ban"]
            else:
                kh_dg = _khop_ncc(ds_kh, d.dien_giai or "")
                best, so_exact = None, 0
                for c in cn_thu_flat:
                    exact = abs(c["con_lai"] - vao) <= max(0.5, vao * 0.005)
                    phan = (not exact) and (vao < c["con_lai"] - 0.5)
                    if not exact and not phan:
                        continue
                    diem = 40 if exact else 25
                    if exact:
                        so_exact += 1
                    if kh_dg:
                        diem += 30 if c["kh_id"] == kh_dg else -15
                    if r["ma_ban"] and c["ma_ban"]:
                        diem += 10 if c["ma_ban"] == r["ma_ban"] else -5
                    if c.get("han") and d.ngay and _lech(c["han"]) <= 7:
                        diem += 8
                    diem += 5
                    if best is None or diem > best[0]:
                        best = (diem, c, exact)
                if best is not None:
                    diem, c, exact = best
                    du_diem = diem >= 55 or (exact and so_exact == 1 and diem >= 45)
                    if du_diem and exact:
                        r["goi_y_thu"] = {"cong_no_id": c["cong_no_id"], "con_lai": c["con_lai"],
                                          "khach": c["khach"], "ma_ban": c["ma_ban"],
                                          "han": str(c["han"]) if c.get("han") else None}
                    elif du_diem:
                        r["goi_y_thu_phan"] = {"cong_no_id": c["cong_no_id"], "con_lai": c["con_lai"],
                                               "khach": c["khach"], "diem": diem,
                                               "han": str(c["han"]) if c.get("han") else None}
                    if du_diem:
                        r["ma_ban"] = r["ma_ban"] or c["ma_ban"]
            # fallback hiển thị SO SÁNH THEO MÃ khi vẫn chưa có gợi ý
            if (not r["goi_y_chi"] and not r["goi_y_chi_phan"] and not r["goi_y_thu"]
                    and not r["goi_y_thu_phan"] and r["ma_ban"]):
                if ra > 0:
                    ks = [c for c in cn_tra_flat if c["ma_ban"] == r["ma_ban"]]
                    if ks:
                        tcl = sum(c["con_lai"] for c in ks)
                        r["so_sanh_ma"] = {"loai": "PHAI_TRA", "con_lai": tcl,
                                           "lech": ra - tcl, "vuot": ra > tcl + 0.5}
                elif vao > 0:
                    ks = [c for c in cn_thu_flat if c["ma_ban"] == r["ma_ban"]]
                    if ks:
                        tcl = sum(c["con_lai"] for c in ks)
                        r["so_sanh_ma"] = {"loai": "PHAI_THU", "con_lai": tcl,
                                           "lech": vao - tcl, "vuot": vao > tcl + 0.5}
        out.append(r)
    return {"id": sk.id, "ten_file": sk.ten_file, "ngan_hang": sk.ngan_hang,
            "tu_ngay": str(sk.tu_ngay) if sk.tu_ngay else None,
            "den_ngay": str(sk.den_ngay) if sk.den_ngay else None, "dong": out}


@router.put("/sao-ke-dong/{d_id}/ghi-chu")
def sao_ke_dong_ghi_chu(d_id: int, ghi_chu: str = "", db: Session = Depends(get_db),
                        nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    from ..models import SaoKeDong
    d = db.get(SaoKeDong, d_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy dòng sao kê")
    d.ghi_chu = (ghi_chu or "").strip()[:300] or None
    db.commit()
    return {"ok": True}


class SkGhiVao(_BM_hdc):
    quy_id: int | None = None           # không cần khi lệnh 0 ₫ (công nợ 100%)
    don_mua_id: int | None = None
    cong_no_id: int | None = None
    sao_ke_dong_id: int | None = None
    so_tien: Decimal | None = None


@router.post("/sao-ke/ghi-chi")
def sao_ke_ghi_chi(data: SkGhiVao, db: Session = Depends(get_db),
                   nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """Vỏ bắt lỗi tạm — lỗi thật hiện rõ trong thông báo thay vì 500 câm."""
    try:
        return _sao_ke_ghi_chi_lo(data, db, nd)
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        tb = traceback.format_exc().strip().splitlines()
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            f"DBG {type(e).__name__}: {e} | " + " | ".join(tb[-3:]))


def _sao_ke_ghi_chi_lo(data: SkGhiVao, db: Session, nd: NguoiDung):
    """✔ ĐÃ CHI: tạo PHIẾU CHI chờ duyệt (qua hạn mức + quỹ như mọi phiếu) + đánh dấu
    lệnh ngân hàng ĐÃ CHI + gắn vết vào dòng sao kê (nếu ghi từ Danh mục thanh toán)."""
    from ..models import DonMua, LenhChiBank, SaoKeDong
    from ..nhac_viec_service import gio_hien_tai
    if not data.don_mua_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Thiếu đơn mua")
    dm = db.get(DonMua, data.don_mua_id)
    if dm is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đơn mua")
    so_tien = Decimal(str(int(float(data.so_tien or 0))))
    if so_tien <= 0:
        # 💳 CÔNG NỢ 100%: lệnh 0 ₫ — KHÔNG chi tiền, KHÔNG tạo phiếu. Đóng lệnh (xuống Lịch sử
        # thực chi), gỡ PO khỏi bảng chờ, bảo đảm TOÀN BỘ giá trị PO nằm ở Công nợ phải trả.
        lcb0 = (db.query(LenhChiBank).filter_by(don_mua_id=dm.id, trang_thai="DA_DUYET")
                .order_by(LenhChiBank.id.desc()).first())
        if lcb0 is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "PO này không có lệnh đã duyệt đang chờ — không có gì để đóng")
        from .ncc import _dam_bao_cong_no_po
        _dam_bao_cong_no_po(db, dm)
        dm.cho_lenh_bank = False
        lcb0.trang_thai = "DA_CHI"
        lcb0.chi_luc = gio_hien_tai()
        lcb0.ghi_chu = "Công nợ 100% — không chi tiền, toàn bộ giá trị PO ở Công nợ phải trả"[:200]
        ghi_audit(db, nd.id, "CONG_NO_100", "lenh_chi_bank", lcb0.id,
                  moi={"po": dm.so, "tong_tien": float(dm.tong_tien or 0)})
        db.commit()
        return {"ok": True, "phieu_so": None, "cong_no_100": True,
                "tong_cong_no": float(dm.tong_tien or 0)}
    if not data.quy_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chọn sổ quỹ ngân hàng phát sinh giao dịch")
    # 🔒 BẮT BUỘC QUA DUYỆT CHI: PO phải có lệnh chi ĐÃ DUYỆT đang chờ thực chi — không có thì không ghi «đã chi»
    if (db.query(LenhChiBank.id).filter_by(don_mua_id=dm.id, trang_thai="DA_DUYET").first()) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"PO {dm.so or dm.id} chưa có LỆNH CHI ĐÃ DUYỆT ở «Nhà cung cấp → Duyệt chi Ngân Hàng» — "
                            "đề nghị thanh toán ở Thanh toán mua hàng và chờ CEO/KTT duyệt chi trước, rồi mới ✔ Đã chi.")
    d0 = db.get(SaoKeDong, data.sao_ke_dong_id) if data.sao_ke_dong_id else None
    cn = db.query(CongNo).filter_by(don_mua_id=dm.id).with_for_update().first()
    # 🔒 KHÔNG BAO GIỜ chi vượt: (1) còn phải trả trên sổ công nợ; (2) phần ĐỢT còn phải chi của lệnh đã duyệt (mig 129)
    if cn is not None:
        _con_cn = Decimal(cn.so_tien or 0) - Decimal(cn.da_thanh_toan or 0)
        if so_tien > _con_cn:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"Số chi {so_tien:,.0f} ₫ VƯỢT còn phải trả {max(_con_cn, Decimal(0)):,.0f} ₫ của PO "
                                f"{dm.so or dm.id} trên sổ công nợ — không ghi để tránh trả trùng; kiểm tra lại số tiền / các đợt đã trả.")
    _lcb_hl = (db.query(LenhChiBank).filter_by(don_mua_id=dm.id, trang_thai="DA_DUYET")
               .order_by(LenhChiBank.id.desc()).first())
    if _lcb_hl is not None:
        from .ncc import _dot_chi_po
        _tran = Decimal(str(int(_dot_chi_po(db, _lcb_hl, dm))))
        if so_tien > _tran:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"Số chi {so_tien:,.0f} ₫ vượt phần ĐỢT còn phải chi của lệnh đã duyệt ({_tran:,.0f} ₫) — "
                                "lệnh này chỉ còn chi được đúng số đó; sửa số tiền hoặc đề nghị lại ở Thanh toán mua hàng.")
    p = PhieuThuChi(loai="CHI", quy_id=data.quy_id, so_tien=so_tien,
                    ngay=(d0.ngay if (d0 is not None and d0.ngay) else date.today()),
                    dien_giai=(f"Chi ngân hàng theo sao kê — PO {dm.so or dm.id}")[:200],
                    nha_cung_cap_id=dm.nha_cung_cap_id,
                    cong_no_id=None,   # công nợ cấn NGAY bên dưới — phiếu chỉ ghi quỹ + bút toán khi duyệt
                    don_hang_id=dm.don_hang_id, trang_thai="CHO_DUYET",
                    nguoi_tao=nhan_vien_id_cua(db, nd.id))
    db.add(p)
    db.flush()
    p.so = f"PC-{date.today():%Y%m%d}-{p.id}"
    dm.cho_lenh_bank = False
    lcb = (db.query(LenhChiBank).filter_by(don_mua_id=dm.id, trang_thai="DA_DUYET")
           .order_by(LenhChiBank.id.desc()).first())
    if lcb is not None:
        lcb.trang_thai = "DA_CHI"
        lcb.chi_luc = gio_hien_tai()
        p.lenh_chi_id = lcb.id           # nhớ lệnh — phiếu bị từ chối/hủy sẽ mở lại lệnh
    # ✔ NGÂN HÀNG ĐÃ CHI THẬT → cập nhật NGAY công nợ (Đã trả ↑, Còn lại ↓) và tất toán PO
    # khi đủ 100% (PO sang Kiểm soát). Sổ quỹ + bút toán ghi khi kế toán duyệt phiếu.
    if cn is not None:
        from ..models import ThanhToan as _TT
        con_lai_cn = Decimal(cn.so_tien or 0) - Decimal(cn.da_thanh_toan or 0)
        ap = min(so_tien, con_lai_cn) if con_lai_cn > 0 else Decimal(0)
        if ap > 0:
            db.add(_TT(cong_no_id=cn.id, so_tien=ap,
                       ngay=(d0.ngay if (d0 is not None and d0.ngay) else date.today()),
                       hinh_thuc="CK"))
            cn.da_thanh_toan = Decimal(cn.da_thanh_toan or 0) + ap
            du_cn = Decimal(cn.da_thanh_toan) >= Decimal(cn.so_tien or 0)
            cn.trang_thai = "DA_TRA" if du_cn else "TRA_MOT_PHAN"
            if du_cn:
                dm.tt_du = True
                if not dm.ngay_tt_du:
                    dm.ngay_tt_du = date.today()
    # 📒 TỰ GHI SỔ: lệnh đã được CEO/KTT duyệt + ngân hàng đã chi thật → phiếu vào sổ quỹ + bút toán NGAY
    da_ghi_so = False
    if lcb is not None:
        _tu_ghi_so_theo_lenh(db, p, lcb, nd.id)
        da_ghi_so = True
    if d0 is not None:
        d0.khop_loai = "DA_CHI_SK"
        d0.khop_id = p.id
        d0.khop_mo_ta = (f"Phiếu {p.so} — PO {dm.so or dm.id} "
                         + ("(đã ghi sổ)" if da_ghi_so else "(chờ duyệt phiếu)"))[:300]
    ghi_audit(db, nd.id, "SAO_KE_GHI_CHI", "phieu_thu_chi", p.id,
              moi={"po": dm.so, "so_tien": float(so_tien), "quy_id": data.quy_id, "da_ghi_so": da_ghi_so})
    if da_ghi_so:
        _snapshot_so_quy(db, "TU GHI SO " + (p.so or f"PC-{p.id}"))
        from ..fin_snapshot import snapshot_financial
        snapshot_financial(db, "TU GHI SO " + (p.so or f"PC-{p.id}"))
    db.commit()
    return {"ok": True, "phieu_so": p.so, "da_ghi_so": da_ghi_so,
            "canh_bao_quy": _canh_bao_quy_am(db, data.quy_id) if da_ghi_so else None}


@router.post("/sao-ke/ghi-thu")
def sao_ke_ghi_thu(data: SkGhiVao, db: Session = Depends(get_db),
                   nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """✔ GHI THU: tạo PHIẾU THU cấn công nợ bán hàng (chờ duyệt) từ dòng sao kê tiền vào."""
    from ..models import SaoKeDong
    if not data.cong_no_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Thiếu công nợ")
    cn = db.query(CongNo).filter_by(id=data.cong_no_id).with_for_update().first()
    if cn is None or cn.loai != "PHAI_THU":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Công nợ không hợp lệ (phải là PHẢI THU)")
    so_tien = Decimal(str(int(float(data.so_tien or 0))))
    con_lai = Decimal(cn.so_tien or 0) - Decimal(cn.da_thanh_toan or 0)
    if so_tien <= 0 or so_tien > con_lai:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Số tiền phải > 0 và không vượt còn phải thu ({float(con_lai):,.0f}đ)")
    d0 = db.get(SaoKeDong, data.sao_ke_dong_id) if data.sao_ke_dong_id else None
    p = PhieuThuChi(loai="THU", quy_id=data.quy_id, so_tien=so_tien,
                    ngay=(d0.ngay if (d0 is not None and d0.ngay) else date.today()),
                    dien_giai=(f"Thu ngân hàng theo sao kê — công nợ #CN{cn.id}"
                               + (f" · HĐ {cn.so_ct}" if cn.so_ct else ""))[:200],
                    khach_hang_id=cn.khach_hang_id, cong_no_id=cn.id,
                    don_hang_id=cn.don_hang_id, trang_thai="CHO_DUYET",
                    nguoi_tao=nhan_vien_id_cua(db, nd.id))
    db.add(p)
    db.flush()
    p.so = f"PT-{date.today():%Y%m%d}-{p.id}"
    if d0 is not None:
        d0.khop_loai = "GHI_THU_SK"
        d0.khop_id = p.id
        d0.khop_mo_ta = (f"Phiếu {p.so} — thu công nợ #CN{cn.id} (chờ duyệt phiếu)")[:300]
    ghi_audit(db, nd.id, "SAO_KE_GHI_THU", "phieu_thu_chi", p.id,
              moi={"cong_no_id": cn.id, "so_tien": float(so_tien), "quy_id": data.quy_id})
    db.commit()
    return {"ok": True, "phieu_so": p.so}


class SkTaoPhieuVao(_BM_hdc):
    quy_id: int
    tk_doi_ung: str | None = None


@router.post("/sao-ke-dong/{d_id}/tao-phieu")
def sao_ke_tao_phieu(d_id: int, data: SkTaoPhieuVao, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """➕ Tạo phiếu thu/chi từ 1 dòng sao kê CHƯA có trong app (nội bộ / phí / lương /
    khoản lịch sử...) — phiếu CHỜ DUYỆT, TK đối ứng chọn từ danh mục."""
    from ..models import SaoKeDong
    d = db.get(SaoKeDong, d_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy dòng sao kê")
    if d.khop_loai in ("DA_CHI_SK", "GHI_THU_SK", "PHIEU_SK"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dòng này đã được ghi phiếu rồi")
    vao = float(d.tien_vao or 0)
    ra = float(d.tien_ra or 0)
    so_tien = Decimal(str(int(vao or ra)))
    if so_tien <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dòng không có số tiền")
    tk = (data.tk_doi_ung or "").strip()[:20] or None
    TK_HOP_LE = {"111", "112", "113", "131", "141", "331", "334", "3331", "3334",
                 "3383", "3384", "3386", "411", "341", "515", "635", "642", "711", "811", "1331"}
    if tk and tk not in TK_HOP_LE:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"TK '{tk}' không thuộc danh mục cho phép: " + ", ".join(sorted(TK_HOP_LE)))
    p = PhieuThuChi(loai=("THU" if vao > 0 else "CHI"), quy_id=data.quy_id, so_tien=so_tien,
                    ngay=(d.ngay or date.today()),
                    dien_giai=(f"[Sao kê] {(d.dien_giai or '')}")[:200],
                    tk_doi_ung=tk, trang_thai="CHO_DUYET",
                    nguoi_tao=nhan_vien_id_cua(db, nd.id))
    db.add(p)
    db.flush()
    p.so = f"{'PT' if vao > 0 else 'PC'}-{date.today():%Y%m%d}-{p.id}"
    d.khop_loai = "PHIEU_SK"
    d.khop_id = p.id
    d.khop_mo_ta = (f"Phiếu {p.so} (chờ duyệt)" + (f" · TK {tk}" if tk else ""))[:300]
    ghi_audit(db, nd.id, "SAO_KE_TAO_PHIEU", "phieu_thu_chi", p.id,
              moi={"sao_ke_dong": d.id, "so_tien": float(so_tien), "tk": tk})
    db.commit()
    return {"ok": True, "phieu_so": p.so}


class SkGhiGopVao(_BM_hdc):
    quy_id: int
    cong_no_ids: list[int]


@router.post("/sao-ke-dong/{d_id}/ghi-chi-gop")
def sao_ke_ghi_chi_gop(d_id: int, data: SkGhiGopVao, db: Session = Depends(get_db),
                       nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """✔ GHI CHI GỘP: 1 dòng sao kê trả NHIỀU hóa đơn — tạo mỗi công nợ 1 phiếu chi
    (số tiền = còn lại của khoản đó), tất cả CHỜ DUYỆT."""
    from ..models import SaoKeDong, NhaCungCap
    d = db.get(SaoKeDong, d_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy dòng sao kê")
    if d.khop_loai in ("DA_CHI_SK", "GHI_THU_SK", "PHIEU_SK"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dòng này đã được ghi rồi")
    ra = float(d.tien_ra or 0)
    if ra <= 0 or not data.cong_no_ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dòng phải là tiền ra và chọn ít nhất 1 công nợ")
    cns = [db.query(CongNo).filter_by(id=cid).with_for_update().first() for cid in data.cong_no_ids[:5]]
    cns = [c for c in cns if c is not None and c.loai == "PHAI_TRA"]
    if not cns:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Không tìm thấy công nợ hợp lệ")
    tong_cn = sum(float(c.so_tien or 0) - float(c.da_thanh_toan or 0) for c in cns)
    if abs(tong_cn - ra) > max(1000.0, ra * 0.01):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Tổng còn lại các công nợ ({tong_cn:,.0f}đ) lệch quá 1% so với dòng sao kê ({ra:,.0f}đ)")
    so_phieu = []
    for c in cns:
        con = Decimal(str(int(float(c.so_tien or 0) - float(c.da_thanh_toan or 0))))
        if con <= 0:
            continue
        nc0 = db.get(NhaCungCap, c.nha_cung_cap_id) if c.nha_cung_cap_id else None
        p = PhieuThuChi(loai="CHI", quy_id=data.quy_id, so_tien=con,
                        ngay=(d.ngay or date.today()),
                        dien_giai=(f"[Sao kê gộp] trả {nc0.ten if nc0 else 'NCC'}"
                                   + (f" — HĐ {c.so_ct}" if c.so_ct else f" — CN{c.id}"))[:200],
                        nha_cung_cap_id=c.nha_cung_cap_id, cong_no_id=c.id,
                        don_hang_id=c.don_hang_id, trang_thai="CHO_DUYET",
                        nguoi_tao=nhan_vien_id_cua(db, nd.id))
        db.add(p)
        db.flush()
        p.so = f"PC-{date.today():%Y%m%d}-{p.id}"
        _day_tam_ung_sang_duyet_chi(db, p, nd.id)   # 🔒 trả công nợ NCC phải qua Duyệt chi Ngân Hàng
        so_phieu.append(p.so)
    d.khop_loai = "PHIEU_SK"
    d.khop_mo_ta = (f"{len(so_phieu)} phiếu chi gộp: " + ", ".join(so_phieu) + " (chờ duyệt)")[:300]
    ghi_audit(db, nd.id, "SAO_KE_GHI_CHI_GOP", "sao_ke_dong", d.id,
              moi={"phieu": so_phieu, "tong": float(ra), "quy_id": data.quy_id})
    db.commit()
    return {"ok": True, "so_phieu": so_phieu}


@router.post("/sao-ke-dong/{d_id}/ghi-chi-phan")
def sao_ke_ghi_chi_phan(d_id: int, data: SkGhiVao, db: Session = Depends(get_db),
                        nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """✔ GHI CHI MỘT PHẦN: dòng sao kê trả MỘT PHẦN một khoản công nợ NCC —
    tạo phiếu chi đúng số tiền dòng, cấn vào khoản công nợ đó (chờ duyệt)."""
    from ..models import SaoKeDong, NhaCungCap
    d = db.get(SaoKeDong, d_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy dòng sao kê")
    if d.khop_loai in ("DA_CHI_SK", "GHI_THU_SK", "PHIEU_SK"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dòng này đã được ghi rồi")
    if not data.cong_no_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Thiếu công nợ")
    cn = db.query(CongNo).filter_by(id=data.cong_no_id).with_for_update().first()
    if cn is None or cn.loai != "PHAI_TRA":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Công nợ không hợp lệ (phải là PHẢI TRẢ)")
    so_tien = Decimal(str(int(float(data.so_tien or 0))))
    con_lai = Decimal(cn.so_tien or 0) - Decimal(cn.da_thanh_toan or 0)
    if so_tien <= 0 or so_tien > con_lai:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Số tiền phải > 0 và không vượt còn phải trả ({float(con_lai):,.0f}đ)")
    nc0 = db.get(NhaCungCap, cn.nha_cung_cap_id) if cn.nha_cung_cap_id else None
    p = PhieuThuChi(loai="CHI", quy_id=data.quy_id, so_tien=so_tien,
                    ngay=(d.ngay or date.today()),
                    dien_giai=(f"[Sao kê] trả một phần {nc0.ten if nc0 else 'NCC'}"
                               + (f" — HĐ {cn.so_ct}" if cn.so_ct else f" — CN{cn.id}"))[:200],
                    nha_cung_cap_id=cn.nha_cung_cap_id, cong_no_id=cn.id,
                    don_hang_id=cn.don_hang_id, trang_thai="CHO_DUYET",
                    nguoi_tao=nhan_vien_id_cua(db, nd.id))
    db.add(p)
    db.flush()
    p.so = f"PC-{date.today():%Y%m%d}-{p.id}"
    _day_tam_ung_sang_duyet_chi(db, p, nd.id)       # 🔒 trả công nợ NCC phải qua Duyệt chi Ngân Hàng
    d.khop_loai = "PHIEU_SK"
    d.khop_id = p.id
    d.khop_mo_ta = (f"Phiếu {p.so} — trả một phần CN{cn.id} (chờ duyệt)")[:300]
    ghi_audit(db, nd.id, "SAO_KE_GHI_CHI_PHAN", "phieu_thu_chi", p.id,
              moi={"cong_no_id": cn.id, "so_tien": float(so_tien), "quy_id": data.quy_id})
    db.commit()
    return {"ok": True, "phieu_so": p.so}


# =====================================================================================
# 📨 THƯ KHÁCH HÀNG VỀ HÓA ĐƠN BÁN / THANH TOÁN (mig 137): AI đọc thư khách gửi về hộp thư
# công ty (xác nhận đã nhận HĐ · báo chuyển khoản · yêu cầu điều chỉnh · hỏi HĐ) → hàng chờ,
# tự khớp khách (email), hóa đơn bán (số HĐ), công nợ phải thu; kế toán ghi thu / ghi nhận / tạo việc.
# =====================================================================================
import re as _tkc_re
import unicodedata as _tkc_ud
from pydantic import BaseModel as _TkcBase

TKC_LOAI = {"XAC_NHAN_NHAN_HD": "Khách xác nhận đã nhận hóa đơn", "THONG_BAO_THANH_TOAN": "Khách báo đã thanh toán",
            "YEU_CAU_DIEU_CHINH": "Yêu cầu điều chỉnh / hủy hóa đơn", "HOI_HOA_DON": "Hỏi / xin gửi lại hóa đơn",
            "KHAC": "Khác"}
_TKC_TU_KHOA = ("hoa don", "invoice", "thanh toan", "payment", "chuyen khoan", "remittance", "uy nhiem chi", " unc",
                "da nhan", "cong no", "dieu chinh", "sai sot", "hoan tien", "debit note", "credit note", "receipt")
_TKC_TU_DONG = ("no-reply", "noreply", "no_reply", "donotreply", "do-not-reply", "mailer-daemon", "postmaster", "notification")
# tiêu đề kiểu hệ thống HĐĐT / NCC gửi hóa đơn MUA cho công ty — không phải thư khách
_TKC_TD_NCC = ("gui hoa don dien tu", "gui hoa don", "thong bao phat hanh", "xuat hoa don cho quy khach", "hoa don dien tu so",
               "thong bao hoa don dien tu", "cong van thong bao")
_TKC_MIEN_CHUNG = ("gmail.com", "yahoo.com", "yahoo.com.vn", "hotmail.com", "outlook.com", "icloud.com", "live.com")


def _tkc_kd(s: str) -> str:
    s = _tkc_ud.normalize("NFD", s or "")
    s = "".join(c for c in s if _tkc_ud.category(c) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").lower()


def _tkc_email_khach(db) -> tuple[dict, dict]:
    """(email → khach_hang_id, tên miền → khach_hang_id) — email chính + người liên hệ phụ; tên miền chỉ khi
    miền riêng của công ty (không phải gmail/yahoo…) và chỉ trỏ tới MỘT khách."""
    from ..models import KhachHang
    out, mien, mien_trung = {}, {}, set()
    for k in db.query(KhachHang).all():
        emails = [(k.email or "").strip().lower()]
        for lh in (k.lien_he_phu or []) if isinstance(k.lien_he_phu, list) else []:
            emails.append(str((lh or {}).get("email") or "").strip().lower())
        for e in emails:
            if not e or "@" not in e:
                continue
            if e not in out:
                out[e] = k.id
            d = e.split("@")[-1]
            if d and d not in _TKC_MIEN_CHUNG:
                if d in mien and mien[d] != k.id:
                    mien_trung.add(d)
                mien.setdefault(d, k.id)
    for d in mien_trung:
        mien.pop(d, None)
    return out, mien


def _tkc_doc_regex(tieu_de: str, nd: str) -> dict:
    """Bộ đọc dự phòng khi AI tắt / lỗi: phân loại theo từ khóa, nhặt số HĐ · số tiền · ngày."""
    t = _tkc_kd((tieu_de or "") + " \n " + (nd or "")[:3000])
    if any(k in t for k in ("dieu chinh", "sai sot", "huy hoa don", "thay the", "xuat lai", "sai ")):
        loai = "YEU_CAU_DIEU_CHINH"
    elif any(k in t for k in ("da chuyen", "da thanh toan", "uy nhiem chi", " unc", "remittance", "payment advice", "chuyen khoan")):
        loai = "THONG_BAO_THANH_TOAN"
    elif any(k in t for k in ("da nhan hoa don", "da nhan duoc hoa don", "received the invoice", "xac nhan da nhan")):
        loai = "XAC_NHAN_NHAN_HD"
    elif any(k in t for k in ("gui hoa don", "xin hoa don", "chua nhan duoc hoa don", "send the invoice", "invoice for")):
        loai = "HOI_HOA_DON"
    else:
        loai = "KHAC"
    so_hd = None
    m = _tkc_re.search(r"(?:so\s*(?:hd|hoa\s*don)|invoice\s*(?:no\.?|number|#)?|hoa\s*don\s*(?:so)?)\s*[:#]?\s*([a-z0-9][a-z0-9/\-]{2,20})", t)
    if m:
        so_hd = m.group(1).upper()
    so_tien = None
    nums = [int(_tkc_re.sub(r"[.,]", "", x)) for x in _tkc_re.findall(r"\b\d{1,3}(?:[.,]\d{3}){1,4}\b", t)]
    nums = [n for n in nums if n >= 100000]
    if nums:
        so_tien = max(nums)
    ngay = None
    m2 = _tkc_re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b", t)
    if m2:
        try:
            ngay = date(int(m2.group(3)), int(m2.group(2)), int(m2.group(1))).isoformat()
        except ValueError:
            ngay = None
    return {"loai": loai, "so_hoa_don": so_hd, "so_tien": so_tien, "ngay_chuyen": ngay}


def _tkc_so_chuan(s: str) -> str:
    return _tkc_re.sub(r"\D", "", s or "").lstrip("0")


def _tkc_khop_hoa_don(db, so_hoa_don: str | None, khach_hang_id: int | None):
    """Tìm hóa đơn BÁN theo số (so sánh phần chữ số, bỏ số 0 đầu); ưu tiên đúng khách."""
    from ..models import HoaDon
    if not so_hoa_don:
        return None
    for tok in [x.strip() for x in str(so_hoa_don).split(",") if x.strip()][:4]:
        chuan = _tkc_so_chuan(tok)
        if len(chuan) < 2:
            continue
        cands = db.query(HoaDon).filter(HoaDon.loai == "BAN", HoaDon.so.isnot(None),
                                        HoaDon.so.ilike(f"%{chuan[-3:]}%")).order_by(HoaDon.id.desc()).limit(80).all()
        khop = [h for h in cands if _tkc_so_chuan(h.so) == chuan]
        if not khop:
            continue
        if khach_hang_id:
            cung = [h for h in khop if h.khach_hang_id == khach_hang_id]
            if cung:
                return cung[0]
        return khop[0]
    return None


def _tkc_ung_vien(db, khach_hang_id: int | None):
    from ..models import CongNo, HoaDon
    if not khach_hang_id:
        return []
    out = []
    for cn in db.query(CongNo).filter(CongNo.loai == "PHAI_THU", CongNo.khach_hang_id == khach_hang_id,
                                      CongNo.trang_thai != "THU_DU").order_by(CongNo.id.desc()).limit(15).all():
        hd = db.get(HoaDon, cn.hoa_don_id) if cn.hoa_don_id else None
        out.append({"cong_no_id": cn.id, "hoa_don_id": cn.hoa_don_id, "hoa_don_so": (hd.so if hd else None) or cn.so_ct,
                    "so_tien": float(cn.so_tien or 0), "con_lai": float((cn.so_tien or 0) - (cn.da_thanh_toan or 0)),
                    "han": str(cn.han) if cn.han else None})
    return out


def _tkc_khop(db, r):
    """Khớp hóa đơn bán + công nợ phải thu cho một thư (không ghi đè lựa chọn tay đã có)."""
    from ..models import CongNo, HoaDon
    hd = None
    if not r.hoa_don_id:
        hd = _tkc_khop_hoa_don(db, r.so_hoa_don, r.khach_hang_id)
        if hd is not None:
            r.hoa_don_id = hd.id
            if not r.khach_hang_id and hd.khach_hang_id:
                r.khach_hang_id = hd.khach_hang_id
    if not r.cong_no_id:
        if r.hoa_don_id:
            cn = db.query(CongNo).filter(CongNo.loai == "PHAI_THU", CongNo.hoa_don_id == r.hoa_don_id).first()
            if cn is not None:
                r.cong_no_id = cn.id
        if not r.cong_no_id and r.khach_hang_id:
            uv = _tkc_ung_vien(db, r.khach_hang_id)
            st = float(r.so_tien or 0)
            if len(uv) == 1:
                r.cong_no_id = uv[0]["cong_no_id"]
            elif st > 0:
                dung = [u for u in uv if abs(u["con_lai"] - st) <= max(1000.0, st * 0.005) or abs(u["so_tien"] - st) <= max(1000.0, st * 0.005)]
                if len(dung) == 1:
                    r.cong_no_id = dung[0]["cong_no_id"]


def quet_thu_khach_email(tu_ngay: date | None, db: Session, nd: NguoiDung) -> dict:
    """🤖 Quét hộp thư công ty tìm thư KHÁCH về hóa đơn bán / thanh toán → hàng chờ kt_thu_khach_cho.
    Bỏ qua: thư NCC (đã có luồng hóa đơn mua), thư công ty tự gửi (trừ chuyển tiếp), thư đã vào hàng chờ hóa đơn mua."""
    from ..inbound_gateway import lay_inbound_provider
    from ..ai_gateway import doc_thu_khach_hoa_don
    from ..models import KtThuKhachCho, KtHoaDonCho, NhaCungCap, CtNccEmail, KhachHang
    from ..nhac_viec_service import gio_hien_tai
    from ..config import settings as _st
    from datetime import timedelta as _td
    from email.utils import parsedate_to_datetime as _pd
    prov = lay_inbound_provider()
    moc = tu_ngay or (date.today() - _td(days=30))
    try:
        thu = prov.lay_thu(moc) if hasattr(prov, "lay_thu") else prov.lay_thu_moi()
    except Exception as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Không đọc được hộp thư ({prov.ten}): {str(e)[:150]}")
    email_kh, mien_kh = _tkc_email_khach(db)
    email_ncc = {(n.email or "").strip().lower() for n in db.query(NhaCungCap).all()} | \
                {(e.email or "").strip().lower() for e in db.query(CtNccEmail).all()}
    email_ncc.discard("")
    mien_cty = ((_st.email_from_ncc or _st.email_from or "").split("@")[-1] or "").strip().lower()
    ds_kh = db.query(KhachHang).all()
    them = trung = dung_ai = khong_khop = con_lai = ai_loi_n = 0
    ai_loi = None
    GIOI_HAN = 20
    for m in thu:
        mid = (m.get("message_id") or "").strip()[:250] or None
        if mid and db.query(KtThuKhachCho).filter_by(message_id=mid).first() is not None:
            trung += 1
            continue
        if mid and db.query(KtHoaDonCho).filter_by(message_id=mid).first() is not None:
            khong_khop += 1                                 # đã là hóa đơn MUA
            continue
        nguoi = (m.get("tu_email") or "").strip().lower()
        tieu_de = (m.get("tieu_de") or "")[:250]
        td = _tkc_kd(tieu_de)
        if nguoi in email_ncc:
            khong_khop += 1
            continue
        if mien_cty and nguoi.endswith("@" + mien_cty) and not any(x in td for x in ("fw:", "fwd:", "chuyen tiep")):
            khong_khop += 1
            continue
        nd_thu = (m.get("noi_dung") or "")
        kh_id = email_kh.get(nguoi) or mien_kh.get(nguoi.split("@")[-1] if "@" in nguoi else "")
        local = nguoi.split("@")[0]
        if not kh_id and any(x in local for x in _TKC_TU_DONG):
            khong_khop += 1                                 # hệ thống tự động (HĐĐT, vận chuyển…) — không phải khách
            continue
        if any(x in td for x in _TKC_TD_NCC):
            khong_khop += 1                                 # NCC / hệ thống HĐĐT gửi hóa đơn MUA cho công ty
            continue
        van_ban = td + " " + _tkc_kd(nd_thu[:2500])
        co_tu_khoa = any(k in van_ban for k in _TKC_TU_KHOA)
        if not co_tu_khoa:
            khong_khop += 1                                 # không nói về hóa đơn / thanh toán
            continue
        if them >= GIOI_HAN:
            con_lai += 1
            continue
        info = None
        ai_hong = False
        try:
            info = doc_thu_khach_hoa_don(tieu_de, nd_thu, bao_loi=True)
        except Exception as e:
            ai_hong = True
            ai_loi_n += 1
            if ai_loi is None:
                ai_loi = str(e)[:200]
        if info is not None:
            dung_ai += 1
        elif ai_hong:
            khong_khop += 1                                 # AI LỖI (trần chi tiêu, mạng…) → bỏ qua, lượt sau đọc lại (không lưu nên không trùng)
            continue
        elif kh_id:
            info = _tkc_doc_regex(tieu_de, nd_thu)          # AI TẮT theo cấu hình: chỉ đọc regex cho thư của KHÁCH đã biết
        else:
            khong_khop += 1                                 # người lạ mà không có AI → bỏ
            continue
        loai = str(info.get("loai") or "KHAC")
        if loai == "KHONG_PHAI_KHACH":
            khong_khop += 1                                 # AI: NCC / HĐĐT / vận chuyển / quảng cáo… → bỏ
            continue
        if loai not in TKC_LOAI or loai == "KHAC":
            khong_khop += 1                                 # không nói về hóa đơn / thanh toán (kể cả khách đã biết) → bỏ
            continue
        if not kh_id and info.get("khach_ten"):
            kt = _tkc_kd(str(info.get("khach_ten")))
            for k in ds_kh:
                tk_ = _tkc_kd(k.ten)
                if tk_ and (tk_ in kt or kt in tk_):
                    kh_id = k.id
                    break
        ngay_thu = None
        try:
            ngay_thu = _pd(m.get("ngay")).date() if m.get("ngay") else None
        except Exception:
            ngay_thu = None
        so_tien = None
        try:
            so_tien = int(float(info.get("so_tien"))) if info.get("so_tien") not in (None, "") else None
        except (TypeError, ValueError):
            so_tien = None
        ngay_ck = None
        try:
            ngay_ck = date.fromisoformat(str(info.get("ngay_chuyen"))[:10]) if info.get("ngay_chuyen") else None
        except ValueError:
            ngay_ck = None
        r = KtThuKhachCho(message_id=mid, tu_email=(nguoi[:160] or None), tieu_de=(tieu_de or None),
                          noi_dung=nd_thu[:4000] or None, ngay_thu=ngay_thu, khach_hang_id=kh_id,
                          ai_khach_ten=(str(info.get("khach_ten") or "")[:200] or None), loai=loai,
                          so_hoa_don=(str(info.get("so_hoa_don") or "")[:80] or None), so_tien=so_tien, ngay_chuyen=ngay_ck,
                          ngan_hang=(str(info.get("ngan_hang") or "")[:120] or None),
                          ma_don=(str(info.get("ma_don") or "")[:60] or None),
                          ai_tom_tat=(str(info.get("tom_tat") or "")[:400] or None),
                          trang_thai="CHO_XAC_NHAN", tao_luc=gio_hien_tai())
        _tkc_khop(db, r)
        db.add(r)
        them += 1
    db.commit()
    ghi_audit(db, nd.id, "QUET_THU_KHACH", "kt_thu_khach_cho", None,
              moi={"tu_ngay": str(moc), "thu_moi": len(thu), "da_them": them, "ai": dung_ai, "con_lai": con_lai,
                   "ai_loi": ai_loi, "ai_loi_n": ai_loi_n})
    db.commit()
    return {"ok": True, "che_do": prov.ten, "thu_moi": len(thu), "tu_ngay": str(moc), "da_them": them,
            "trung_bo_qua": trung, "ai": dung_ai, "khong_khop": khong_khop, "con_lai": con_lai,
            "ai_loi": ai_loi, "ai_loi_n": ai_loi_n}


class TkcThuAiVao(_TkcBase):
    tieu_de: str = ""
    noi_dung: str = ""


@router.post("/thu-khach-cho/thu-ai")
def thu_ai_thu_khach(data: TkcThuAiVao, db: Session = Depends(get_db), _=Depends(chi_vai_tro("CEO", "ADMIN", "KTT"))):
    """🧪 Thử AI phân loại một thư (chẩn đoán) — trả kết quả hoặc lỗi rõ ràng."""
    from ..ai_gateway import doc_thu_khach_hoa_don
    try:
        return {"ok": True, "ket_qua": doc_thu_khach_hoa_don(data.tieu_de, data.noi_dung, bao_loi=True)}
    except Exception as e:
        return {"ok": False, "loi": str(e)[:300]}


def _tkc_dict(db, r) -> dict:
    from ..models import KhachHang, HoaDon, CongNo
    kh = db.get(KhachHang, r.khach_hang_id) if r.khach_hang_id else None
    hd = db.get(HoaDon, r.hoa_don_id) if r.hoa_don_id else None
    cn = db.get(CongNo, r.cong_no_id) if r.cong_no_id else None
    return {"id": r.id, "tu_email": r.tu_email, "tieu_de": r.tieu_de, "noi_dung": r.noi_dung,
            "ngay_thu": str(r.ngay_thu) if r.ngay_thu else None,
            "khach_hang_id": r.khach_hang_id, "khach_ten": kh.ten if kh else None, "ai_khach_ten": r.ai_khach_ten,
            "loai": r.loai, "loai_ten": TKC_LOAI.get(r.loai, r.loai), "so_hoa_don": r.so_hoa_don,
            "so_tien": float(r.so_tien) if r.so_tien is not None else None,
            "ngay_chuyen": str(r.ngay_chuyen) if r.ngay_chuyen else None, "ngan_hang": r.ngan_hang, "ma_don": r.ma_don,
            "ai_tom_tat": r.ai_tom_tat, "hoa_don_id": r.hoa_don_id, "hoa_don_so": hd.so if hd else None,
            "hoa_don_tong": float(hd.tong_tien or 0) if hd else None,
            "cong_no_id": r.cong_no_id,
            "cong_no": ({"so_tien": float(cn.so_tien or 0), "da_thanh_toan": float(cn.da_thanh_toan or 0),
                         "con_lai": float((cn.so_tien or 0) - (cn.da_thanh_toan or 0)), "trang_thai": cn.trang_thai}
                        if cn else None),
            "ung_vien": _tkc_ung_vien(db, r.khach_hang_id) if r.trang_thai == "CHO_XAC_NHAN" else [],
            "trang_thai": r.trang_thai, "ket_qua": r.ket_qua, "xu_ly_luc": str(r.xu_ly_luc)[:16] if r.xu_ly_luc else None}


class TkcSuaVao(_TkcBase):
    loai: str | None = None
    khach_hang_id: int | None = None
    so_hoa_don: str | None = None
    cong_no_id: int | None = None
    so_tien: Decimal | None = None
    ngay_chuyen: date | None = None


class TkcXuLyVao(_TkcBase):
    hanh_dong: str            # GHI_THU | GHI_NHAN | TAO_VIEC
    so_tien: Decimal | None = None
    ngay: date | None = None
    ghi_chu: str | None = None


@router.post("/thu-khach-cho/quet")
def quet_thu_khach_cho(tu_ngay: date | None = None, db: Session = Depends(get_db),
                       nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    return quet_thu_khach_email(tu_ngay, db, nd)


@router.get("/thu-khach-cho")
def ds_thu_khach_cho(tat_ca: bool = False, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    from ..models import KtThuKhachCho
    q = db.query(KtThuKhachCho)
    if not tat_ca:
        q = q.filter(KtThuKhachCho.trang_thai == "CHO_XAC_NHAN")
    return [_tkc_dict(db, r) for r in q.order_by(KtThuKhachCho.id.desc()).limit(300).all()]


@router.put("/thu-khach-cho/{tk_id}")
def sua_thu_khach_cho(tk_id: int, data: TkcSuaVao, db: Session = Depends(get_db),
                      nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    from ..models import KtThuKhachCho, CongNo
    r = db.get(KtThuKhachCho, tk_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy thư")
    if r.trang_thai != "CHO_XAC_NHAN":
        raise HTTPException(status.HTTP_409_CONFLICT, "Thư đã xử lý — không sửa")
    doi_kh = data.khach_hang_id is not None and data.khach_hang_id != r.khach_hang_id
    if data.loai is not None and data.loai in TKC_LOAI:
        r.loai = data.loai
    if data.khach_hang_id is not None:
        r.khach_hang_id = data.khach_hang_id or None
    if data.so_hoa_don is not None:
        r.so_hoa_don = (data.so_hoa_don or "").strip()[:80] or None
        r.hoa_don_id = None
    if data.so_tien is not None:
        r.so_tien = data.so_tien or None
    if data.ngay_chuyen is not None:
        r.ngay_chuyen = data.ngay_chuyen
    if data.cong_no_id is not None:
        if data.cong_no_id:
            cn = db.get(CongNo, data.cong_no_id)
            if cn is None or cn.loai != "PHAI_THU":
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Công nợ không hợp lệ (phải là khoản phải thu)")
            r.cong_no_id = cn.id
            if cn.hoa_don_id:
                r.hoa_don_id = cn.hoa_don_id
        else:
            r.cong_no_id = None
    if doi_kh:
        r.cong_no_id = None
        r.hoa_don_id = None
    _tkc_khop(db, r)
    db.commit()
    return _tkc_dict(db, r)


@router.post("/thu-khach-cho/{tk_id}/xu-ly")
def xu_ly_thu_khach_cho(tk_id: int, data: TkcXuLyVao, db: Session = Depends(get_db),
                        nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """GHI_THU: ghi tiền khách đã trả vào công nợ phải thu (ThanhToan + Nợ 112 / Có 131) ·
    GHI_NHAN: chỉ ghi vết (khách đã nhận HĐ / đã trả lời) · TAO_VIEC: nhắc việc điều chỉnh / gửi lại HĐ."""
    from ..models import KtThuKhachCho, CongNo, ThanhToan, NhacViec, HoaDon
    from ..hach_toan import hach_toan_thu_tien
    from ..nhac_viec_service import gio_hien_tai
    from ..deps import nhan_vien_id_cua
    from datetime import timedelta as _td
    r = db.get(KtThuKhachCho, tk_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy thư")
    if r.trang_thai != "CHO_XAC_NHAN":
        raise HTTPException(status.HTTP_409_CONFLICT, "Thư đã xử lý")
    hd_act = (data.hanh_dong or "").upper()
    kq = {"hanh_dong": hd_act}
    thong_bao = "Đã xử lý"
    if hd_act == "GHI_THU":
        if not r.cong_no_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chưa chọn công nợ phải thu để ghi tiền vào")
        cn = db.query(CongNo).filter_by(id=r.cong_no_id).with_for_update().first()
        if cn is None or cn.loai != "PHAI_THU":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Công nợ không hợp lệ")
        tt = Decimal(str(int(float(data.so_tien if data.so_tien is not None else (r.so_tien or 0)))))
        if tt <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Số tiền phải lớn hơn 0")
        con_lai = Decimal(cn.so_tien or 0) - Decimal(cn.da_thanh_toan or 0)
        if tt > con_lai:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"Số tiền {int(tt):,} vượt số còn phải thu {int(con_lai):,}".replace(",", "."))
        ngay = data.ngay or r.ngay_chuyen or date.today()
        db.add(ThanhToan(cong_no_id=cn.id, so_tien=tt, ngay=ngay, hinh_thuc="CK"))
        cn.da_thanh_toan = Decimal(cn.da_thanh_toan or 0) + tt
        cn.trang_thai = "THU_DU" if cn.da_thanh_toan >= Decimal(cn.so_tien or 0) else "THU_MOT_PHAN"
        hach_toan_thu_tien(db, cn, tt, tien_mat=False)
        cn.ghi_chu = (((cn.ghi_chu or "") + f" · Khách báo CK {ngay} (thư {r.tu_email or ''})").strip(" ·"))[:300]
        ghi_audit(db, nd.id, "THU_TIEN", "cong_no", cn.id, moi={"so_tien": float(tt), "trang_thai": cn.trang_thai, "tu_thu_khach": r.id})
        kq.update({"cong_no_id": cn.id, "so_tien": float(tt), "ngay": str(ngay), "trang_thai_cn": cn.trang_thai})
        thong_bao = f"Đã ghi thu {int(tt):,} đ vào công nợ #{cn.id} — {'thu đủ' if cn.trang_thai == 'THU_DU' else 'còn ' + format(int(Decimal(cn.so_tien or 0) - cn.da_thanh_toan), ',') + ' đ'}".replace(",", ".")
    elif hd_act == "GHI_NHAN":
        if r.cong_no_id:
            cn = db.get(CongNo, r.cong_no_id)
            if cn is not None:
                nhan = {"XAC_NHAN_NHAN_HD": "Khách xác nhận đã nhận HĐ", "THONG_BAO_THANH_TOAN": "Khách báo đã thanh toán",
                        "YEU_CAU_DIEU_CHINH": "Khách yêu cầu điều chỉnh HĐ", "HOI_HOA_DON": "Khách hỏi HĐ"}.get(r.loai, "Thư khách")
                cn.ghi_chu = (((cn.ghi_chu or "") + f" · {nhan} {r.ngay_thu or date.today()}").strip(" ·"))[:300]
        thong_bao = "Đã ghi nhận thư khách"
    elif hd_act == "TAO_VIEC":
        nv_id = nhan_vien_id_cua(db, nd.id)
        if not nv_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tài khoản chưa gắn hồ sơ nhân viên — không tạo được việc nhắc")
        bay_gio = gio_hien_tai()
        hd = db.get(HoaDon, r.hoa_don_id) if r.hoa_don_id else None
        tieu_de = f"{TKC_LOAI.get(r.loai, 'Thư khách')}: {r.tieu_de or ''}"[:300]
        v = NhacViec(nguoi_tao=nv_id, nhan_vien_id=nv_id, tieu_de=tieu_de, thoi_diem=bay_gio,
                     han_hoan_thanh=bay_gio + _td(days=2), muc_do="CAO" if r.loai == "YEU_CAU_DIEU_CHINH" else "BINH_THUONG",
                     ma_lien_quan=((hd.so if hd else None) or r.so_hoa_don or r.ma_don or None),
                     chuan_bi=(r.ai_tom_tat or None), ghi_chu=(f"Từ thư {r.tu_email or ''} ngày {r.ngay_thu or ''}. " + (data.ghi_chu or ""))[:1000],
                     trang_thai="CHO_LAM")
        db.add(v); db.flush()
        kq["nhac_viec_id"] = v.id
        thong_bao = "Đã tạo việc nhắc (Working time & Report → Work Reminder)"
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Hành động không hợp lệ")
    if data.ghi_chu:
        kq["ghi_chu"] = data.ghi_chu[:300]
    r.trang_thai, r.ket_qua, r.nguoi_xu_ly, r.xu_ly_luc = "DA_XU_LY", kq, nd.id, gio_hien_tai()
    ghi_audit(db, nd.id, "XU_LY", "kt_thu_khach_cho", r.id, moi=kq)
    db.commit()
    return {"ok": True, "thong_bao": thong_bao, "ket_qua": kq}


@router.post("/thu-khach-cho/{tk_id}/bo-qua")
def bo_qua_thu_khach_cho(tk_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    from ..models import KtThuKhachCho
    from ..nhac_viec_service import gio_hien_tai
    r = db.get(KtThuKhachCho, tk_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy thư")
    r.trang_thai, r.nguoi_xu_ly, r.xu_ly_luc = "BO_QUA", nd.id, gio_hien_tai()
    ghi_audit(db, nd.id, "BO_QUA", "kt_thu_khach_cho", r.id)
    db.commit()
    return {"ok": True}


@router.delete("/thu-khach-cho/{tk_id}")
def xoa_thu_khach_cho(tk_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC")),
                      __: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    from ..models import KtThuKhachCho
    r = db.get(KtThuKhachCho, tk_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy thư")
    ghi_audit(db, nd.id, "XOA", "kt_thu_khach_cho", tk_id, cu={"tieu_de": r.tieu_de})
    db.delete(r); db.commit()
    return {"ok": True}


# =====================================================================================
# 📤 HÓA ĐƠN BÁN ĐÃ GỬI KHÁCH (mig 138): thư công ty GỬI ĐI (Bcc về inf@) có hóa đơn → AI/regex đọc số HĐ,
# khách theo email người nhận → khớp hóa đơn bán → ghi gui_khach_luc/den lên hóa đơn (hiện ở bảng Hóa đơn bán
# và Công nợ phải thu). Chưa khớp → hàng chờ gắn tay. Cảnh báo hóa đơn bán phát hành > 3 ngày chưa gửi khách.
# =====================================================================================
_HDGK_TU_KHOA_TD = ("hoa don", "invoice", "hddt", "e-invoice")
_HDGK_TU_KHOA_TEP = ("hoa don", "hoadon", "invoice", "inv", "hd", "e-invoice")


def _hdgk_la_thu_hoa_don(td_kd: str, nd_kd: str, kems: list) -> bool:
    if any(k in td_kd for k in _HDGK_TU_KHOA_TD):
        return True
    for t in kems or []:
        fn = _tkc_kd(str(t.get("ten_file") or ""))
        if fn.endswith(".xml") or any(k in fn for k in _HDGK_TU_KHOA_TEP):
            return True
    return "hoa don so" in nd_kd or "so hoa don" in nd_kd or "invoice no" in nd_kd


def _hdgk_ghi_len_hoa_don(db, hd, luc, den, nguon="EMAIL"):
    """Ghi 'đã gửi khách' lên hóa đơn — giữ lần gửi SỚM NHẤT."""
    if hd is None:
        return
    if hd.gui_khach_luc is None or (luc is not None and luc < hd.gui_khach_luc):
        hd.gui_khach_luc = luc
        hd.gui_khach_den = (den or "")[:200] or hd.gui_khach_den
        hd.gui_khach_nguon = nguon


def quet_hd_gui_khach_email(tu_ngay: date | None, db: Session, nd: NguoiDung) -> dict:
    """📤 Quét thư CÔNG TY GỬI ĐI có hóa đơn (Bcc về hộp thư công ty) → khớp hóa đơn bán → đánh dấu đã gửi khách."""
    from ..inbound_gateway import lay_inbound_provider
    from ..ai_gateway import doc_hoa_don_email, doc_hoa_don_tep
    from ..models import KtHdGuiKhach, CongNo
    from ..nhac_viec_service import gio_hien_tai
    from ..config import settings as _st
    from datetime import timedelta as _td, datetime as _dt
    from email.utils import parsedate_to_datetime as _pd
    prov = lay_inbound_provider()
    moc = tu_ngay or (date.today() - _td(days=30))
    try:
        thu = prov.lay_thu(moc) if hasattr(prov, "lay_thu") else prov.lay_thu_moi()
    except Exception as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Không đọc được hộp thư ({prov.ten}): {str(e)[:150]}")
    mien_cty = ((_st.email_from_ncc or _st.email_from or "").split("@")[-1] or "").strip().lower()
    if not mien_cty:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chưa cấu hình EMAIL_FROM — không xác định được tên miền công ty")
    email_kh, mien_kh = _tkc_email_khach(db)
    from ..models import NhaCungCap as _NCC_gk, CtNccEmail as _CtE_gk
    email_ncc = {(n.email or "").strip().lower() for n in db.query(_NCC_gk).all()} | \
                {(e.email or "").strip().lower() for e in db.query(_CtE_gk).all()}
    email_ncc.discard("")
    _TEN_CTY = ("song viet", "songviet", "svws")
    them = da_khop = trung = dung_ai = khong_khop = con_lai = 0
    GIOI_HAN = 20
    for m in thu:
        mid = (m.get("message_id") or "").strip()[:250] or None
        if mid and db.query(KtHdGuiKhach).filter_by(message_id=mid).first() is not None:
            trung += 1
            continue
        nguoi = (m.get("tu_email") or "").strip().lower()
        tieu_de = (m.get("tieu_de") or "")[:250]
        td = _tkc_kd(tieu_de)
        if not (mien_cty and nguoi.endswith("@" + mien_cty)) or any(x in td for x in ("fw:", "fwd:", "chuyen tiep")):
            khong_khop += 1                                 # chỉ nhận thư công ty GỬI ĐI (không phải chuyển tiếp thư NCC)
            continue
        nd_thu = m.get("noi_dung") or ""
        kems = m.get("dinh_kem") or []
        if not _hdgk_la_thu_hoa_don(td, _tkc_kd(nd_thu[:2000]), kems):
            khong_khop += 1
            continue
        if them >= GIOI_HAN:
            con_lai += 1
            continue
        # người nhận → khách; gửi tới NCC (trả lời NCC kèm hóa đơn của họ) → không phải hóa đơn bán
        den = (m.get("den_email") or "").strip().lower()
        kh_id = None
        toi_ncc = False
        for a in [x.strip() for x in den.split(",") if x.strip()]:
            if a.endswith("@" + mien_cty):
                continue
            if a in email_ncc:
                toi_ncc = True
            kh_id = kh_id or email_kh.get(a) or mien_kh.get(a.split("@")[-1] if "@" in a else "")
        if toi_ncc and not kh_id:
            khong_khop += 1
            continue
        # đọc số HĐ · tiền: ưu tiên file XML/PDF, rồi thân thư, rồi regex
        info, ten_file = None, None
        for t in kems:
            fn = str(t.get("ten_file") or "")
            if _tkc_kd(fn).endswith((".xml", ".pdf")):
                try:
                    r0 = doc_hoa_don_tep(t.get("data") or b"", t.get("content_type") or "", fn)
                except Exception:
                    r0 = None
                if r0 and r0.get("so_hoa_don"):
                    info, ten_file = r0, fn[:255]
                    dung_ai += 1
                    break
        if info is None:
            r1 = None
            try:
                r1 = doc_hoa_don_email(tieu_de, nd_thu)
            except Exception:
                r1 = None
            if r1:
                info = r1
                dung_ai += 1
        if info is None:
            info = _tkc_doc_regex(tieu_de, nd_thu)
        ben_ban = _tkc_kd(str(info.get("ncc_ten") or ""))
        if ben_ban and not any(t in ben_ban for t in _TEN_CTY):
            khong_khop += 1                                 # hóa đơn do bên khác phát hành (NCC) → không phải hóa đơn bán của công ty
            continue
        so_hd = (str(info.get("so_hoa_don") or "").strip()[:80] or None)
        so_tien = None
        try:
            so_tien = int(float(info.get("so_tien"))) if info.get("so_tien") not in (None, "") else None
        except (TypeError, ValueError):
            so_tien = None
        luc = None
        try:
            luc = _pd(m.get("ngay")).replace(tzinfo=None) if m.get("ngay") else None
        except Exception:
            luc = None
        r = KtHdGuiKhach(message_id=mid, tu_email=nguoi[:160] or None, den_email=(den[:300] or None), tieu_de=tieu_de or None,
                         ngay_gui=luc.date() if luc else None, so_hoa_don=so_hd, so_tien=so_tien, ten_file=ten_file,
                         ai_khach_ten=(str(info.get("ncc_ten") or info.get("khach_ten") or "")[:200] or None),
                         khach_hang_id=kh_id, nguon="BCC", trang_thai="CHUA_KHOP", tao_luc=gio_hien_tai())
        hd = _tkc_khop_hoa_don(db, so_hd, kh_id)
        if hd is not None:
            r.hoa_don_id = hd.id
            if not r.khach_hang_id:
                r.khach_hang_id = hd.khach_hang_id
            cn = db.query(CongNo).filter(CongNo.loai == "PHAI_THU", CongNo.hoa_don_id == hd.id).first()
            r.cong_no_id = cn.id if cn else None
            _hdgk_ghi_len_hoa_don(db, hd, luc or gio_hien_tai(), den)
            r.trang_thai = "DA_KHOP"
            da_khop += 1
        db.add(r)
        them += 1
    db.commit()
    ghi_audit(db, nd.id, "QUET_HD_GUI_KHACH", "kt_hd_gui_khach", None,
              moi={"tu_ngay": str(moc), "thu_moi": len(thu), "da_them": them, "da_khop": da_khop, "ai": dung_ai, "con_lai": con_lai})
    db.commit()
    return {"ok": True, "che_do": prov.ten, "thu_moi": len(thu), "tu_ngay": str(moc), "da_them": them, "da_khop": da_khop,
            "chua_khop": them - da_khop, "trung_bo_qua": trung, "ai": dung_ai, "khong_khop": khong_khop, "con_lai": con_lai}


def _hdgk_dict(db, r) -> dict:
    from ..models import KhachHang, HoaDon
    kh = db.get(KhachHang, r.khach_hang_id) if r.khach_hang_id else None
    hd = db.get(HoaDon, r.hoa_don_id) if r.hoa_don_id else None
    return {"id": r.id, "tu_email": r.tu_email, "den_email": r.den_email, "tieu_de": r.tieu_de,
            "ngay_gui": str(r.ngay_gui) if r.ngay_gui else None, "so_hoa_don": r.so_hoa_don,
            "so_tien": float(r.so_tien) if r.so_tien is not None else None, "ten_file": r.ten_file,
            "ai_khach_ten": r.ai_khach_ten, "khach_hang_id": r.khach_hang_id, "khach_ten": kh.ten if kh else None,
            "hoa_don_id": r.hoa_don_id, "hoa_don_so": hd.so if hd else None, "cong_no_id": r.cong_no_id,
            "trang_thai": r.trang_thai, "xu_ly_luc": str(r.xu_ly_luc)[:16] if r.xu_ly_luc else None,
            "nguon": getattr(r, "nguon", None) or "BCC",
            "tien_truoc_thue": float(r.tien_truoc_thue) if getattr(r, "tien_truoc_thue", None) is not None else None,
            "tien_thue": float(r.tien_thue) if getattr(r, "tien_thue", None) is not None else None,
            "link_tra_cuu": getattr(r, "link_tra_cuu", None), "ma_tra_cuu": getattr(r, "ma_tra_cuu", None)}


def _hdgk_chua_gui(db, so_ngay: int = 3) -> list:
    """Hóa đơn BÁN có số THẬT, ngày ≤ hôm nay − so_ngay, chưa đánh dấu gửi khách."""
    from ..models import KhachHang, DonHang
    moc = date.today() - timedelta(days=so_ngay)
    out = []
    q = (db.query(HoaDon).filter(HoaDon.loai == "BAN", HoaDon.gui_khach_luc.is_(None), HoaDon.so.isnot(None),
                                 HoaDon.ngay <= moc).order_by(HoaDon.ngay.desc()).limit(200).all())
    for hd in q:
        dh = db.get(DonHang, hd.don_hang_id) if hd.don_hang_id else None
        if _la_so_tam(hd.so, dh.so if dh else None, hd.id):
            continue
        kh = db.get(KhachHang, hd.khach_hang_id or (dh.khach_hang_id if dh else 0)) if (hd.khach_hang_id or dh) else None
        out.append({"id": hd.id, "so": hd.so, "ngay": str(hd.ngay) if hd.ngay else None, "khach_ten": kh.ten if kh else None,
                    "khach_email": kh.email if kh else None, "ma_ban": dh.so if dh else None, "tong_tien": _f(hd.tong_tien),
                    "so_ngay": (date.today() - hd.ngay).days if hd.ngay else None, "hddt_trang_thai": hd.hddt_trang_thai})
    return out


def _hdgk_ung_vien(db) -> list:
    """Hóa đơn bán gần đây (số thật) để gắn tay — ưu tiên chưa gửi khách."""
    from ..models import KhachHang, DonHang
    out = []
    for hd in db.query(HoaDon).filter(HoaDon.loai == "BAN", HoaDon.so.isnot(None)).order_by(HoaDon.id.desc()).limit(120).all():
        dh = db.get(DonHang, hd.don_hang_id) if hd.don_hang_id else None
        if _la_so_tam(hd.so, dh.so if dh else None, hd.id):
            continue
        kh = db.get(KhachHang, hd.khach_hang_id) if hd.khach_hang_id else None
        out.append({"id": hd.id, "so": hd.so, "khach_ten": kh.ten if kh else None, "tong_tien": _f(hd.tong_tien),
                    "ngay": str(hd.ngay) if hd.ngay else None, "da_gui": bool(hd.gui_khach_luc)})
        if len(out) >= 60:
            break
    return out


class HdgkGanVao(_TkcBase):
    hoa_don_id: int


class HdDaGuiVao(_TkcBase):
    den: str | None = None
    ngay: date | None = None


@router.post("/hd-gui-khach/quet")
def quet_hd_gui_khach(tu_ngay: date | None = None, db: Session = Depends(get_db),
                      nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    return quet_hd_gui_khach_email(tu_ngay, db, nd)


@router.get("/hd-gui-khach")
def ds_hd_gui_khach(tat_ca: bool = False, db: Session = Depends(get_db), _=Depends(yeu_cau(MODULE, "XEM"))):
    from ..models import KtHdGuiKhach
    q = db.query(KtHdGuiKhach)
    if not tat_ca:
        q = q.filter(KtHdGuiKhach.trang_thai == "CHUA_KHOP")
    rows = [_hdgk_dict(db, r) for r in q.order_by(KtHdGuiKhach.id.desc()).limit(300).all()]
    moc30 = date.today() - timedelta(days=30)
    da_khop_30 = db.query(func.count(KtHdGuiKhach.id)).filter(KtHdGuiKhach.trang_thai == "DA_KHOP",
                                                              KtHdGuiKhach.ngay_gui >= moc30).scalar() or 0
    return {"danh_sach": rows, "da_khop_30_ngay": da_khop_30, "chua_gui": _hdgk_chua_gui(db), "ung_vien": _hdgk_ung_vien(db)}


@router.put("/hd-gui-khach/{r_id}")
def gan_hd_gui_khach(r_id: int, data: HdgkGanVao, db: Session = Depends(get_db),
                     nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """Gắn tay thư gửi đi với một hóa đơn bán → đánh dấu hóa đơn đã gửi khách."""
    from ..models import KtHdGuiKhach, CongNo
    from ..nhac_viec_service import gio_hien_tai
    from datetime import datetime as _dt
    r = db.get(KtHdGuiKhach, r_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy thư")
    hd = db.get(HoaDon, data.hoa_don_id)
    if hd is None or hd.loai != "BAN":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Hóa đơn không hợp lệ (phải là hóa đơn BÁN)")
    r.hoa_don_id, r.khach_hang_id = hd.id, (r.khach_hang_id or hd.khach_hang_id)
    cn = db.query(CongNo).filter(CongNo.loai == "PHAI_THU", CongNo.hoa_don_id == hd.id).first()
    r.cong_no_id = cn.id if cn else None
    luc = _dt.combine(r.ngay_gui, _dt.min.time()) if r.ngay_gui else gio_hien_tai()
    _hdgk_ghi_len_hoa_don(db, hd, luc, r.den_email)
    r.trang_thai, r.nguoi_xu_ly, r.xu_ly_luc = "DA_KHOP", nd.id, gio_hien_tai()
    ghi_audit(db, nd.id, "GAN", "kt_hd_gui_khach", r.id, moi={"hoa_don_id": hd.id})
    db.commit()
    return _hdgk_dict(db, r)


@router.post("/hd-gui-khach/{r_id}/bo-qua")
def bo_qua_hd_gui_khach(r_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    from ..models import KtHdGuiKhach
    from ..nhac_viec_service import gio_hien_tai
    r = db.get(KtHdGuiKhach, r_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy thư")
    r.trang_thai, r.nguoi_xu_ly, r.xu_ly_luc = "BO_QUA", nd.id, gio_hien_tai()
    ghi_audit(db, nd.id, "BO_QUA", "kt_hd_gui_khach", r.id)
    db.commit()
    return {"ok": True}


@router.delete("/hd-gui-khach/{r_id}")
def xoa_hd_gui_khach(r_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC")),
                     __: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN"))):
    from ..models import KtHdGuiKhach
    r = db.get(KtHdGuiKhach, r_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy thư")
    ghi_audit(db, nd.id, "XOA", "kt_hd_gui_khach", r_id, cu={"tieu_de": r.tieu_de})
    db.delete(r); db.commit()
    return {"ok": True}


@router.post("/hoa-don/{hd_id}/da-gui-khach")
def danh_dau_da_gui_khach(hd_id: int, data: HdDaGuiVao, db: Session = Depends(get_db),
                          nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """✔ Đánh dấu TAY hóa đơn bán đã gửi khách (gửi qua kênh khác: Zalo, bưu điện, cổng HĐĐT…)."""
    from ..nhac_viec_service import gio_hien_tai
    from datetime import datetime as _dt
    hd = db.get(HoaDon, hd_id)
    if hd is None or hd.loai != "BAN":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn bán")
    luc = _dt.combine(data.ngay, _dt.min.time()) if data.ngay else gio_hien_tai()
    hd.gui_khach_luc, hd.gui_khach_den, hd.gui_khach_nguon = luc, (data.den or "")[:200] or None, "TAY"
    ghi_audit(db, nd.id, "DA_GUI_KHACH", "hoa_don", hd.id, moi={"den": data.den, "ngay": str(luc)[:10]})
    db.commit()
    return _hd_dict(db, hd)


# =====================================================================================
# 📤 mig 145: HÓA ĐƠN BÁN CỦA CÔNG TY ĐẾN QUA CỔNG HĐĐT (MISA meInvoice no-reply@meinvoice.vn gửi bản sao hóa đơn
# công ty phát hành cho khách về hộp thư). Luồng hóa đơn MUA nhận ra bên bán là chính công ty → KHÔNG tạo hàng chờ mua
# mà ghi vào «hóa đơn gửi khách»: khớp hóa đơn bán theo số → đã gửi khách + HĐĐT đã phát hành; chưa có hóa đơn bán
# → chờ kế toán ➕ tạo. Có nút chuyển các dòng đã lọt vào hàng chờ mua trước đây.
# =====================================================================================
def _hdgk_den_hddt(den, mien_cty):
    kh = [a.strip() for a in (den or "").split(",")
          if a.strip() and not (mien_cty and a.strip().lower().endswith("@" + mien_cty))]
    return (", ".join(kh) if kh else "cổng HĐĐT (MISA meInvoice)")[:200]


def _hdgk_phat_hanh(hd, ma_tc=None):
    """Thư cổng HĐĐT là bằng chứng hóa đơn ĐÃ PHÁT HÀNH → cập nhật trạng thái HĐĐT (không ghi đè mã tra cứu đã có)."""
    if hd is None:
        return
    if hd.hddt_trang_thai != "DA_PHAT_HANH":
        hd.hddt_trang_thai = "DA_PHAT_HANH"
    if not hd.hddt_provider:
        hd.hddt_provider = "MISA"
    if ma_tc and not hd.hddt_ma_tra_cuu:
        hd.hddt_ma_tra_cuu = str(ma_tc)[:60]


def _ghi_hd_ban_tu_thu(db, m, info, nguon="HDDT", noi_dung=None):
    """Thư cổng HĐĐT báo hóa đơn BÁN của công ty → bản ghi «hóa đơn gửi khách». Trả (bản ghi, mới?):
    trùng Message-ID hoặc trùng số hóa đơn + tiền đã có → (bản cũ, False); khớp hóa đơn bán theo số → ghi đã gửi khách
    + HĐĐT đã phát hành; chưa có hóa đơn bán → CHUA_KHOP để kế toán ➕ tạo."""
    from ..models import KtHdGuiKhach, CongNo as _CNh
    from ..nhac_viec_service import gio_hien_tai
    from ..config import settings as _st
    from datetime import datetime as _dt
    from email.utils import parsedate_to_datetime as _pd
    mid = (m.get("message_id") or "").strip()[:250] or None
    if mid:
        cu = db.query(KtHdGuiKhach).filter_by(message_id=mid).first()
        if cu is not None:
            return cu, False
    info = info or {}

    def _so(k):
        try:
            v = info.get(k)
            return int(float(v)) if v not in (None, "") else None
        except (TypeError, ValueError):
            return None
    tong, truoc, thue = _so("so_tien"), _so("tien_truoc_thue"), _so("tien_thue")
    if tong is None and truoc is not None:
        tong = truoc + (thue or 0)
    if truoc is None and tong is not None and thue is not None:
        truoc = tong - thue
    so_hd = (str(info.get("so_hoa_don") or "").strip()[:80] or None)
    chuan = _tkc_so_chuan(so_hd) if so_hd else ""
    if chuan:                                   # cổng HĐĐT hay gửi 2 thư cho 1 hóa đơn → không tạo bản thứ hai
        for g0 in (db.query(KtHdGuiKhach).filter(KtHdGuiKhach.nguon == nguon, KtHdGuiKhach.trang_thai != "BO_QUA")
                   .order_by(KtHdGuiKhach.id.desc()).limit(300).all()):
            if _tkc_so_chuan(g0.so_hoa_don) == chuan and (tong is None or g0.so_tien is None or int(g0.so_tien) == tong):
                return g0, False
    mien_cty = ((_st.email_from_ncc or _st.email_from or "").split("@")[-1] or "").strip().lower()
    email_kh, mien_kh = _tkc_email_khach(db)
    den = (m.get("den_email") or "").strip().lower()
    kh_id = None
    for a in [x.strip() for x in den.split(",") if x.strip()]:
        if mien_cty and a.endswith("@" + mien_cty):
            continue
        kh_id = kh_id or email_kh.get(a) or mien_kh.get(a.split("@")[-1] if "@" in a else "")
    luc = None
    try:
        luc = _pd(m.get("ngay")).replace(tzinfo=None) if m.get("ngay") else None
    except Exception:
        luc = None
    nd_thu = noi_dung if noi_dung is not None else (m.get("noi_dung") or "")
    link_tc, ma_tc = _rut_link_tra_cuu(nd_thu)
    ngay_hd = None
    try:
        if info.get("ngay"):
            ngay_hd = date.fromisoformat(str(info["ngay"])[:10])
    except Exception:
        ngay_hd = None
    ngay_hd = ngay_hd or _rut_ngay_hd(nd_thu) or (luc.date() if luc else None)
    if luc is None and ngay_hd:
        luc = _dt.combine(ngay_hd, _dt.min.time())
    r = KtHdGuiKhach(message_id=mid, tu_email=(m.get("tu_email") or "")[:160] or None, den_email=(den[:300] or None),
                     tieu_de=(m.get("tieu_de") or "")[:250] or None, ngay_gui=ngay_hd, so_hoa_don=so_hd, so_tien=tong,
                     tien_truoc_thue=truoc, tien_thue=thue,
                     ai_khach_ten=(str(info.get("nguoi_mua") or info.get("khach_ten") or "")[:200] or None),
                     khach_hang_id=kh_id, nguon=nguon, link_tra_cuu=link_tc, ma_tra_cuu=ma_tc,
                     noi_dung=(nd_thu[:20000] or None), trang_thai="CHUA_KHOP", tao_luc=gio_hien_tai())
    hd = _tkc_khop_hoa_don(db, so_hd, kh_id)
    if hd is not None:
        r.hoa_don_id = hd.id
        r.khach_hang_id = r.khach_hang_id or hd.khach_hang_id
        cn = db.query(_CNh).filter(_CNh.loai == "PHAI_THU", _CNh.hoa_don_id == hd.id).first()
        r.cong_no_id = cn.id if cn else None
        _hdgk_ghi_len_hoa_don(db, hd, luc or gio_hien_tai(), _hdgk_den_hddt(den, mien_cty), nguon="HDDT")
        _hdgk_phat_hanh(hd, ma_tc)
        r.trang_thai = "DA_KHOP"
    db.add(r)
    db.flush()
    return r, True


def _hdc_chuyen_hd_ban(db, r, nd):
    """Một dòng hàng chờ hóa đơn MUA (thực ra là hóa đơn BÁN của công ty) → luồng hóa đơn gửi khách; dòng chờ mua đặt HD_BAN."""
    from ..models import KtHdGuiKhach
    info = {"so_hoa_don": r.so_hoa_don, "ngay": str(r.ngay_hd) if r.ngay_hd else None,
            "so_tien": float(r.tong_tien or 0) or None, "tien_truoc_thue": float(r.tien_truoc_thue or 0) or None,
            "tien_thue": (float(r.tong_tien or 0) - float(r.tien_truoc_thue or 0)) if (r.tong_tien and r.tien_truoc_thue) else None}
    m = {"message_id": r.message_id, "tu_email": r.tu_email, "den_email": "", "tieu_de": r.tieu_de, "noi_dung": "", "ngay": None}
    gk, moi = None, False
    if r.message_id:
        gk = db.query(KtHdGuiKhach).filter_by(message_id=r.message_id).first()
    if gk is None:
        gk, moi = _ghi_hd_ban_tu_thu(db, m, info, nguon="HDDT", noi_dung="")
    if gk is not None:
        if not gk.link_tra_cuu and getattr(r, "link_tra_cuu", None):
            gk.link_tra_cuu, gk.ma_tra_cuu = r.link_tra_cuu, r.ma_tra_cuu
        if gk.hoa_don_id and gk.ma_tra_cuu:
            _hdgk_phat_hanh(db.get(HoaDon, gk.hoa_don_id), gk.ma_tra_cuu)
    r.trang_thai = "HD_BAN"
    ghi_audit(db, nd.id, "CHUYEN_HD_BAN", "kt_hoa_don_cho", r.id,
              moi={"so_hoa_don": r.so_hoa_don, "tong": float(r.tong_tien or 0), "gk_id": gk.id if gk else None,
                   "khop_hoa_don_id": gk.hoa_don_id if gk else None, "gop": not moi})
    return gk, moi


@router.post("/hoa-don-cho/chuyen-hd-ban")
def chuyen_tat_ca_hdc_hd_ban(db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC")),
                             __: NguoiDung = Depends(chi_vai_tro("CEO", "ADMIN", "KTT"))):
    """📤 Chuyển MỌI dòng chờ xác nhận mà bên bán là chính công ty (AI đọc / hồ sơ NCC trùng tên) sang hóa đơn gửi khách."""
    from ..models import KtHoaDonCho
    chuyen = khop = cho = gop = 0
    for r in db.query(KtHoaDonCho).filter_by(trang_thai="CHO_XAC_NHAN").order_by(KtHoaDonCho.id).all():
        n = db.get(NhaCungCap, r.nha_cung_cap_id) if r.nha_cung_cap_id else None
        if not (_la_cong_ty_minh(r.ncc_ten) or (n is not None and _la_cong_ty_minh(n.ten))):
            continue
        gk, moi = _hdc_chuyen_hd_ban(db, r, nd)
        chuyen += 1
        if not moi:
            gop += 1
        elif gk is not None and gk.trang_thai == "DA_KHOP":
            khop += 1
        else:
            cho += 1
    db.commit()
    return {"ok": True, "chuyen": chuyen, "khop": khop, "cho": cho, "gop": gop}


@router.post("/hoa-don-cho/{h_id}/chuyen-hd-ban")
def chuyen_hdc_hd_ban(h_id: int, db: Session = Depends(get_db), nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """📤 Chuyển một dòng chờ xác nhận sang luồng hóa đơn bán gửi khách (kế toán xác định đây là hóa đơn của công ty)."""
    from ..models import KtHoaDonCho
    r = db.query(KtHoaDonCho).filter_by(id=h_id).with_for_update().first()
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy hóa đơn chờ")
    if r.trang_thai != "CHO_XAC_NHAN":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Chỉ chuyển được dòng đang chờ xác nhận")
    gk, moi = _hdc_chuyen_hd_ban(db, r, nd)
    db.commit()
    hd = db.get(HoaDon, gk.hoa_don_id) if (gk is not None and gk.hoa_don_id) else None
    return {"ok": True, "gk_id": gk.id if gk else None, "da_khop": bool(gk is not None and gk.trang_thai == "DA_KHOP"),
            "hoa_don_so": hd.so if hd else None, "gop": not moi}


class HdgkTaoHdVao(_TkcBase):
    khach_hang_id: int
    don_hang_id: int | None = None
    so: str | None = None
    ngay: date | None = None
    tien_truoc_thue: Decimal | None = None
    thue_suat: Decimal | None = None
    dien_giai: str | None = None
    tao_cong_no: bool = True
    hach_toan: bool = True
    han_ngay: int = 30


@router.post("/hd-gui-khach/{r_id}/tao-hoa-don", status_code=201)
def tao_hoa_don_tu_hdgk(r_id: int, data: HdgkTaoHdVao, db: Session = Depends(get_db),
                        nd: NguoiDung = Depends(yeu_cau(MODULE, "THAO_TAC"))):
    """➕ Hóa đơn BÁN đã phát hành trên cổng HĐĐT nhưng app chưa có → tạo hóa đơn bán (+ công nợ phải thu, hạch toán),
    đánh dấu HĐĐT đã phát hành + đã gửi khách, gắn vào bản ghi thư."""
    from ..models import KtHdGuiKhach, CongNo as _CNg
    from ..nhac_viec_service import gio_hien_tai
    from ..config import settings as _st
    from datetime import datetime as _dt
    r = db.get(KtHdGuiKhach, r_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy thư")
    if r.hoa_don_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Thư này đã gắn hóa đơn bán rồi")
    so = ((data.so or "").strip() or _tkc_so_chuan(r.so_hoa_don) or (r.so_hoa_don or "").strip())[:40] or None
    if so:
        chuan = _tkc_so_chuan(so)
        for h in db.query(HoaDon).filter(HoaDon.loai == "BAN", HoaDon.so.isnot(None)).order_by(HoaDon.id.desc()).limit(400).all():
            if chuan and _tkc_so_chuan(h.so) == chuan:
                raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                    f"Đã có hóa đơn bán số '{h.so}' ngày {h.ngay} — dùng 🔗 Gắn thay vì tạo mới")
    if data.tien_truoc_thue is not None:
        truoc = Decimal(str(int(data.tien_truoc_thue)))
    elif r.tien_truoc_thue:
        truoc = Decimal(r.tien_truoc_thue)
    elif r.so_tien:
        truoc = (Decimal(r.so_tien) / Decimal("1.08")).quantize(Decimal(1))
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Thiếu tiền trước thuế")
    if truoc <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tiền trước thuế phải lớn hơn 0")
    if data.thue_suat is not None:
        ts = Decimal(data.thue_suat)
    elif r.tien_thue is not None and truoc > 0:
        ts = (Decimal(r.tien_thue) * 100 / truoc).quantize(Decimal(1))
    else:
        ts = Decimal(8)
    hv = HoaDonVao(loai="BAN", khach_hang_id=data.khach_hang_id, don_hang_id=(data.don_hang_id or None), so=so,
                   ngay=data.ngay or r.ngay_gui, tien_truoc_thue=truoc, thue_suat=ts,
                   dien_giai=(data.dien_giai or f"HĐĐT số {r.so_hoa_don or so or ''} (thư cổng HĐĐT)")[:200],
                   tao_cong_no=data.tao_cong_no, hach_toan_luon=data.hach_toan, han_ngay=data.han_ngay)
    kq = tao_hoa_don(hv, db, nd)
    hd = db.get(HoaDon, kq["id"])
    _hdgk_phat_hanh(hd, r.ma_tra_cuu)
    luc = _dt.combine(r.ngay_gui, _dt.min.time()) if r.ngay_gui else gio_hien_tai()
    mien_cty = ((_st.email_from_ncc or _st.email_from or "").split("@")[-1] or "").strip().lower()
    _hdgk_ghi_len_hoa_don(db, hd, luc, _hdgk_den_hddt(r.den_email, mien_cty), nguon="HDDT")
    cn = db.query(_CNg).filter(_CNg.loai == "PHAI_THU", _CNg.hoa_don_id == hd.id).first()
    r.hoa_don_id, r.khach_hang_id, r.cong_no_id = hd.id, data.khach_hang_id, (cn.id if cn else None)
    r.trang_thai, r.nguoi_xu_ly, r.xu_ly_luc = "DA_KHOP", nd.id, gio_hien_tai()
    ghi_audit(db, nd.id, "TAO_HD_BAN_TU_HDDT", "kt_hd_gui_khach", r.id,
              moi={"hoa_don_id": hd.id, "so": hd.so, "tong": _f(hd.tong_tien), "khach_hang_id": data.khach_hang_id})
    db.commit()
    out = _hdgk_dict(db, r)
    out["hoa_don"] = _hd_dict(db, hd)
    return out
