from datetime import datetime, date, time
from decimal import Decimal
from sqlalchemy import String, BigInteger, Integer, Numeric, Date, Time, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import ENUM as PGEnum, JSONB
from sqlalchemy import Text, Boolean, Float
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base

# Các kiểu ENUM đã được tạo bởi SVWS_schema.sql -> create_type=False để ORM không tạo lại
muc_quyen_t = PGEnum("KHONG", "XEM", "THAO_TAC", "DUYET", "QUAN_TRI", name="muc_quyen", create_type=False)
loai_hang_t = PGEnum("SAN_PHAM", "VAT_TU", "THIET_BI", "HOA_CHAT", name="loai_hang", create_type=False)
loai_phieu_kho_t = PGEnum("NHAP", "XUAT", name="loai_phieu_kho", create_type=False)


# ---------- Nền tảng: người dùng & phân quyền ----------
class VaiTro(Base):
    __tablename__ = "vai_tro"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str] = mapped_column(String(20), unique=True)
    ten: Mapped[str] = mapped_column(String(120))
    # mig 170: vị trí / chức danh do CEO tạo trong app (đổi tên / xóa được) — vị trí seed sẵn = False (mã dùng trong code)
    tu_tao: Mapped[bool] = mapped_column(Boolean, default=False)
    ghi_chu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class NguoiDung(Base):
    __tablename__ = "nguoi_dung"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    vai_tro_id: Mapped[int] = mapped_column(ForeignKey("vai_tro.id"))
    phong_ban_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    email: Mapped[str] = mapped_column(String(150), unique=True)
    mat_khau_hash: Mapped[str] = mapped_column(String(255))
    trang_thai: Mapped[str] = mapped_column(String(20), default="HOAT_DONG")
    vai_tro: Mapped[VaiTro] = relationship(lazy="joined")


class PhanQuyen(Base):
    __tablename__ = "phan_quyen"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    vai_tro_id: Mapped[int] = mapped_column(ForeignKey("vai_tro.id"))
    module: Mapped[str] = mapped_column(String(40))
    muc: Mapped[str] = mapped_column(muc_quyen_t, default="KHONG")


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nguoi_dung_id: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id"), nullable=True)
    hanh_dong: Mapped[str] = mapped_column(String(20))
    bang: Mapped[str] = mapped_column(String(60))
    ban_ghi_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    gia_tri_cu: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    gia_tri_moi: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    thoi_gian: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NhanVien(Base):
    __tablename__ = "nhan_vien"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nguoi_dung_id: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id"), nullable=True)
    phong_ban_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ma: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ho_ten: Mapped[str] = mapped_column(String(120))
    chuc_danh: Mapped[str | None] = mapped_column(String(120), nullable=True)
    luong_co_ban: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    luong_dong_bh: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    so_phu_thuoc: Mapped[int] = mapped_column(Integer, default=0)
    phu_cap_an: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    phu_cap_di_lai: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    phu_cap_dien_thoai: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    phu_cap_trach_nhiem: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    loai_luong: Mapped[str] = mapped_column(String(8), default="THANG")            # mig 112: THANG | NGAY (công nhật)
    thuong_chuyen_can: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)  # mig 112: phân bổ cố định
    pc_doc_hai: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)         # mig 112: phân bổ cố định
    ma_so_thue: Mapped[str | None] = mapped_column(String(20), nullable=True)
    so_tai_khoan: Mapped[str | None] = mapped_column(String(30), nullable=True)
    ngan_hang: Mapped[str | None] = mapped_column(String(80), nullable=True)
    email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    tk_chi_phi: Mapped[str] = mapped_column(String(10), default="642")
    trang_thai: Mapped[str] = mapped_column(String(20), default="DANG_LAM")
    ngay_vao_lam: Mapped[date | None] = mapped_column(Date, nullable=True)      # mig 79
    ngay_nghi_viec: Mapped[date | None] = mapped_column(Date, nullable=True)    # mig 79
    loai_hop_dong: Mapped[str] = mapped_column(String(20), default="CHINH_THUC")   # mig 81: CHINH_THUC | THU_VIEC
    cam_ket_08: Mapped[bool] = mapped_column(Boolean, default=False)               # mig 81: cam kết 08/CK-TNCN
    phu_thuoc_chi_tiet: Mapped[str | None] = mapped_column(Text, nullable=True)    # mig 81: DS người phụ thuộc
    ngay_bat_dau_thu_viec: Mapped[date | None] = mapped_column(Date, nullable=True)   # mig 151
    lam_theo_ca: Mapped[bool] = mapped_column(Boolean, default=False)              # mig 176: tăng ca = phần vượt 8h/ngày


# ---------- Module Kho ----------
class HangHoa(Base):
    __tablename__ = "hang_hoa"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)
    ten: Mapped[str] = mapped_column(String(200))
    loai: Mapped[str] = mapped_column(loai_hang_t)
    don_vi: Mapped[str | None] = mapped_column(String(20), nullable=True)
    gia_ban: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    gia_von: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)  # tự học từ giá mua PO
    ngay_nhap: Mapped[date | None] = mapped_column(Date, nullable=True)   # ngày nhập kho (mig 64)
    ton: Mapped["TonKho"] = relationship(back_populates="hang_hoa", uselist=False, lazy="joined")


class TonKho(Base):
    __tablename__ = "ton_kho"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"), unique=True)
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=0)
    ton_min: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=0)
    ton_max: Mapped[Decimal | None] = mapped_column(Numeric(15, 3), nullable=True)
    hang_hoa: Mapped[HangHoa] = relationship(back_populates="ton")


class PhieuKho(Base):
    __tablename__ = "phieu_kho"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    so: Mapped[str | None] = mapped_column(String(30), unique=True, nullable=True)
    loai: Mapped[str] = mapped_column(loai_phieu_kho_t)
    don_hang_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    don_mua_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    du_an_id: Mapped[int | None] = mapped_column(ForeignKey("du_an.id", ondelete="SET NULL"), nullable=True)  # mig 166
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    # mig 167: giao nhận tại site + duyệt xuất (chỉ phiếu XUẤT cấp cho công trường)
    nguoi_nhan_id: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    nguoi_giao_id: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(16), default="DA_DUYET")   # MOI | DA_DUYET
    nguoi_duyet_id: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ngay_duyet: Mapped[date | None] = mapped_column(Date, nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    chi_tiet: Mapped[list["PhieuKhoCt"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class PhieuKhoCt(Base):
    __tablename__ = "phieu_kho_ct"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    phieu_kho_id: Mapped[int] = mapped_column(ForeignKey("phieu_kho.id", ondelete="CASCADE"))
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3))
    du_an_du_toan_id: Mapped[int | None] = mapped_column(ForeignKey("du_an_du_toan.id", ondelete="SET NULL"), nullable=True)  # mig 166: dòng BOQ


class YeuCauMua(Base):
    __tablename__ = "yeu_cau_mua"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3))
    ly_do: Mapped[str | None] = mapped_column(String(200), nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    trang_thai: Mapped[str] = mapped_column(String(12), default="MOI")
    nha_cung_cap_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id"), nullable=True)
    don_hang_id: Mapped[int | None] = mapped_column(ForeignKey("don_hang.id", ondelete="SET NULL"), nullable=True)
    don_gia: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)
    ngay_can: Mapped[date | None] = mapped_column(Date, nullable=True)
    nguoi_duyet: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ngay_duyet: Mapped[date | None] = mapped_column(Date, nullable=True)   # mig 82: ngày duyệt thực tế
    don_mua_id: Mapped[int | None] = mapped_column(ForeignKey("don_mua.id", ondelete="SET NULL"), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_ncc_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id"), nullable=True)
    ai_goi_y: Mapped[str | None] = mapped_column(Text, nullable=True)
    dinh_kem_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    dinh_kem_file: Mapped[str | None] = mapped_column(Text, nullable=True)
    cho_thue_ma: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ma_ban: Mapped[str | None] = mapped_column(String(40), nullable=True)   # mig 117: mã chuỗi (dự toán / dự án / OP) — tách khỏi cho_thue_ma
    vuot_du_toan: Mapped[str | None] = mapped_column(String(300), nullable=True)  # mig 119: lý do vượt/ngoài dự toán → chỉ CEO duyệt


class YeuCauMuaCt(Base):
    __tablename__ = "yeu_cau_mua_ct"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    yeu_cau_mua_id: Mapped[int] = mapped_column(ForeignKey("yeu_cau_mua.id", ondelete="CASCADE"))
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=0)
    don_gia: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)
    thue_suat: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), default=0)   # VAT % (mig 78)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    nha_cung_cap_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id"), nullable=True)


# ---------- Phê duyệt theo hạn mức ----------
trang_thai_duyet_t = PGEnum("NHAP", "CHO_DUYET", "DA_DUYET", "TU_CHOI", name="trang_thai_duyet", create_type=False)


class HanMucDuyet(Base):
    __tablename__ = "han_muc_duyet"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    loai: Mapped[str] = mapped_column(String(40))
    vai_tro_id: Mapped[int] = mapped_column(ForeignKey("vai_tro.id"))
    nguong_tu: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    nguong_den: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)


# ---------- Module Nhà cung cấp & Mua hàng ----------
class NhaCungCap(Base):
    __tablename__ = "nha_cung_cap"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True)
    ten: Mapped[str] = mapped_column(String(200))
    ma_so_thue: Mapped[str | None] = mapped_column(String(20), nullable=True)
    dien_thoai: Mapped[str | None] = mapped_column(String(30), nullable=True)
    diem_danh_gia: Mapped[Decimal] = mapped_column(Numeric(3, 1), default=0)
    blacklist: Mapped[bool] = mapped_column(default=False)
    email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    nguoi_phu_trach: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    han_muc_cong_no: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    dia_chi: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)


class DonMua(Base):
    __tablename__ = "don_mua"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    so: Mapped[str | None] = mapped_column(String(30), unique=True, nullable=True)
    nha_cung_cap_id: Mapped[int] = mapped_column(ForeignKey("nha_cung_cap.id"))
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    so_hoa_don: Mapped[str | None] = mapped_column(String(60), nullable=True)   # số HĐ mua (nhập ở form thanh toán)
    tien_hang: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)   # chưa thuế
    tien_thue: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)   # tổng VAT
    tong_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)   # = tien_hang + tien_thue
    trang_thai: Mapped[str] = mapped_column(trang_thai_duyet_t, default="NHAP")
    nguoi_duyet: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    don_hang_id: Mapped[int | None] = mapped_column(ForeignKey("don_hang.id", ondelete="SET NULL"), nullable=True)
    ngay_hen_giao: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_giao_thuc: Mapped[date | None] = mapped_column(Date, nullable=True)
    trang_thai_nhan: Mapped[str] = mapped_column(String(12), default="CHUA")
    da_dat_hang: Mapped[bool] = mapped_column(Boolean, default=False)
    cho_lenh_bank: Mapped[bool] = mapped_column(Boolean, default=False)              # mig 83: chờ lệnh NH
    lenh_bank_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)       # mig 83
    lenh_bank_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # mig 83
    dinh_ky: Mapped[bool] = mapped_column(Boolean, default=False)                    # mig 105: mua định kỳ
    ma_ban: Mapped[str | None] = mapped_column(String(40), nullable=True)            # mig 117: mã chuỗi kế thừa từ đề xuất
    vuot_du_toan: Mapped[str | None] = mapped_column(String(300), nullable=True)    # mig 119: lý do vượt/ngoài dự toán → chỉ CEO duyệt
    ngay_dat_hang: Mapped[date | None] = mapped_column(Date, nullable=True)
    de_nghi_tt: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    da_duyet_tt: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)  # lũy kế ĐÃ DUYỆT chi
    ngay_tt_tiep: Mapped[date | None] = mapped_column(Date, nullable=True)
    tt_du: Mapped[bool] = mapped_column(Boolean, default=False)
    ngay_tt_du: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_tt: Mapped[date | None] = mapped_column(Date, nullable=True)
    chi_tiet: Mapped[list["DonMuaCt"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class Rfq(Base):
    __tablename__ = "rfq"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=0)
    han_bao_gia: Mapped[date | None] = mapped_column(Date, nullable=True)
    yeu_cau_mua_id: Mapped[int | None] = mapped_column(ForeignKey("yeu_cau_mua.id", ondelete="SET NULL"), nullable=True)
    noi_dung: Mapped[str | None] = mapped_column(Text, nullable=True)
    gui_tu: Mapped[str | None] = mapped_column(String(120), nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())


class RfqLog(Base):
    __tablename__ = "rfq_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rfq_id: Mapped[int] = mapped_column(ForeignKey("rfq.id", ondelete="CASCADE"))
    nha_cung_cap_id: Mapped[int] = mapped_column(ForeignKey("nha_cung_cap.id"))
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    da_gui: Mapped[bool] = mapped_column(default=False)
    ket_qua: Mapped[str | None] = mapped_column(Text, nullable=True)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())


class BaoGiaNcc(Base):
    __tablename__ = "bao_gia_ncc"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nha_cung_cap_id: Mapped[int] = mapped_column(ForeignKey("nha_cung_cap.id"))
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    so_luong_toi_thieu: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=0)
    hieu_luc_den: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    nguon: Mapped[str] = mapped_column(String(12), default="THU_CONG")
    dieu_kien: Mapped[str | None] = mapped_column(Text, nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)


class DonMuaCt(Base):
    __tablename__ = "don_mua_ct"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    don_mua_id: Mapped[int] = mapped_column(ForeignKey("don_mua.id", ondelete="CASCADE"))
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3))
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    thue_suat: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)   # VAT % của dòng
    so_luong_nhan: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=0)


class DonMuaDotTt(Base):
    """Lịch sử từng đợt thanh toán của một đơn mua (PO)."""
    __tablename__ = "don_mua_dot_tt"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    don_mua_id: Mapped[int] = mapped_column(ForeignKey("don_mua.id", ondelete="CASCADE"))
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    hinh_thuc: Mapped[str | None] = mapped_column(String(30), nullable=True)   # ngân hàng / tiền mặt
    ghi_chu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)


class DanhGiaNcc(Base):
    __tablename__ = "danh_gia_ncc"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nha_cung_cap_id: Mapped[int] = mapped_column(ForeignKey("nha_cung_cap.id"))
    don_mua_id: Mapped[int | None] = mapped_column(ForeignKey("don_mua.id"), nullable=True)
    diem: Mapped[Decimal] = mapped_column(Numeric(3, 1))
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())


# ---------- Module Dự án ----------
trang_thai_du_an_t = PGEnum("MOI", "DANG_CHAY", "NGHIEM_THU", "HOAN_THANH", "TAM_DUNG",
                            name="trang_thai_du_an", create_type=False)


class DuAn(Base):
    __tablename__ = "du_an"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str | None] = mapped_column(String(30), unique=True, nullable=True)
    ten: Mapped[str] = mapped_column(String(200))
    khach_hang_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    truong_du_an: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    du_toan: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    chi_phi_thuc_te: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    qcvn: Mapped[str | None] = mapped_column(String(40), nullable=True)
    trang_thai: Mapped[str] = mapped_column(trang_thai_du_an_t, default="MOI")
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    chu_dau_tu: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dia_diem: Mapped[str | None] = mapped_column(String(255), nullable=True)
    loai_du_an: Mapped[str | None] = mapped_column(String(40), nullable=True)
    cong_suat: Mapped[str | None] = mapped_column(String(80), nullable=True)
    gia_tri_hop_dong: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ngay_bat_dau: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_kt_ke_hoach: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_kt_thuc_te: Mapped[date | None] = mapped_column(Date, nullable=True)
    mo_ta: Mapped[str | None] = mapped_column(Text, nullable=True)
    tien_do: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    tieu_chuan_dau_ra: Mapped[str | None] = mapped_column(String(160), nullable=True)


class DuToanCt(Base):
    __tablename__ = "du_toan_ct"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    hang_muc: Mapped[str | None] = mapped_column(String(60), nullable=True)
    mo_ta: Mapped[str | None] = mapped_column(String(200), nullable=True)
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=1)
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    thanh_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    nguon: Mapped[str | None] = mapped_column(String(40), default="FORECAST_CAL")


class DuAnChiPhi(Base):
    __tablename__ = "du_an_chi_phi"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    hang_muc: Mapped[str | None] = mapped_column(String(60), nullable=True)
    mo_ta: Mapped[str | None] = mapped_column(String(200), nullable=True)
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    trang_thai: Mapped[str] = mapped_column(trang_thai_duyet_t, default="CHO_DUYET")
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())


class NghiemThu(Base):
    __tablename__ = "nghiem_thu"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id"))
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    ket_qua_qcvn: Mapped[str | None] = mapped_column(String(40), nullable=True)
    khach_ky: Mapped[bool] = mapped_column(default=False)


# ---------- Module Bán hàng / Khách hàng / Hóa đơn ----------
loai_hoa_don_t = PGEnum("BAN", "MUA", "THUE", "DU_AN", name="loai_hoa_don", create_type=False)
loai_cong_no_t = PGEnum("PHAI_THU", "PHAI_TRA", name="loai_cong_no", create_type=False)


class KhachHang(Base):
    __tablename__ = "khach_hang"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True)
    ten: Mapped[str] = mapped_column(String(200))
    ma_so_thue: Mapped[str | None] = mapped_column(String(20), nullable=True)
    dien_thoai: Mapped[str | None] = mapped_column(String(30), nullable=True)
    nguoi_lien_he: Mapped[str | None] = mapped_column(String(120), nullable=True)
    phan_loai_abc: Mapped[str | None] = mapped_column(String(1), nullable=True)
    email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    khong_nhan_email: Mapped[bool] = mapped_column(Boolean, default=False)
    lien_he_phu: Mapped[list | None] = mapped_column(JSONB, nullable=True, default=list)
    nguoi_phu_trach: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)


class SanPhamNcc(Base):
    """Danh mục sản phẩm của nhà cung cấp — dữ liệu cho mua hàng & dự toán."""
    __tablename__ = "san_pham_ncc"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nha_cung_cap_id: Mapped[int] = mapped_column(ForeignKey("nha_cung_cap.id", ondelete="CASCADE"))
    ten: Mapped[str] = mapped_column(String(250))
    ma_sp: Mapped[str | None] = mapped_column(String(60), nullable=True)
    mo_ta: Mapped[str | None] = mapped_column(Text, nullable=True)
    nha_san_xuat: Mapped[str | None] = mapped_column(String(150), nullable=True)
    don_vi: Mapped[str | None] = mapped_column(String(30), nullable=True)
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    spec: Mapped[str | None] = mapped_column(Text, nullable=True)            # mig 133: thông số kỹ thuật (AI đọc từ email / file)
    spec_nguon: Mapped[str | None] = mapped_column(String(160), nullable=True)  # "TAY" | "AI · email …" | "AI · file …"
    spec_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tep_bao_gia_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)   # mig 143: file báo giá (tep_dinh_kem) sản phẩm được đọc ra


class BaoGiaForm(Base):
    """Báo giá soạn theo mẫu chuyên nghiệp — lưu tạm & xuất PDF."""
    __tablename__ = "bao_gia_form"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    so: Mapped[str | None] = mapped_column(String(50), nullable=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id"), nullable=True)
    noi_dung: Mapped[dict] = mapped_column(JSONB)
    trang_thai: Mapped[str] = mapped_column(String(20), default="NHAP")
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    nguoi_duyet: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ly_do_tu_choi: Mapped[str | None] = mapped_column(String(300), nullable=True)


class BaoGiaPhienBan(Base):
    """mig 157: bản chụp báo giá mỗi lần ✉️ gửi khách (Rev.A, B…) kèm tổng · giá vốn · biên."""
    __tablename__ = "bao_gia_phien_ban"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bao_gia_form_id: Mapped[int] = mapped_column(ForeignKey("bao_gia_form.id", ondelete="CASCADE"))
    rev: Mapped[str] = mapped_column(String(8))
    so: Mapped[str | None] = mapped_column(String(50), nullable=True)
    noi_dung: Mapped[dict] = mapped_column(JSONB)
    tong_chua_vat: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tong_gom_vat: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tong_tuy_chon: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    gia_von: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    bien: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    gui_den: Mapped[str | None] = mapped_column(String(300), nullable=True)
    nguoi_gui: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    gui_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BaoGia(Base):
    __tablename__ = "bao_gia"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    so: Mapped[str | None] = mapped_column(String(30), unique=True, nullable=True)
    khach_hang_id: Mapped[int] = mapped_column(ForeignKey("khach_hang.id"))
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    tong_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    trang_thai: Mapped[str] = mapped_column(trang_thai_duyet_t, default="NHAP")
    nguoi_duyet: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    chi_tiet: Mapped[list["BaoGiaCt"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class BaoGiaCt(Base):
    __tablename__ = "bao_gia_ct"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bao_gia_id: Mapped[int] = mapped_column(ForeignKey("bao_gia.id", ondelete="CASCADE"))
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3))
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0))


class DonHang(Base):
    __tablename__ = "don_hang"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    so: Mapped[str | None] = mapped_column(String(30), unique=True, nullable=True)
    khach_hang_id: Mapped[int] = mapped_column(ForeignKey("khach_hang.id"))
    bao_gia_id: Mapped[int | None] = mapped_column(ForeignKey("bao_gia.id"), nullable=True)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    tong_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)   # tiền hàng CHƯA VAT
    tien_thue: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)   # tổng VAT
    trang_thai: Mapped[str] = mapped_column(String(20), default="MOI")
    ty_le_dat_coc: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    thanh_toan_coc: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)   # tiền cọc khách đã trả
    so_hoa_don: Mapped[str | None] = mapped_column(String(60), nullable=True)     # mig 108: số HĐ xuất cho khách
    loai_don: Mapped[str | None] = mapped_column(String(20), default="THUONG")    # mig 125: THUONG | DAU_TU (đầu tư – cho thuê)
    tai_san_cho_thue_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)   # mig 125: mã mẹ dự án cho thuê
    # mig 158: số liệu BÁO GIÁ GỬI KHÁCH lúc chốt đơn — để Kiểm soát lợi nhuận so biên lúc chào với biên thực
    bao_gia_form_id: Mapped[int | None] = mapped_column(ForeignKey("bao_gia_form.id", ondelete="SET NULL"), nullable=True)
    du_toan_ma: Mapped[str | None] = mapped_column(String(50), nullable=True)
    bao_gia_rev: Mapped[str | None] = mapped_column(String(8), nullable=True)          # Rev đã gửi khách gần nhất
    tong_chao: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)   # tổng báo giá chưa VAT
    gia_von_chao: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)  # giá vốn dự toán lúc chào
    bien_chao: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)    # % trên giá bán
    chot_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    gia_von_chao_uoc: Mapped[bool] = mapped_column(Boolean, default=False)    # mig 162: giá vốn lúc chào là số ƯỚC → không so biên
    chi_tiet: Mapped[list["DonHangCt"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class DonHangCt(Base):
    __tablename__ = "don_hang_ct"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    don_hang_id: Mapped[int] = mapped_column(ForeignKey("don_hang.id", ondelete="CASCADE"))
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3))
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    thue_suat: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)   # VAT % của dòng


class HoaDon(Base):
    __tablename__ = "hoa_don"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    loai: Mapped[str] = mapped_column(loai_hoa_don_t)
    don_hang_id: Mapped[int | None] = mapped_column(ForeignKey("don_hang.id"), nullable=True)
    hop_dong_thue_id: Mapped[int | None] = mapped_column(ForeignKey("hop_dong_thue.id"), nullable=True)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    tien_truoc_thue: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tien_thue: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tong_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    hddt_provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    hddt_ma_tra_cuu: Mapped[str | None] = mapped_column(String(60), nullable=True)
    hddt_trang_thai: Mapped[str | None] = mapped_column(String(20), nullable=True)
    so: Mapped[str | None] = mapped_column(String(40), nullable=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id"), nullable=True)
    nha_cung_cap_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id"), nullable=True)
    tk_chi_phi: Mapped[str | None] = mapped_column(String(20), nullable=True)
    nhom_chi_phi: Mapped[str | None] = mapped_column(String(20), nullable=True)
    dien_giai: Mapped[str | None] = mapped_column(String(200), nullable=True)
    da_hach_toan: Mapped[bool] = mapped_column(Boolean, default=False)
    trang_thai: Mapped[str] = mapped_column(String(20), default="GHI_NHAN")
    gui_khach_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)     # mig 138: hóa đơn BÁN đã gửi khách
    gui_khach_den: Mapped[str | None] = mapped_column(String(200), nullable=True)
    gui_khach_nguon: Mapped[str | None] = mapped_column(String(16), nullable=True)     # EMAIL | TAY


class CongNo(Base):
    __tablename__ = "cong_no"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    loai: Mapped[str] = mapped_column(loai_cong_no_t)
    hoa_don_id: Mapped[int | None] = mapped_column(ForeignKey("hoa_don.id"), nullable=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id"), nullable=True)
    nha_cung_cap_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id"), nullable=True)
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    tien_thue: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)   # VAT trong so_tien (nếu có)
    da_thanh_toan: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    han: Mapped[date | None] = mapped_column(Date, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(20), default="CHUA_THU")
    don_mua_id: Mapped[int | None] = mapped_column(ForeignKey("don_mua.id", ondelete="SET NULL"), nullable=True)
    ngay_tt_tiep: Mapped[date | None] = mapped_column(Date, nullable=True)   # Sales theo dõi công nợ
    nhac_trang_thai: Mapped[str] = mapped_column(String(12), default="CHO")  # CHO=Chờ thanh toán · XONG=Hoàn thành
    ghi_chu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    don_hang_id: Mapped[int | None] = mapped_column(ForeignKey("don_hang.id", ondelete="SET NULL"), nullable=True)
    ngay_ct: Mapped[date | None] = mapped_column(Date, nullable=True)         # ngày chứng từ (công nợ nhập ngoài)
    ma_ban_ngoai: Mapped[str | None] = mapped_column(String(60), nullable=True)  # mã hàng bán (nhập ngoài)
    so_ct: Mapped[str | None] = mapped_column(String(60), nullable=True)      # số hóa đơn/chứng từ (phát hiện trùng)


# ---------- Module Kế toán: thanh toán & sổ cái ----------
class ThanhToan(Base):
    __tablename__ = "thanh_toan"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cong_no_id: Mapped[int] = mapped_column(ForeignKey("cong_no.id"))
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    hinh_thuc: Mapped[str | None] = mapped_column(String(30), nullable=True)


class ButToan(Base):
    __tablename__ = "but_toan"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    tk_no: Mapped[str] = mapped_column(String(20))
    tk_co: Mapped[str] = mapped_column(String(20))
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    dien_giai: Mapped[str | None] = mapped_column(String(200), nullable=True)
    hoa_don_id: Mapped[int | None] = mapped_column(ForeignKey("hoa_don.id"), nullable=True)
    don_hang_id: Mapped[int | None] = mapped_column(ForeignKey("don_hang.id"), nullable=True)
    quy_id: Mapped[int | None] = mapped_column(ForeignKey("tai_khoan_quy.id"), nullable=True)
    nguon: Mapped[str | None] = mapped_column(String(20), nullable=True)
    nguon_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class TaiKhoanQuy(Base):
    __tablename__ = "tai_khoan_quy"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str] = mapped_column(String(20), unique=True)
    ten: Mapped[str] = mapped_column(String(120))
    loai: Mapped[str] = mapped_column(String(12), default="TIEN_MAT")
    so_tk: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tk_ke_toan: Mapped[str] = mapped_column(String(20), default="111")
    so_du_dau: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    so_du: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    hoat_dong: Mapped[bool] = mapped_column(Boolean, default=True)


class PhieuThuChi(Base):
    __tablename__ = "phieu_thu_chi"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    so: Mapped[str | None] = mapped_column(String(30), unique=True, nullable=True)
    loai: Mapped[str] = mapped_column(String(4))                 # THU | CHI
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    quy_id: Mapped[int] = mapped_column(ForeignKey("tai_khoan_quy.id"))
    doi_tac_loai: Mapped[str | None] = mapped_column(String(8), nullable=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id"), nullable=True)
    nha_cung_cap_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id"), nullable=True)
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    dien_giai: Mapped[str | None] = mapped_column(String(200), nullable=True)
    don_hang_id: Mapped[int | None] = mapped_column(ForeignKey("don_hang.id"), nullable=True)
    cong_no_id: Mapped[int | None] = mapped_column(ForeignKey("cong_no.id"), nullable=True)
    tk_doi_ung: Mapped[str | None] = mapped_column(String(20), nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(12), default="NHAP")
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    nguoi_duyet: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ngay_duyet: Mapped[date | None] = mapped_column(Date, nullable=True)
    but_toan_id: Mapped[int | None] = mapped_column(ForeignKey("but_toan.id"), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    la_tam_ung: Mapped[bool] = mapped_column(Boolean, default=False)
    da_can_tru: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    lenh_chi_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # mig 106: lệnh NH sinh phiếu (✔ Đã chi)


# ---------- Module Nhân sự / Lương ----------
class ChamCong(Base):
    __tablename__ = "cham_cong"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id"))
    ngay: Mapped[date] = mapped_column(Date)
    gio_vao: Mapped[time | None] = mapped_column(Time, nullable=True)
    gio_ra: Mapped[time | None] = mapped_column(Time, nullable=True)


class NghiPhep(Base):
    __tablename__ = "nghi_phep"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id"))
    tu_ngay: Mapped[date] = mapped_column(Date)
    den_ngay: Mapped[date] = mapped_column(Date)
    loai: Mapped[str | None] = mapped_column(String(20), nullable=True)
    trang_thai: Mapped[str] = mapped_column(trang_thai_duyet_t, default="CHO_DUYET")
    nguoi_duyet: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)


class NgayNghiOt(Base):
    """Working time & Overtime — mỗi dòng là 1 ngày nghỉ hoặc 1 lần tăng ca của 1 NV."""
    __tablename__ = "ngay_nghi_ot"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    ngay: Mapped[date] = mapped_column(Date)
    loai: Mapped[str] = mapped_column(Text)
    so_gio: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    so_ngay: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    trang_thai: Mapped[str] = mapped_column(Text, default="DA_DUYET")   # CHO_DUYET | DA_DUYET | TU_CHOI
    nguoi_duyet: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ly_do_tu_choi: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Overtime Report (mig 80): báo cáo giờ THỰC TẾ sau khi OT được duyệt
    tt_tu: Mapped[str | None] = mapped_column(String(5), nullable=True)        # "17:30"
    tt_den: Mapped[str | None] = mapped_column(String(5), nullable=True)
    so_gio_dang_ky: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    ket_qua_cv: Mapped[str | None] = mapped_column(Text, nullable=True)
    bc_ot_ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    bc_ot_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BaoCaoNgay(Base):
    """Daily Report — mỗi nhân viên tự báo cáo công việc mỗi ngày (1 báo cáo / người / ngày)."""
    __tablename__ = "bao_cao_ngay"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    ngay: Mapped[date] = mapped_column(Date)
    da_lam: Mapped[str] = mapped_column(Text, default="")
    ket_qua: Mapped[str] = mapped_column(Text, default="")
    kho_khan: Mapped[str | None] = mapped_column(Text, nullable=True)
    ke_hoach: Mapped[str | None] = mapped_column(Text, nullable=True)
    so_gio: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    ma_lien_quan: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # mig 154: thông tin giao việc
    giao_viec_email: Mapped[str | None] = mapped_column(String(150), nullable=True)   # người được giao việc
    ten_cong_viec: Mapped[str | None] = mapped_column(String(250), nullable=True)
    cv_bat_dau: Mapped[date | None] = mapped_column(Date, nullable=True)
    cv_ket_thuc: Mapped[date | None] = mapped_column(Date, nullable=True)
    giao_viec_id: Mapped[int | None] = mapped_column(ForeignKey("giao_viec.id", ondelete="SET NULL"), nullable=True)  # mig 155
    tien_do: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)    # mig 159: % tiến độ công việc (0–100), bắt buộc


class GiaoViec(Base):
    """mig 155: việc CEO giao cho một nhân viên (chỉ CEO nhập / sửa); nhân viên chọn khi báo cáo ngày."""
    __tablename__ = "giao_viec"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    email: Mapped[str | None] = mapped_column(String(150), nullable=True)
    ten_cong_viec: Mapped[str] = mapped_column(String(250))
    bat_dau: Mapped[date | None] = mapped_column(Date, nullable=True)
    ket_thuc: Mapped[date | None] = mapped_column(Date, nullable=True)
    ma_du_an: Mapped[str | None] = mapped_column(String(40), nullable=True)   # mig 156
    nguoi_giao: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cap_nhat_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # mig 159: % mới nhất theo báo cáo gắn việc · lúc đạt 100% lần đầu (đã nhắn người giao) · ngày đã nhắc chậm tiến độ
    tien_do: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    hoan_thanh_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    nhac_lech_ngay: Mapped[date | None] = mapped_column(Date, nullable=True)


class ChamCongAnh(Base):
    """mig 173: ⏱ một PHIÊN làm việc theo tác vụ — ảnh + giờ MÁY CHỦ (giờ VN) lúc bắt đầu / kết thúc (app/routers/cham_cong_anh.py)."""
    __tablename__ = "cham_cong_anh"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    giao_viec_id: Mapped[int | None] = mapped_column(ForeignKey("giao_viec.id", ondelete="SET NULL"), nullable=True)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    ten_cong_viec: Mapped[str] = mapped_column(String(250))          # bản chụp — xóa việc không mất giờ công
    ma_du_an: Mapped[str | None] = mapped_column(String(40), nullable=True)
    bat_dau_luc: Mapped[datetime] = mapped_column(DateTime)
    anh_bat_dau: Mapped[str] = mapped_column(String(500))
    bd_vi_do: Mapped[float | None] = mapped_column(Float, nullable=True)
    bd_kinh_do: Mapped[float | None] = mapped_column(Float, nullable=True)
    bd_sai_so: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bd_tuoi_anh: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ket_thuc_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    anh_ket_thuc: Mapped[str | None] = mapped_column(String(500), nullable=True)
    kt_vi_do: Mapped[float | None] = mapped_column(Float, nullable=True)
    kt_kinh_do: Mapped[float | None] = mapped_column(Float, nullable=True)
    kt_sai_so: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kt_tuoi_anh: Mapped[int | None] = mapped_column(Integer, nullable=True)
    nhac_ket_thuc_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)   # mig 178: đã nhắc chưa có ảnh kết thúc
    drive_bd_id: Mapped[str | None] = mapped_column(String(100), nullable=True)     # ☁ bản sao Google Drive
    drive_kt_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # mig 174: kế hoạch & báo cáo trong ngày + đánh giá
    muc_tieu: Mapped[str | None] = mapped_column(Text, nullable=True)
    gio_du_kien_tu: Mapped[str | None] = mapped_column(String(5), nullable=True)
    gio_du_kien_den: Mapped[str | None] = mapped_column(String(5), nullable=True)
    phan_tram: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tu_danh_gia: Mapped[str | None] = mapped_column(Text, nullable=True)
    ql_sao: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ql_nhan_xet: Mapped[str | None] = mapped_column(Text, nullable=True)
    ql_danh_gia_boi: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    ql_danh_gia_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # mig 177: ⏱ đăng ký tăng ca + giải trình làm ngoài giờ không đăng ký
    la_tang_ca: Mapped[bool] = mapped_column(Boolean, default=False)
    noi_dung_tang_ca: Mapped[str | None] = mapped_column(Text, nullable=True)
    giai_trinh: Mapped[str | None] = mapped_column(Text, nullable=True)
    giai_trinh_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    nhac_giai_trinh_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class NgayLe(Base):
    """mig 175: ngày lễ — làm việc ngày này tính tăng ca OT_LE (chấm công ảnh tự ghi tăng ca)."""
    __tablename__ = "ngay_le"
    ngay: Mapped[date] = mapped_column(Date, primary_key=True)
    ten: Mapped[str] = mapped_column(String(120))
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DangKyNhanVien(Base):
    """mig 173: nhân viên TỰ ĐĂNG KÝ tài khoản ở /cham-cong (có EMAIL) — chờ CEO / Admin duyệt mới tạo nguoi_dung."""
    __tablename__ = "dang_ky_nhan_vien"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ho_ten: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(150))
    mat_khau_hash: Mapped[str] = mapped_column(String(255))
    ma_nv: Mapped[str | None] = mapped_column(String(20), nullable=True)
    chuc_danh: Mapped[str | None] = mapped_column(String(120), nullable=True)
    so_dien_thoai: Mapped[str | None] = mapped_column(String(20), nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(12), default="CHO_DUYET")     # CHO_DUYET | DA_DUYET | TU_CHOI
    ly_do_tu_choi: Mapped[str | None] = mapped_column(String(300), nullable=True)
    nguoi_dung_id: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    nhan_vien_id: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id", ondelete="SET NULL"), nullable=True)
    duyet_boi: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    duyet_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BaoCaoNhac(Base):
    """mig 154: nhật ký một lần NHẮC «chưa hoàn thành báo cáo ngày …» của một nhân viên."""
    __tablename__ = "bao_cao_nhac"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ngay: Mapped[date] = mapped_column(Date)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    nguon: Mapped[str] = mapped_column(String(10), default="TU_DONG")        # TU_DONG | TAY
    ket_qua: Mapped[str] = mapped_column(String(10), default="OK")           # OK | LOI
    loi: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_gui: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class NhacViec(Base):
    """Work Reminder — nhắc việc cho chính mình hoặc cho người khác."""
    __tablename__ = "nhac_viec"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nguoi_tao: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    tieu_de: Mapped[str] = mapped_column(Text)
    thoi_diem: Mapped[datetime] = mapped_column(DateTime)              # lúc NHẮC
    han_hoan_thanh: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # hạn PHẢI XONG
    nhom: Mapped[str | None] = mapped_column(String(60), nullable=True)  # mã lô khi "Nhắc tất cả"
    ma_lien_quan: Mapped[str | None] = mapped_column(String(120), nullable=True)
    chuan_bi: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_ho_tro_id: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ho_tro_gi: Mapped[str | None] = mapped_column(Text, nullable=True)
    muc_do: Mapped[str] = mapped_column(String(20), default="BINH_THUONG")
    trang_thai: Mapped[str] = mapped_column(String(20), default="CHO_LAM")
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    xong_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    da_gui_tao: Mapped[bool] = mapped_column(Boolean, default=False)
    # mig 160: ⭐ chấm KẾT QUẢ (1–5 sao) sau khi xong — người đặt lời nhắc (nhắc người khác) hoặc CEO/Admin
    ket_qua_diem: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ket_qua_ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    danh_gia_boi: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id", ondelete="SET NULL"), nullable=True)
    danh_gia_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class NhacViecBanTin(Base):
    """Chốt bản tin tổng hợp theo ngày — khoá chính là ngày nên không gửi trùng."""
    __tablename__ = "nhac_viec_ban_tin"
    ngay: Mapped[date] = mapped_column(Date, primary_key=True)
    so_nguoi: Mapped[int] = mapped_column(Integer, default=0)
    so_viec: Mapped[int] = mapped_column(Integer, default=0)
    ket_qua: Mapped[str | None] = mapped_column(Text, nullable=True)


class NhacViecKhoa(Base):
    """🔒 mig 168: một lời nhắc do người khác giao mà vẫn «Chờ làm» quá N ngày sau hạn → khóa tài khoản + KPI tháng = 0.
    Mỗi lời nhắc một dòng (UNIQUE) nên khởi động lại không khóa / nhắn trùng. Xem app/khoa_nhac_viec.py."""
    __tablename__ = "nhac_viec_khoa"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nhac_viec_id: Mapped[int] = mapped_column(ForeignKey("nhac_viec.id", ondelete="CASCADE"), unique=True)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    nguoi_dung_id: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    thang: Mapped[str] = mapped_column(String(7))
    han: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    khoa_luc: Mapped[datetime] = mapped_column(DateTime)
    da_khoa_tai_khoan: Mapped[bool] = mapped_column(Boolean, default=False)
    mo_khoa_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    mo_khoa_boi: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    chat_da_gui: Mapped[bool] = mapped_column(Boolean, default=False)
    chat_loi: Mapped[str | None] = mapped_column(Text, nullable=True)


class ChatDM(Base):
    """Phòng nhắn riêng giữa bot Google Chat và một người — ghi khi họ nhắn bot lần đầu."""
    __tablename__ = "chat_dm"
    user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    google_email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ten_hthi: Mapped[str | None] = mapped_column(String(200), nullable=True)
    space_name: Mapped[str | None] = mapped_column(String(120), nullable=True)


class BangLuong(Base):
    __tablename__ = "bang_luong"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id"))
    thang: Mapped[str] = mapped_column(String(7))  # 'YYYY-MM'
    luong_co_ban: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    phu_cap: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ot: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    bhxh: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    bhyt: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    bhtn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    thue_tncn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    khau_tru: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    thuc_linh: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    trang_thai: Mapped[str] = mapped_column(trang_thai_duyet_t, default="CHO_DUYET")
    nguoi_duyet_ktt: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    nguoi_ky_ceo: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    cong_chuan: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=26)
    cong_thuc_te: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=26)
    gio_ot_thuong: Mapped[Decimal] = mapped_column(Numeric(6, 1), default=0)
    gio_ot_cuoi_tuan: Mapped[Decimal] = mapped_column(Numeric(6, 1), default=0)
    gio_ot_le: Mapped[Decimal] = mapped_column(Numeric(6, 1), default=0)
    nghi_huong_luong: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=0)    # mig 112 (hiển thị theo mẫu)
    thuong_chuyen_can: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)  # mig 112
    pc_doc_hai: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)         # mig 112
    pc_cong_tac: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)        # mig 112 (miễn thuế - khoán CT phí)
    thuong_htcv: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)        # mig 112 (thưởng hoàn thành CV)
    luong_thuc_te: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tam_ung: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    thu_nhap_chiu_thue: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    mien_thue: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)          # mig 113: ăn ca + OT vượt + PC công tác
    giam_tru_gia_canh: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)  # mig 113: bản thân + phụ thuộc, chốt tại kỳ
    so_phu_thuoc_tinh: Mapped[int] = mapped_column(Integer, default=0)             # mig 113: số phụ thuộc dùng khi tính
    bhxh_dn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    bhyt_dn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    bhtn_dn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    chi_phi_dn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    kpcd_dn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)   # mig 81: kinh phí công đoàn 2%
    email_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    ngay_gui_email: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    phu_cap_khac: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ngay_nghi_kpep: Mapped[Decimal] = mapped_column(Numeric(4, 1), default=0)
    so_phut_di_tre: Mapped[int] = mapped_column(Integer, default=0)
    khau_tru_nghi: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    khau_tru_tre: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    khau_tru_khac: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    thuong_kpi: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)


class CfgThuongKpi(Base):
    __tablename__ = "cfg_thuong_kpi"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    muc_co_so: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=2000000)
    hs_a: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("1.5"))
    hs_b: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("1.0"))
    hs_c: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.5"))
    hs_d: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.0"))


class KyLuong(Base):
    __tablename__ = "ky_luong"
    thang: Mapped[str] = mapped_column(String(7), primary_key=True)
    cong_chuan: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=26)
    ngay_chot: Mapped[date | None] = mapped_column(Date, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(20), default="NHAP")
    da_gui_email: Mapped[bool] = mapped_column(Boolean, default=False)
    tong_thu_nhap: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tong_thuc_linh: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tong_chi_phi_dn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    nguoi_chot: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


# ---------- Module Dịch vụ cho thuê ----------
doi_tuong_thue_t = PGEnum("NHAN_SU", "HOA_CHAT", "VAT_TU", "THIET_BI",
                          name="doi_tuong_thue", create_type=False)


class HopDongThue(Base):
    __tablename__ = "hop_dong_thue"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    so: Mapped[str | None] = mapped_column(String(30), unique=True, nullable=True)
    khach_hang_id: Mapped[int] = mapped_column(ForeignKey("khach_hang.id"))
    doi_tuong: Mapped[str] = mapped_column(doi_tuong_thue_t)
    gia_thue: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    chu_ky: Mapped[str | None] = mapped_column(String(20), nullable=True)  # THANG / QUY
    ngay_bat_dau: Mapped[date] = mapped_column(Date)
    ngay_ket_thuc: Mapped[date] = mapped_column(Date)
    trang_thai: Mapped[str] = mapped_column(String(20), default="HIEU_LUC")
    tai_san: Mapped[list["TaiSanThue"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class TaiSanThue(Base):
    __tablename__ = "tai_san_thue"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    hop_dong_thue_id: Mapped[int] = mapped_column(ForeignKey("hop_dong_thue.id", ondelete="CASCADE"))
    hang_hoa_id: Mapped[int | None] = mapped_column(ForeignKey("hang_hoa.id"), nullable=True)
    nhan_vien_id: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=1)
    ngay_tra: Mapped[date | None] = mapped_column(Date, nullable=True)


# ---------- Module CRM ----------
class ChamSocKH(Base):
    __tablename__ = "cham_soc_kh"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    khach_hang_id: Mapped[int] = mapped_column(ForeignKey("khach_hang.id", ondelete="CASCADE"))
    loai: Mapped[str] = mapped_column(String(20))
    noi_dung: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ngay_hen: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_thuc_hien: Mapped[date | None] = mapped_column(Date, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(20), default="CHO")
    csat: Mapped[Decimal | None] = mapped_column(Numeric(2, 1), nullable=True)
    nguoi_phu_trach: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------- Bán hàng mở rộng: tệp đính kèm + email chào hàng ----------
class TepDinhKem(Base):
    __tablename__ = "tep_dinh_kem"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    doi_tuong: Mapped[str] = mapped_column(String(20))
    doi_tuong_id: Mapped[int] = mapped_column(BigInteger)
    loai: Mapped[str] = mapped_column(String(20), default="KHAC")
    ten_file: Mapped[str] = mapped_column(String(255))
    duong_dan: Mapped[str] = mapped_column(String(500))
    kich_thuoc: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    nguoi_tai_len: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChienDichEmail(Base):
    __tablename__ = "chien_dich_email"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ten: Mapped[str] = mapped_column(String(200))
    tieu_de: Mapped[str] = mapped_column(String(300))
    noi_dung: Mapped[str] = mapped_column(Text)
    bo_loc_abc: Mapped[str | None] = mapped_column(String(3), nullable=True)
    khach_hang_ids: Mapped[str | None] = mapped_column(Text, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(20), default="CHO_DUYET")
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    nguoi_duyet: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EmailLog(Base):
    __tablename__ = "email_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    chien_dich_id: Mapped[int] = mapped_column(ForeignKey("chien_dich_email.id", ondelete="CASCADE"))
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id"), nullable=True)
    email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    trang_thai: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(String(255), nullable=True)
    thoi_diem: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------- Nhật ký liên lạc khách hàng ----------
class LienLac(Base):
    __tablename__ = "lien_lac"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id", ondelete="CASCADE"), nullable=True)
    kenh: Mapped[str] = mapped_column(String(15), default="EMAIL")
    huong: Mapped[str] = mapped_column(String(5), default="DI")
    tieu_de: Mapped[str | None] = mapped_column(String(300), nullable=True)
    noi_dung: Mapped[str | None] = mapped_column(Text, nullable=True)
    lien_quan_loai: Mapped[str | None] = mapped_column(String(15), nullable=True)
    lien_quan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    gui_tu: Mapped[str | None] = mapped_column(String(120), nullable=True)
    nguoi_xu_ly: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    trang_thai: Mapped[str | None] = mapped_column(String(15), nullable=True)
    tu_email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    da_xu_ly: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_y_dinh: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ai_khan: Mapped[str | None] = mapped_column(String(10), nullable=True)
    ai_tom_tat: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_tra_loi: Mapped[str | None] = mapped_column(Text, nullable=True)
    thoi_diem: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())



class CongViec(Base):
    __tablename__ = "cong_viec"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    lien_lac_id: Mapped[int | None] = mapped_column(ForeignKey("lien_lac.id", ondelete="SET NULL"), nullable=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id", ondelete="CASCADE"), nullable=True)
    loai: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tieu_de: Mapped[str] = mapped_column(String(300))
    mo_ta: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_phu_trach: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    uu_tien: Mapped[str] = mapped_column(String(10), default="TRUNG")
    han_xu_ly: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(15), default="MO")
    hoan_thanh_luc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())



class CoHoi(Base):
    __tablename__ = "co_hoi"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id", ondelete="CASCADE"), nullable=True)
    lien_lac_id: Mapped[int | None] = mapped_column(ForeignKey("lien_lac.id", ondelete="SET NULL"), nullable=True)
    bao_gia_id: Mapped[int | None] = mapped_column(ForeignKey("bao_gia.id", ondelete="SET NULL"), nullable=True)
    don_hang_id: Mapped[int | None] = mapped_column(ForeignKey("don_hang.id", ondelete="SET NULL"), nullable=True)
    nguon: Mapped[str | None] = mapped_column(String(20), default="EMAIL")
    tieu_de: Mapped[str | None] = mapped_column(String(300), nullable=True)
    giai_doan: Mapped[str] = mapped_column(String(15), default="MOI")
    gia_tri_dk: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    nguoi_phu_trach: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    ly_do_thua: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BankRecord(Base):
    __tablename__ = "bank_record"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    loai: Mapped[str] = mapped_column(String(4), default="CHI")      # THU | CHI
    ngan_hang: Mapped[str | None] = mapped_column(String(60), nullable=True)
    dien_giai: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ma_ban: Mapped[str | None] = mapped_column(String(60), nullable=True)
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id"), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BankTaiKhoan(Base):
    __tablename__ = "bank_tai_khoan"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ten: Mapped[str] = mapped_column(String(60))
    so_tk: Mapped[str | None] = mapped_column(String(40), nullable=True)
    so_du_dau: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ngay_du_dau: Mapped[date | None] = mapped_column(Date, nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ChiCoDinh(Base):
    __tablename__ = "chi_co_dinh"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ten: Mapped[str] = mapped_column(String(120))
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ngay_trong_thang: Mapped[int] = mapped_column(BigInteger, default=5)
    dang_ap_dung: Mapped[bool] = mapped_column(Boolean, default=True)
    ghi_chu: Mapped[str | None] = mapped_column(String(200), nullable=True)


class LaiLoRecord(Base):
    __tablename__ = "lai_lo_record"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ngay: Mapped[date] = mapped_column(Date, unique=True)
    doanh_thu: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    chi_phi_don: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    lai_gop: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    chi_phi_khac: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    lai_lo: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    chi_nhan_su: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)      # mig 142: lương + BH DN + thuê ngoài (lũy kế năm)


class PhanTichAi(Base):
    """mig 144: bản NHẬN ĐỊNH AI của tab Overall Financial › Phân tích dữ liệu (chỉ CEO) — lưu để mở tab không phải gọi lại AI."""
    __tablename__ = "phan_tich_ai"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    nguoi_dung_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mo_hinh: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ket_qua: Mapped[dict] = mapped_column(JSONB)


class NganSach(Base):
    __tablename__ = "ngan_sach"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    thang: Mapped[str] = mapped_column(String(7), unique=True)   # 'YYYY-MM'
    thu_ke_hoach: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    chi_ke_hoach: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(String(200), nullable=True)


class VonMuc(Base):
    __tablename__ = "von_muc"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    loai: Mapped[str] = mapped_column(String(10))     # VCSH | TSCD | NO_DH
    ten: Mapped[str] = mapped_column(String(160))
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ChiNgoaiLenh(Base):
    """mig 121: vết mọi khoản ghi «đã trả NCC» KHÔNG qua lệnh chi ngân hàng (từ 18/09/2026)."""
    __tablename__ = "chi_ngoai_lenh"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    don_mua_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cong_no_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    nguon: Mapped[str] = mapped_column(String(20))
    ly_do: Mapped[str | None] = mapped_column(String(300), nullable=True)
    nguoi_dung_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class LenhChiBank(Base):
    __tablename__ = "lenh_chi_bank"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    don_mua_id: Mapped[int | None] = mapped_column(ForeignKey("don_mua.id"), nullable=True)
    cong_no_id: Mapped[int | None] = mapped_column(ForeignKey("cong_no.id"), nullable=True)
    phieu_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)   # mig 120: lệnh của phiếu chi TẠM ỨNG / CỌC NCC lập tay
    hinh_thuc: Mapped[str | None] = mapped_column(String(30), nullable=True)
    ngay_tt: Mapped[date | None] = mapped_column(Date, nullable=True)
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    de_nghi_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(12), default="CHO_DUYET")
    duyet_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    nguoi_duyet: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id"), nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(BigInteger, nullable=True)     # mig 107: người đề nghị
    chi_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(String(200), nullable=True)
    so_tien_dot: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)  # mig 129: phần CHI THÊM của lệnh (= lũy kế − đã trả thật)


class ThamSoTaiChinh(Base):
    __tablename__ = "tham_so_tai_chinh"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, default=1)
    von_chu_so_huu: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tai_san_co_dinh: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    no_dai_han: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    chi_co_dinh_thang: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)


class KhoanVay(Base):
    __tablename__ = "khoan_vay"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    so: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)
    ben_cho_vay: Mapped[str] = mapped_column(String(160))
    loai: Mapped[str] = mapped_column(String(12), default="NGAN_HAN")
    so_tien_goc: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    lai_suat_nam: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=0)
    phuong_thuc: Mapped[str] = mapped_column(String(16), default="GOC_DEU")
    ngay_nhan: Mapped[date] = mapped_column(Date)
    so_ky: Mapped[int] = mapped_column(Integer, default=12)
    chu_ky_thang: Mapped[int] = mapped_column(Integer, default=1)   # cũ (giữ tương thích)
    chu_ky_ngay: Mapped[int | None] = mapped_column(Integer, nullable=True)   # số ngày mỗi kỳ (mig 73)
    ngay_dao_han: Mapped[date | None] = mapped_column(Date, nullable=True)
    tk_tien: Mapped[str] = mapped_column(String(10), default="112")
    con_lai_goc: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    trang_thai: Mapped[str] = mapped_column(String(16), default="DANG_VAY")
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)   # diễn giải khoản vay
    du_an_id: Mapped[int | None] = mapped_column(ForeignKey("du_an.id", ondelete="SET NULL"), nullable=True)   # mig 65
    ngay_tra_thang: Mapped[int | None] = mapped_column(Integer, nullable=True)   # ngày trả cố định hàng tháng (mig 75)
    goc_ky: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)   # gốc trả cố định mỗi kỳ (mig 76)
    lai_theo_thang: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=False)   # lãi kỳ = dư nợ x lãi năm/12 (mig 77)


class LichTraNo(Base):
    __tablename__ = "lich_tra_no"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    khoan_vay_id: Mapped[int] = mapped_column(ForeignKey("khoan_vay.id", ondelete="CASCADE"))
    ky: Mapped[int] = mapped_column(Integer)
    ngay_den_han: Mapped[date] = mapped_column(Date)
    du_no_dau: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    goc_phai_tra: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    lai_phai_tra: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tong_phai_tra: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    du_no_cuoi: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    da_tra: Mapped[bool] = mapped_column(Boolean, default=False)
    ngay_tra: Mapped[date | None] = mapped_column(Date, nullable=True)


class ThamSoLuong(Base):
    __tablename__ = "tham_so_luong"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    tl_bhxh_nv: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.08"))
    tl_bhyt_nv: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.015"))
    tl_bhtn_nv: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.01"))
    tru_bh_nv: Mapped[bool] = mapped_column(Boolean, default=False)  # mig 112: False = KHÔNG trừ BH vào lương NV (theo mẫu)
    tl_bhxh_dn: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.175"))
    tl_bhyt_dn: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.03"))
    tl_bhtn_dn: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.01"))
    tran_bhxh_bhyt: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=46800000)
    tran_bhtn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=99200000)
    giam_tru_ban_than: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=11000000)
    giam_tru_phu_thuoc: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=4400000)
    mien_thue_an: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=730000)
    hs_ot_thuong: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("1.5"))
    hs_ot_cuoi_tuan: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("2.0"))
    hs_ot_le: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("3.0"))
    tl_kpcd_dn: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.02"))  # mig 81
    luong_co_so: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=2340000)
    luong_toi_thieu_vung: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=4960000)
    bac_thue: Mapped[str] = mapped_column(Text, default="[]")
    # mig 136: tham số thuế cá nhân THUÊ NGOÀI (không ký HĐLĐ / HĐLĐ < 3 tháng) — TT 111/2013 Điều 25.1.i
    tn_nguong_khau_tru: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=2000000)
    tn_tl_thue_cu_tru: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.10"))
    tn_tl_thue_khong_cu_tru: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.20"))
    tn_nguong_khong_tien_mat: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=5000000)


class NhanSuThueNgoai(Base):
    """mig 136: cá nhân thuê ngoài (dịch vụ / khoán việc / CTV / thời vụ / hộ kinh doanh) — không thuộc bảng lương."""
    __tablename__ = "nhan_su_thue_ngoai"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ho_ten: Mapped[str] = mapped_column(String(120))
    ngay_sinh: Mapped[date | None] = mapped_column(Date, nullable=True)
    cccd: Mapped[str | None] = mapped_column(String(20), nullable=True)
    cccd_ngay_cap: Mapped[date | None] = mapped_column(Date, nullable=True)
    cccd_noi_cap: Mapped[str | None] = mapped_column(String(120), nullable=True)
    dia_chi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dien_thoai: Mapped[str | None] = mapped_column(String(30), nullable=True)
    email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ma_so_thue: Mapped[str | None] = mapped_column(String(20), nullable=True)
    cu_tru: Mapped[bool] = mapped_column(Boolean, default=True)
    loai_hop_dong: Mapped[str] = mapped_column(String(16), default="DICH_VU")
    so_hop_dong: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ngay_ky: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_bat_dau: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_ket_thuc: Mapped[date | None] = mapped_column(Date, nullable=True)
    noi_dung_cv: Mapped[str | None] = mapped_column(Text, nullable=True)
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    don_vi: Mapped[str | None] = mapped_column(String(30), nullable=True)
    ngan_hang: Mapped[str | None] = mapped_column(String(80), nullable=True)
    so_tai_khoan: Mapped[str | None] = mapped_column(String(30), nullable=True)
    chu_tai_khoan: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cam_ket_08: Mapped[bool] = mapped_column(Boolean, default=False)
    cam_ket_ngay: Mapped[date | None] = mapped_column(Date, nullable=True)
    hkd_hoa_don: Mapped[bool] = mapped_column(Boolean, default=False)
    tk_chi_phi: Mapped[str] = mapped_column(String(10), default="642")
    ho_so: Mapped[dict] = mapped_column(JSONB, default=dict)
    trang_thai: Mapped[str] = mapped_column(String(16), default="DANG_HOP_TAC")
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())


class KtThuKhachCho(Base):
    """mig 137: thư KHÁCH HÀNG về hóa đơn bán / thanh toán — AI đọc, chờ kế toán xác nhận."""
    __tablename__ = "kt_thu_khach_cho"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    message_id: Mapped[str | None] = mapped_column(String(250), unique=True, nullable=True)
    tu_email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    tieu_de: Mapped[str | None] = mapped_column(String(250), nullable=True)
    noi_dung: Mapped[str | None] = mapped_column(Text, nullable=True)
    ngay_thu: Mapped[date | None] = mapped_column(Date, nullable=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id", ondelete="SET NULL"), nullable=True)
    ai_khach_ten: Mapped[str | None] = mapped_column(String(200), nullable=True)
    loai: Mapped[str] = mapped_column(String(24), default="KHAC")
    so_hoa_don: Mapped[str | None] = mapped_column(String(80), nullable=True)
    so_tien: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)
    ngay_chuyen: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngan_hang: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ma_don: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ai_tom_tat: Mapped[str | None] = mapped_column(String(400), nullable=True)
    hoa_don_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cong_no_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(16), default="CHO_XAC_NHAN")
    ket_qua: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    nguoi_xu_ly: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    xu_ly_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class KtHdGuiKhach(Base):
    """mig 138: thư công ty GỬI ĐI có hóa đơn bán (Bcc về inf@) — khớp hóa đơn bán để ghi 'đã gửi khách'."""
    __tablename__ = "kt_hd_gui_khach"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    message_id: Mapped[str | None] = mapped_column(String(250), unique=True, nullable=True)
    tu_email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    den_email: Mapped[str | None] = mapped_column(String(300), nullable=True)
    tieu_de: Mapped[str | None] = mapped_column(String(250), nullable=True)
    ngay_gui: Mapped[date | None] = mapped_column(Date, nullable=True)
    so_hoa_don: Mapped[str | None] = mapped_column(String(80), nullable=True)
    so_tien: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)
    ten_file: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ai_khach_ten: Mapped[str | None] = mapped_column(String(200), nullable=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id", ondelete="SET NULL"), nullable=True)
    hoa_don_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cong_no_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(16), default="CHUA_KHOP")
    nguoi_xu_ly: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    xu_ly_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # mig 145: thư cổng HĐĐT (MISA meInvoice…) báo hóa đơn BÁN của công ty
    nguon: Mapped[str | None] = mapped_column(String(12), nullable=True)                 # BCC | HDDT
    tien_truoc_thue: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)
    tien_thue: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)
    link_tra_cuu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ma_tra_cuu: Mapped[str | None] = mapped_column(String(40), nullable=True)
    noi_dung: Mapped[str | None] = mapped_column(Text, nullable=True)


class NghiTrungBoQua(Base):
    """mig 140: nhóm nghi trùng CEO đã xác nhận KHÔNG trùng → bỏ cảnh báo / bỏ chặn."""
    __tablename__ = "nghi_trung_bo_qua"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    loai: Mapped[str] = mapped_column(String(12))
    khoa: Mapped[str] = mapped_column(String(120))
    mo_ta: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ly_do: Mapped[str | None] = mapped_column(String(300), nullable=True)
    nguoi_dung_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())


class ThanhToanThueNgoai(Base):
    """mig 136: một lần chi trả cho cá nhân thuê ngoài — thuế TNCN khấu trừ theo thuế suất toàn phần."""
    __tablename__ = "thanh_toan_thue_ngoai"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    thue_ngoai_id: Mapped[int] = mapped_column(ForeignKey("nhan_su_thue_ngoai.id", ondelete="CASCADE"))
    ky: Mapped[str] = mapped_column(String(7))
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    noi_dung: Mapped[str | None] = mapped_column(String(255), nullable=True)
    khoi_luong: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=1)
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    thu_nhap: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    khoan_khac: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    thue_suat: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=0)
    ly_do_thue: Mapped[str | None] = mapped_column(String(160), nullable=True)
    thue_tncn: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    thuc_nhan: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    hinh_thuc: Mapped[str] = mapped_column(String(4), default="CK")
    so_chung_tu: Mapped[str | None] = mapped_column(String(60), nullable=True)
    bien_ban_nghiem_thu: Mapped[bool] = mapped_column(Boolean, default=False)
    chung_tu_khau_tru: Mapped[str | None] = mapped_column(String(60), nullable=True)
    so_hoa_don: Mapped[str | None] = mapped_column(String(60), nullable=True)
    canh_bao: Mapped[list] = mapped_column(JSONB, default=list)
    trang_thai: Mapped[str] = mapped_column(String(12), default="NHAP")
    nguoi_tao: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    nguoi_duyet: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ngay_duyet: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_chi: Mapped[date | None] = mapped_column(Date, nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())


class QuyTrichLap(Base):
    __tablename__ = "quy_trich_lap"
    ma: Mapped[str] = mapped_column(String(20), primary_key=True)
    ten: Mapped[str] = mapped_column(String(160))
    ban_chat: Mapped[str] = mapped_column(String(12), default="TRUOC_THUE")
    tk_no: Mapped[str] = mapped_column(String(10))
    tk_co: Mapped[str] = mapped_column(String(10))
    gioi_han: Mapped[str] = mapped_column(String(20), default="NONE")
    so_du: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    hoat_dong: Mapped[bool] = mapped_column(Boolean, default=True)


class GiaoDichQuy(Base):
    __tablename__ = "giao_dich_quy"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma_quy: Mapped[str] = mapped_column(ForeignKey("quy_trich_lap.ma"))
    loai: Mapped[str] = mapped_column(String(12))
    ky: Mapped[str] = mapped_column(String(7))
    ngay: Mapped[date] = mapped_column(Date, default=date.today)
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0))
    dien_giai: Mapped[str | None] = mapped_column(Text, nullable=True)
    but_toan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class DuAnThietKe(Base):
    __tablename__ = "du_an_thiet_ke"
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"), primary_key=True)
    cong_nghe: Mapped[str | None] = mapped_column(Text, nullable=True)
    cong_suat_tk: Mapped[str | None] = mapped_column(String(80), nullable=True)
    tieu_chuan: Mapped[str | None] = mapped_column(String(120), nullable=True)
    thong_so: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_thiet_ke: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ngay_duyet: Mapped[date | None] = mapped_column(Date, nullable=True)
    phien_ban: Mapped[str | None] = mapped_column(String(20), default="v1.0")
    trang_thai: Mapped[str] = mapped_column(String(16), default="DU_THAO")
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)


class DuAnMoc(Base):
    __tablename__ = "du_an_moc"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    thu_tu: Mapped[int] = mapped_column(Integer, default=0)
    ten: Mapped[str] = mapped_column(String(200))
    giai_doan: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ngay_bd_kh: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_kt_kh: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_kt_tt: Mapped[date | None] = mapped_column(Date, nullable=True)
    trong_so: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=1)
    phan_tram: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    trang_thai: Mapped[str] = mapped_column(String(16), default="CHUA_BAT_DAU")
    phu_trach: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)


class DuAnAnToan(Base):
    __tablename__ = "du_an_an_toan"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    hang_muc: Mapped[str] = mapped_column(String(200))
    moi_nguy: Mapped[str | None] = mapped_column(Text, nullable=True)
    muc_rui_ro: Mapped[str] = mapped_column(String(10), default="TRUNG")
    bien_phap: Mapped[str | None] = mapped_column(Text, nullable=True)
    phu_trach: Mapped[str | None] = mapped_column(String(120), nullable=True)
    han: Mapped[date | None] = mapped_column(Date, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(16), default="MO")
    nguoi_danh_gia: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ngay_danh_gia: Mapped[date | None] = mapped_column(Date, default=date.today)


class DuAnNhatKy(Base):
    __tablename__ = "du_an_nhat_ky"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    ngay: Mapped[date] = mapped_column(Date, default=date.today)
    noi_dung: Mapped[str | None] = mapped_column(Text, nullable=True)
    nhan_luc: Mapped[str | None] = mapped_column(String(120), nullable=True)
    thiet_bi: Mapped[str | None] = mapped_column(String(200), nullable=True)
    thoi_tiet: Mapped[str | None] = mapped_column(String(60), nullable=True)
    van_de: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_ghi: Mapped[str | None] = mapped_column(String(120), nullable=True)


class DuAnTaiLieu(Base):
    __tablename__ = "du_an_tai_lieu"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    loai: Mapped[str] = mapped_column(String(20), default="KHAC")
    ten: Mapped[str] = mapped_column(String(255))
    ma_so: Mapped[str | None] = mapped_column(String(60), nullable=True)
    phien_ban: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ngay: Mapped[date | None] = mapped_column(Date, default=date.today)
    duong_dan: Mapped[str | None] = mapped_column(Text, nullable=True)
    kich_thuoc: Mapped[int] = mapped_column(BigInteger, default=0)
    trang_thai: Mapped[str] = mapped_column(String(16), default="HIEU_LUC")
    nguoi_tao: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)


class DuAnKpi(Base):
    __tablename__ = "du_an_kpi"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    ten: Mapped[str] = mapped_column(String(200))
    don_vi: Mapped[str | None] = mapped_column(String(40), nullable=True)
    chieu: Mapped[str] = mapped_column(String(8), default="CAO")
    muc_tieu: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    thuc_te: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    trong_so: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=1)
    ky: Mapped[str | None] = mapped_column(String(7), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)


class DuAnBaoCao(Base):
    __tablename__ = "du_an_bao_cao"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    ky: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tieu_de: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tien_do: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    noi_dung: Mapped[str | None] = mapped_column(Text, nullable=True)
    van_de: Mapped[str | None] = mapped_column(Text, nullable=True)
    ngay: Mapped[date | None] = mapped_column(Date, default=date.today)
    nguoi_tao: Mapped[str | None] = mapped_column(String(120), nullable=True)


class DuAnChiTieu(Base):
    __tablename__ = "du_an_chi_tieu"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    thu_tu: Mapped[int] = mapped_column(Integer, default=0)
    ten: Mapped[str] = mapped_column(String(120))
    don_vi: Mapped[str | None] = mapped_column(String(40), nullable=True)
    gia_tri_vao: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    gioi_han_ra: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(String(200), nullable=True)


class DuAnDuToan(Base):
    """Danh mục thiết bị - vật tư - nhân sự... phục vụ lập dự toán dự án."""
    __tablename__ = "du_an_du_toan"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_an_id: Mapped[int] = mapped_column(ForeignKey("du_an.id", ondelete="CASCADE"))
    loai: Mapped[str] = mapped_column(Text, default="THIET_BI")
    ten: Mapped[str] = mapped_column(String(250))
    quy_cach: Mapped[str | None] = mapped_column(Text, nullable=True)                 # mig 163: TEXT
    don_vi: Mapped[str | None] = mapped_column(String(40), nullable=True)
    so_luong: Mapped[Decimal] = mapped_column(Numeric(18, 3), default=1)
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    thu_tu: Mapped[int] = mapped_column(Integer, default=0)
    hang_hoa_id: Mapped[int | None] = mapped_column(ForeignKey("hang_hoa.id", ondelete="SET NULL"), nullable=True)  # mig 118
    don_mua_id: Mapped[int | None] = mapped_column(ForeignKey("don_mua.id", ondelete="SET NULL"), nullable=True)   # mig 147: PO lập từ dòng BOQ
    # mig 163 (31/10/2026): ngang Dự toán hàng bán — NCC · mã SP · spec · nhà sản xuất · liên kết danh mục Sản phẩm NCC
    nha_cung_cap_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id", ondelete="SET NULL"), nullable=True)
    ncc_ten: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ma_sp: Mapped[str | None] = mapped_column(String(60), nullable=True)
    spec: Mapped[str | None] = mapped_column(Text, nullable=True)
    nha_san_xuat: Mapped[str | None] = mapped_column(String(150), nullable=True)
    san_pham_ncc_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


# ---------- Thiết bị thi công: sổ cá thể + cấp phát/thu hồi theo dự án (mig 165) ----------
class ThietBiThiCong(Base):
    __tablename__ = "thiet_bi_thi_cong"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)
    ten: Mapped[str] = mapped_column(String(200))
    loai: Mapped[str] = mapped_column(String(20), default="MAY_MOC")        # MAY_MOC/DUNG_CU/DO_DO/AN_TOAN/KHAC
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    serial: Mapped[str | None] = mapped_column(String(120), nullable=True)
    nguyen_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ngay_mua: Mapped[date | None] = mapped_column(Date, nullable=True)
    tinh_trang: Mapped[str] = mapped_column(String(16), default="SAN_SANG")  # SAN_SANG/DANG_CAP_PHAT/BAO_TRI/HONG/THANH_LY
    du_an_hien_tai_id: Mapped[int | None] = mapped_column(ForeignKey("du_an.id", ondelete="SET NULL"), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CapPhatThietBi(Base):
    __tablename__ = "cap_phat_thiet_bi"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    thiet_bi_id: Mapped[int] = mapped_column(ForeignKey("thiet_bi_thi_cong.id", ondelete="CASCADE"))
    du_an_id: Mapped[int | None] = mapped_column(ForeignKey("du_an.id", ondelete="SET NULL"), nullable=True)
    nguoi_nhan_id: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id", ondelete="SET NULL"), nullable=True)
    ngay_cap: Mapped[date] = mapped_column(Date, default=date.today)
    tinh_trang_cap: Mapped[str | None] = mapped_column(Text, nullable=True)
    ngay_tra: Mapped[date | None] = mapped_column(Date, nullable=True)       # NULL = đang giữ ngoài công trường
    tinh_trang_tra: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_duyet_id: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id", ondelete="SET NULL"), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---------- Mô tả công việc (JD) & KPI theo vị trí + đánh giá theo kỳ ----------
class MoTaCongViec(Base):
    __tablename__ = "mo_ta_cong_viec"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    vai_tro: Mapped[str] = mapped_column(String(20), unique=True)
    chuc_danh: Mapped[str] = mapped_column(String(150))
    cap_bac: Mapped[str | None] = mapped_column(String(40), nullable=True)
    bao_cao_cho: Mapped[str | None] = mapped_column(String(40), nullable=True)
    muc_dich: Mapped[str | None] = mapped_column(Text, nullable=True)
    trach_nhiem: Mapped[str | None] = mapped_column(Text, nullable=True)
    quyen_han: Mapped[str | None] = mapped_column(Text, nullable=True)
    yeu_cau: Mapped[str | None] = mapped_column(Text, nullable=True)
    cap_nhat_luc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KpiViTri(Base):
    __tablename__ = "kpi_vi_tri"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    vai_tro: Mapped[str] = mapped_column(String(20))
    ten: Mapped[str] = mapped_column(String(200))
    don_vi: Mapped[str | None] = mapped_column(String(30), nullable=True)
    trong_so: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    muc_tieu: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    chieu: Mapped[str] = mapped_column(String(8), default="CAO")
    chu_ky: Mapped[str] = mapped_column(String(8), default="THANG")
    mo_ta: Mapped[str | None] = mapped_column(String(300), nullable=True)
    thu_tu: Mapped[int] = mapped_column(Integer, default=0)


class DanhGiaKy(Base):
    __tablename__ = "danh_gia_ky"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    vai_tro: Mapped[str | None] = mapped_column(String(20), nullable=True)
    loai_ky: Mapped[str] = mapped_column(String(8))
    ky: Mapped[str] = mapped_column(String(12))
    tong_diem: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=0)
    xep_loai: Mapped[str | None] = mapped_column(String(2), nullable=True)
    nhan_xet: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_danh_gia: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    chi_tiet: Mapped[list["DanhGiaCt"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class DanhGiaCt(Base):
    __tablename__ = "danh_gia_ct"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    danh_gia_id: Mapped[int] = mapped_column(ForeignKey("danh_gia_ky.id", ondelete="CASCADE"))
    kpi_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ten: Mapped[str] = mapped_column(String(200))
    trong_so: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    muc_tieu: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    gia_tri_thuc: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    phan_tram_dat: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    diem: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=0)


# ---------- Cho thuê: tài sản · chi phí vận hành · bảo trì ----------
class TaiSanChoThue(Base):
    __tablename__ = "tai_san_cho_thue"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str] = mapped_column(String(40), unique=True)
    ten_du_an: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ten: Mapped[str] = mapped_column(String(200))
    loai: Mapped[str] = mapped_column(String(20), default="THIET_BI")
    loai_he_thong: Mapped[str | None] = mapped_column(String(30), nullable=True)
    nguyen_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    gia_thue_thang: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    don_vi_gia: Mapped[str | None] = mapped_column(String(20), default="VND/THANG")   # VND/THANG | VND/M3 (mig 66)
    khau_hao_thang: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    so_hop_dong: Mapped[str | None] = mapped_column(String(60), nullable=True)             # mig 126
    ngay_ky_hd: Mapped[date | None] = mapped_column(Date, nullable=True)                  # mig 126
    so_thang_hd: Mapped[int | None] = mapped_column(Integer, nullable=True)               # mig 125: thời hạn HĐ = thời gian khấu hao
    ngay_bat_dau_hd: Mapped[date | None] = mapped_column(Date, nullable=True)            # mig 125
    san_luong_toi_thieu: Mapped[Decimal | None] = mapped_column(Numeric(15, 1), default=0)   # mig 125: m³/tháng cam kết tối thiểu
    san_luong_du_kien: Mapped[Decimal | None] = mapped_column(Numeric(15, 1), default=0)     # mig 125: m³/tháng dự kiến
    ngay_mua: Mapped[date | None] = mapped_column(Date, nullable=True)
    tinh_trang: Mapped[str] = mapped_column(String(16), default="SAN_SANG")
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id"), nullable=True)
    vi_tri: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CtThietBi(Base):
    """Thiết bị / vật tư cấu thành của một dự án cho thuê (mig 67)."""
    __tablename__ = "ct_thiet_bi"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tai_san_id: Mapped[int] = mapped_column(ForeignKey("tai_san_cho_thue.id", ondelete="CASCADE"))
    ten: Mapped[str] = mapped_column(String(250))
    thong_so: Mapped[str | None] = mapped_column(Text, nullable=True)
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=1)
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)


class CtBaoCaoVh(Base):
    """Báo cáo vận hành dự án cho thuê: KY_THUAT | HOA_CHAT_VT (mig 68)."""
    __tablename__ = "ct_bao_cao_vh"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tai_san_id: Mapped[int] = mapped_column(ForeignKey("tai_san_cho_thue.id", ondelete="CASCADE"))
    loai: Mapped[str] = mapped_column(String(20), default="KY_THUAT")
    ngay: Mapped[date | None] = mapped_column(Date, server_default=func.current_date())
    vi_tri: Mapped[str | None] = mapped_column(String(150), nullable=True)   # mig 69
    noi_dung: Mapped[str] = mapped_column(Text)          # chỉ tiêu (KT) / tên hóa chất-vật tư
    thong_so: Mapped[str | None] = mapped_column(Text, nullable=True)   # kết quả test (KT)
    so_luong: Mapped[Decimal | None] = mapped_column(Numeric(15, 3), nullable=True)   # SL dùng (HC: tự tính)
    luong_ton: Mapped[Decimal | None] = mapped_column(Numeric(15, 3), nullable=True)  # lượng tồn (HC, mig 70)
    luong_nhap: Mapped[Decimal | None] = mapped_column(Numeric(15, 3), nullable=True) # lượng nhập trong ngày (mig 71)
    don_vi: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id"), nullable=True)


class CtBcvhChiTieu(Base):
    """Bộ MẪU báo cáo vận hành theo dự án: chỉ tiêu KT hoặc hóa chất-vật tư (mig 69, 70)."""
    __tablename__ = "ct_bcvh_chi_tieu"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tai_san_id: Mapped[int] = mapped_column(ForeignKey("tai_san_cho_thue.id", ondelete="CASCADE"))
    loai: Mapped[str | None] = mapped_column(String(20), default="KY_THUAT")   # KY_THUAT | HOA_CHAT_VT
    vi_tri: Mapped[str | None] = mapped_column(String(150), nullable=True)
    chi_tieu: Mapped[str] = mapped_column(String(250))    # tên chỉ tiêu / tên hóa chất-vật tư
    don_vi: Mapped[str | None] = mapped_column(String(20), nullable=True)
    thu_tu: Mapped[int] = mapped_column(Integer, default=0)
    tinh_tien: Mapped[bool | None] = mapped_column(Boolean, default=True)   # mig 128: đồng hồ KHOI_LUONG có tính tiền


class ChiPhiVanHanh(Base):
    __tablename__ = "chi_phi_van_hanh"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tai_san_id: Mapped[int | None] = mapped_column(ForeignKey("tai_san_cho_thue.id", ondelete="SET NULL"), nullable=True)
    ma_ban_hang: Mapped[str | None] = mapped_column(String(40), nullable=True)
    loai_chi_phi: Mapped[str] = mapped_column(String(16), default="VAT_TU")
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ngay: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    yeu_cau_mua_id: Mapped[int | None] = mapped_column(ForeignKey("yeu_cau_mua.id", ondelete="SET NULL"), nullable=True)
    mo_ta: Mapped[str | None] = mapped_column(String(300), nullable=True)
    nguon: Mapped[str] = mapped_column(String(16), default="THU_CONG")
    # mig 127: ghi theo MÃ HÀNG BÁN THẬT + nối PO / hóa đơn MUA (khoản đã nối → tính chi phí qua PO / hóa đơn, không cộng lần 2)
    don_hang_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    don_mua_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    hoa_don_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    so_hoa_don: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ncc_ten: Mapped[str | None] = mapped_column(String(200), nullable=True)


class KeHoachBaoTri(Base):
    __tablename__ = "ke_hoach_bao_tri"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tai_san_id: Mapped[int] = mapped_column(ForeignKey("tai_san_cho_thue.id", ondelete="CASCADE"))
    ten_cong_viec: Mapped[str] = mapped_column(String(200))
    chu_ky_ngay: Mapped[int] = mapped_column(Integer, default=90)
    ngay_ke_tiep: Mapped[date | None] = mapped_column(Date, nullable=True)
    lan_cuoi: Mapped[date | None] = mapped_column(Date, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(16), default="KE_HOACH")
    chi_phi_du_kien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---------- Cho thuê: định mức & tiêu hao theo hệ thống/tháng ----------
class CtNccEmail(Base):
    __tablename__ = "ct_ncc_email"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tai_san_id: Mapped[int | None] = mapped_column(ForeignKey("tai_san_cho_thue.id", ondelete="CASCADE"), nullable=True)
    email: Mapped[str] = mapped_column(String(160))
    ten_ncc: Mapped[str | None] = mapped_column(String(200), nullable=True)
    hoa_chat_vat_tu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CtHoaDonDauVao(Base):
    __tablename__ = "ct_hoa_don_dau_vao"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tai_san_id: Mapped[int | None] = mapped_column(ForeignKey("tai_san_cho_thue.id", ondelete="SET NULL"), nullable=True)
    ma_du_an: Mapped[str | None] = mapped_column(String(60), nullable=True)
    tu_email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    ncc_ten: Mapped[str | None] = mapped_column(String(200), nullable=True)
    so_hoa_don: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ngay_hd: Mapped[date | None] = mapped_column(Date, nullable=True)
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    mo_ta: Mapped[str | None] = mapped_column(String(300), nullable=True)
    tieu_de: Mapped[str | None] = mapped_column(String(250), nullable=True)
    message_id: Mapped[str | None] = mapped_column(String(250), unique=True, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(16), default="CHO_XAC_NHAN")
    loai_chi_phi: Mapped[str] = mapped_column(String(16), default="VAT_TU")
    so_luong: Mapped[Decimal | None] = mapped_column(Numeric(15, 3), nullable=True)
    don_vi_hang: Mapped[str | None] = mapped_column(String(20), nullable=True)
    don_gia: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    chi_phi_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class KtHoaDonCho(Base):
    __tablename__ = "kt_hoa_don_cho"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nha_cung_cap_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id", ondelete="SET NULL"), nullable=True)
    tu_email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    ncc_ten: Mapped[str | None] = mapped_column(String(200), nullable=True)
    so_hoa_don: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ngay_hd: Mapped[date | None] = mapped_column(Date, nullable=True)
    tien_truoc_thue: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    thue_suat: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=8)
    tong_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    mo_ta: Mapped[str | None] = mapped_column(String(300), nullable=True)
    tieu_de: Mapped[str | None] = mapped_column(String(250), nullable=True)
    message_id: Mapped[str | None] = mapped_column(String(250), unique=True, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(16), default="CHO_XAC_NHAN")
    tk_chi_phi: Mapped[str | None] = mapped_column(String(10), nullable=True)
    link_tra_cuu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ma_tra_cuu: Mapped[str | None] = mapped_column(String(40), nullable=True)
    don_hang_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    hoa_don_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    don_mua_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)      # mig 141: PO gợi ý / kế toán chọn
    po_khop: Mapped[str | None] = mapped_column(String(20), nullable=True)         # SO_HD | TIEN | TIEN_TRUOC (+n) | TAY | BO
    # mig 169: đọc thư cổng HĐĐT theo nhãn (app/hddt_doc_nhan.py)
    ky_hieu: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ncc_mst: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ma_cqt: Mapped[str | None] = mapped_column(String(40), nullable=True)
    nguon_doc: Mapped[str | None] = mapped_column(String(12), nullable=True)       # NHAN | AI | REGEX | XML | PDF (2 loại sau: file tự tải, mig 171)
    trung_voi_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)    # BO_QUA vì trùng dòng này
    # mig 171: tự tải hóa đơn từ link / mã tra cứu (app/hddt_tai_ve.py) — file nằm ở tep_dinh_kem doi_tuong='KT_HDC'
    tai_tt: Mapped[str | None] = mapped_column(String(12), nullable=True)          # OK | LOI | KHONG_HT
    tai_lan: Mapped[int] = mapped_column(Integer, default=0)
    tai_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tai_ghi_chu: Mapped[str | None] = mapped_column(String(300), nullable=True)


class BgEmailCho(Base):
    """📥 Báo giá NCC đọc từ EMAIL (AI) — CHỜ XÁC NHẬN rồi mới vào Sản phẩm NCC / hồ sơ NCC (mig 131)."""
    __tablename__ = "bg_email_cho"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    message_id: Mapped[str | None] = mapped_column(String(250), unique=True, nullable=True)
    tu_email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    tieu_de: Mapped[str | None] = mapped_column(String(250), nullable=True)
    ngay_thu: Mapped[date | None] = mapped_column(Date, nullable=True)
    nha_cung_cap_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id", ondelete="SET NULL"), nullable=True)
    ncc_ai: Mapped[dict | None] = mapped_column(JSONB, nullable=True)      # NCC AI trích: ten, ma_so_thue, email…
    san_pham: Mapped[list | None] = mapped_column(JSONB, nullable=True)    # dòng sản phẩm AI trích
    dinh_kem: Mapped[list | None] = mapped_column(JSONB, nullable=True)    # [{ten_file, content_type, kich_thuoc, ref, doc_duoc}]
    nguon_doc: Mapped[str | None] = mapped_column(String(40), nullable=True)
    noi_dung: Mapped[str | None] = mapped_column(Text, nullable=True)         # thân thư (mig 132) — để 🔁 AI đọc lại
    loai: Mapped[str | None] = mapped_column(String(12), default="BAO_GIA")   # mig 133: BAO_GIA | SPEC (datasheet / catalogue)
    trang_thai: Mapped[str] = mapped_column(String(16), default="CHO_XAC_NHAN")   # CHO_XAC_NHAN | DA_XAC_NHAN | BO_QUA
    ket_qua: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    xac_nhan_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    nguoi_xac_nhan: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class NhacSaoKeThang(Base):
    """mig 146: đã nhắc nhóm Duyệt chi NH tải sao kê tháng nào (khóa = tháng, không nhắc trùng)."""
    __tablename__ = "nhac_sao_ke_thang"
    thang: Mapped[str] = mapped_column(String(7), primary_key=True)      # YYYY-MM (tháng cần sao kê)
    gui_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ket_qua: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class CauHinhQuetMail(Base):
    """📬 Cấu hình TỰ QUÉT THƯ HÀNG TUẦN (mig 134) — một dòng id=1."""
    __tablename__ = "cau_hinh_quet_mail"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    bat: Mapped[bool] = mapped_column(Boolean, default=True)
    thu: Mapped[int] = mapped_column(Integer, default=0)        # 0 = Thứ Hai … 6 = Chủ Nhật
    gio: Mapped[int] = mapped_column(Integer, default=6)        # giờ Việt Nam
    so_ngay: Mapped[int] = mapped_column(Integer, default=8)    # quét N ngày gần nhất
    cap_nhat: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class LichQuetMail(Base):
    """📬 Nhật ký các lần tự quét thư (mig 134)."""
    __tablename__ = "lich_quet_mail"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nguon: Mapped[str] = mapped_column(String(10), default="LICH")       # LICH | TAY
    bat_dau: Mapped[datetime] = mapped_column(DateTime)
    ket_thuc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(12), default="DANG_CHAY")   # DANG_CHAY | XONG | LOI
    ket_qua: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    nguoi_dung_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class ViecNen(Base):
    """⏳ Việc chạy NỀN (mig 135): AI đọc file dự toán… — trả lời ngay, xử lý luồng riêng, lưu tiến độ / kết quả."""
    __tablename__ = "viec_nen"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    loai: Mapped[str] = mapped_column(String(30))
    doi_tuong_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ten_file: Mapped[str | None] = mapped_column(String(255), nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(12), default="DANG_CHAY")   # DANG_CHAY | XONG | LOI
    bat_dau: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ket_thuc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ket_qua: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    nguoi_dung_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class DinhMucTieuHao(Base):
    __tablename__ = "dinh_muc_tieu_hao"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tai_san_id: Mapped[int] = mapped_column(ForeignKey("tai_san_cho_thue.id", ondelete="CASCADE"))
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    dinh_muc_thang: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(String(200), nullable=True)


class TieuHaoThucTe(Base):
    __tablename__ = "tieu_hao_thuc_te"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tai_san_id: Mapped[int] = mapped_column(ForeignKey("tai_san_cho_thue.id", ondelete="CASCADE"))
    hang_hoa_id: Mapped[int] = mapped_column(ForeignKey("hang_hoa.id"))
    thang: Mapped[str] = mapped_column(String(7))
    so_luong: Mapped[Decimal] = mapped_column(Numeric(15, 3), default=0)
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ngay_ghi: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    nguon: Mapped[str] = mapped_column(String(16), default="THU_CONG")
    da_ghi_chi_phi: Mapped[bool] = mapped_column(Boolean, default=False)
    ghi_chu: Mapped[str | None] = mapped_column(String(200), nullable=True)


class DichVuKT(Base):
    __tablename__ = "dich_vu_kt"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)
    loai_dv: Mapped[str] = mapped_column(String(30))
    chi_tiet_dv: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ten: Mapped[str | None] = mapped_column(String(200), nullable=True)
    khach_hang_id: Mapped[int | None] = mapped_column(ForeignKey("khach_hang.id"), nullable=True)
    du_an_id: Mapped[int | None] = mapped_column(ForeignKey("du_an.id"), nullable=True)
    khach_ten: Mapped[str | None] = mapped_column(String(150), nullable=True)
    cong_ty: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dien_thoai: Mapped[str | None] = mapped_column(String(40), nullable=True)
    email: Mapped[str | None] = mapped_column(String(150), nullable=True)
    dia_diem: Mapped[str | None] = mapped_column(String(200), nullable=True)
    thiet_bi: Mapped[str | None] = mapped_column(String(200), nullable=True)
    nguoi_phu_trach: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ngay_hen: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_bat_dau: Mapped[date | None] = mapped_column(Date, nullable=True)
    ngay_ket_thuc: Mapped[date | None] = mapped_column(Date, nullable=True)
    gia_tri: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    trang_thai: Mapped[str] = mapped_column(String(20), default="KHAO_SAT")
    du_lieu_ky_thuat: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    bao_cao: Mapped[str | None] = mapped_column(Text, nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DichVuKtTaiLieu(Base):
    __tablename__ = "dich_vu_kt_tai_lieu"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    loai_dv: Mapped[str | None] = mapped_column(String(30), nullable=True)
    nhom: Mapped[str | None] = mapped_column(String(20), nullable=True)   # NUOC_CAP_SS | NUOC_THAI | KHI_THAI (mig 72)
    ten: Mapped[str] = mapped_column(String(255))
    duong_dan: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    kich_thuoc: Mapped[int] = mapped_column(BigInteger, default=0)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_tao: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SaoKeBank(Base):
    __tablename__ = "sao_ke_bank"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ten_file: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ngan_hang: Mapped[str | None] = mapped_column(String(60), nullable=True)
    tu_ngay: Mapped[date | None] = mapped_column(Date, nullable=True)
    den_ngay: Mapped[date | None] = mapped_column(Date, nullable=True)
    so_dong: Mapped[int] = mapped_column(default=0)
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id"), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SaoKeDong(Base):
    __tablename__ = "sao_ke_dong"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    sao_ke_id: Mapped[int] = mapped_column(ForeignKey("sao_ke_bank.id", ondelete="CASCADE"))
    ngay: Mapped[date | None] = mapped_column(Date, nullable=True)
    dien_giai: Mapped[str | None] = mapped_column(String(400), nullable=True)
    tien_vao: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    tien_ra: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    so_du: Mapped[Decimal | None] = mapped_column(Numeric(18, 0), nullable=True)
    khop_loai: Mapped[str | None] = mapped_column(String(20), nullable=True)   # PHIEU|THU_CN_BAN|LENH_CHI|BANK_REC|DA_CHI_SK|GHI_THU_SK
    khop_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    khop_mo_ta: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(String(300), nullable=True)


class SaoKeKhop(Base):
    """mig 148: kế toán GẮN TAY một dòng sao kê với NHIỀU khoản app (hoặc ngược lại) — giữ qua các lần đối soát."""
    __tablename__ = "sao_ke_khop"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dong_id: Mapped[int] = mapped_column(ForeignKey("sao_ke_dong.id", ondelete="CASCADE"))
    loai: Mapped[str] = mapped_column(String(20))            # LENH_CHI | THU_CN_BAN | CN_HOAN_THANH | TAM_UNG_THU
    khoan_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    so_tien: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(String(300), nullable=True)
    nguoi_dung_id: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id"), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now(), nullable=True)


def _gio_vn():
    """Giờ Việt Nam (naive) — nhập muộn để tránh vòng import với nhac_viec_service."""
    from .nhac_viec_service import gio_hien_tai
    return gio_hien_tai()


class DuToanBan(Base):
    """Dự toán hàng bán — nơi MÃ HÀNG BÁN được tạo đầu tiên (mig 114)."""
    __tablename__ = "du_toan_ban"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str] = mapped_column(String(60))
    khach_hang: Mapped[str | None] = mapped_column(String(200), nullable=True)
    mo_ta: Mapped[str | None] = mapped_column(Text, nullable=True)
    ngay: Mapped[date | None] = mapped_column(Date, nullable=True)
    nguoi_tao: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # mig 161 (29/10/2026): giờ tạo · giờ sửa gần nhất (máy tự ghi ở before_flush cuối file) — Bảng lưu dự toán xếp theo đây
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=lambda: _gio_vn())
    cap_nhat_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=lambda: _gio_vn())
    gia_uoc: Mapped[bool] = mapped_column(Boolean, default=False)   # mig 162: giá vốn ƯỚC (tạo ngược từ báo giá) chưa rà


class DuToanBanMuc(Base):
    __tablename__ = "du_toan_ban_muc"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    du_toan_id: Mapped[int] = mapped_column(ForeignKey("du_toan_ban.id", ondelete="CASCADE"))
    ten: Mapped[str] = mapped_column(String(250))
    quy_cach: Mapped[str | None] = mapped_column(Text, nullable=True)
    don_vi: Mapped[str | None] = mapped_column(String(40), nullable=True)
    so_luong: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    don_gia: Mapped[Decimal] = mapped_column(Numeric(18, 0), default=0)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    hang_hoa_id: Mapped[int | None] = mapped_column(ForeignKey("hang_hoa.id", ondelete="SET NULL"), nullable=True)        # mig 117
    yeu_cau_mua_id: Mapped[int | None] = mapped_column(ForeignKey("yeu_cau_mua.id", ondelete="SET NULL"), nullable=True)  # mig 117
    # mig 139: theo form Sản phẩm NCC — NCC · mã SP · spec · nhà sản xuất · liên kết dòng danh mục
    nha_cung_cap_id: Mapped[int | None] = mapped_column(ForeignKey("nha_cung_cap.id", ondelete="SET NULL"), nullable=True)
    ncc_ten: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ma_sp: Mapped[str | None] = mapped_column(String(60), nullable=True)
    spec: Mapped[str | None] = mapped_column(Text, nullable=True)
    nha_san_xuat: Mapped[str | None] = mapped_column(String(150), nullable=True)
    san_pham_ncc_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # mig 147: bỏ bước đề xuất mua — dòng khóa theo PO đã lập thẳng từ dự toán
    don_mua_id: Mapped[int | None] = mapped_column(ForeignKey("don_mua.id", ondelete="SET NULL"), nullable=True)


# ---------- TRAINING (mục Nội bộ) — bài huấn luyện / thi + điểm thi từng nhân viên (mig 149) ----------
class TrnBai(Base):
    """Một bài huấn luyện hoặc bài thi: file (HTML tương tác tự chấm điểm, PDF, Office, video…) lưu ở kho lưu trữ chung."""
    __tablename__ = "trn_bai"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tieu_de: Mapped[str] = mapped_column(String(250))
    loai: Mapped[str] = mapped_column(String(16), default="HUAN_LUYEN")        # HUAN_LUYEN | THI | HUAN_LUYEN_THI
    mo_ta: Mapped[str | None] = mapped_column(Text, nullable=True)
    ten_file: Mapped[str | None] = mapped_column(String(250), nullable=True)
    loai_tep: Mapped[str | None] = mapped_column(String(10), nullable=True)    # html | pdf | hinh | video | khac
    noi_dung_loai: Mapped[str | None] = mapped_column(String(120), nullable=True)
    duong_dan: Mapped[str | None] = mapped_column(Text, nullable=True)
    kich_thuoc: Mapped[int] = mapped_column(BigInteger, default=0)
    phien_ban: Mapped[int] = mapped_column(Integer, default=1)
    hien: Mapped[bool] = mapped_column(Boolean, default=True)
    diem_dat: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    nguoi_tao: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cap_nhat_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # mig 150: bài BẮT BUỘC + hạn + nhắc
    bat_buoc: Mapped[bool] = mapped_column(Boolean, default=False)
    han_hoan_thanh: Mapped[date | None] = mapped_column(Date, nullable=True)
    vai_tro_ap_dung: Mapped[str | None] = mapped_column(Text, nullable=True)       # mã vai trò cách nhau dấu phẩy; trống = tất cả
    nhac_tu_dong: Mapped[bool] = mapped_column(Boolean, default=True)
    nhan_vien_ap_dung: Mapped[str | None] = mapped_column(Text, nullable=True)     # mig 152: id nhân viên cách nhau dấu phẩy


class TrnNhac(Base):
    """mig 150: nhật ký một lần NHẮC thi của một nhân viên ở một bài."""
    __tablename__ = "trn_nhac"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bai_id: Mapped[int] = mapped_column(ForeignKey("trn_bai.id", ondelete="CASCADE"))
    nhan_vien_id: Mapped[int] = mapped_column(ForeignKey("nhan_vien.id", ondelete="CASCADE"))
    nguon: Mapped[str] = mapped_column(String(10), default="TAY")           # TAY | TU_DONG
    ket_qua: Mapped[str] = mapped_column(String(10), default="OK")          # OK | LOI
    loi: Mapped[str | None] = mapped_column(Text, nullable=True)
    nguoi_gui: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TrnKetQua(Base):
    """Một LƯỢT THI của một người dùng ở một bài (điểm quy về %)."""
    __tablename__ = "trn_ket_qua"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bai_id: Mapped[int] = mapped_column(ForeignKey("trn_bai.id", ondelete="CASCADE"))
    nguoi_dung_id: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    nhan_vien_id: Mapped[int | None] = mapped_column(ForeignKey("nhan_vien.id", ondelete="SET NULL"), nullable=True)
    ten_nguoi_thi: Mapped[str | None] = mapped_column(String(150), nullable=True)
    ten_khai: Mapped[str | None] = mapped_column(String(150), nullable=True)
    ma_nv_khai: Mapped[str | None] = mapped_column(String(40), nullable=True)
    don_vi_khai: Mapped[str | None] = mapped_column(String(120), nullable=True)
    chuc_danh_khai: Mapped[str | None] = mapped_column(String(120), nullable=True)
    diem: Mapped[Decimal] = mapped_column(Numeric(6, 1))
    so_cau: Mapped[int | None] = mapped_column(Integer, nullable=True)
    so_dung: Mapped[int | None] = mapped_column(Integer, nullable=True)
    diem_dat: Mapped[Decimal | None] = mapped_column(Numeric(6, 1), nullable=True)
    dat: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    lan_thi: Mapped[int] = mapped_column(Integer, default=1)
    phien_ban: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thoi_gian_giay: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chi_tiet: Mapped[dict | list | None] = mapped_column(JSONB, nullable=True)
    nop_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

class SaoLuuLog(Base):
    """💾 mig 164 (31/10/2026): nhật ký sao lưu CSDL — file ZIP trên kho tệp (app/sao_luu_service.py)."""
    __tablename__ = "sao_luu_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ten_file: Mapped[str] = mapped_column(String(120))
    duong_dan: Mapped[str | None] = mapped_column(String(400), nullable=True)
    kich_thuoc: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    so_bang: Mapped[int | None] = mapped_column(Integer, nullable=True)
    so_dong: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    bat_dau: Mapped[datetime] = mapped_column(DateTime)
    ket_thuc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(16), default="DANG_CHAY")    # DANG_CHAY | THANH_CONG | LOI | DA_XOA
    nguon: Mapped[str] = mapped_column(String(16), default="TU_DONG")           # TU_DONG | TAY
    nguoi_dung_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    loi: Mapped[str | None] = mapped_column(Text, nullable=True)
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---------- 🕒 mig 161: dấu vết lần sửa gần nhất của Dự toán hàng bán (anh Hiếu 29/10/2026) ----------
from sqlalchemy import event as _sa_event
from sqlalchemy.orm import Session as _SaSession


@_sa_event.listens_for(_SaSession, "before_flush")
def _dtb_danh_dau_cap_nhat(session, _ctx, _instances):
    """Thêm / sửa / xóa dòng dự toán hoặc sửa tiêu đề → du_toan_ban.cap_nhat_luc = giờ VN, dù đi đường nào (API, nạp file,
    bổ sung từ PO, tạo ngược từ báo giá…). Chỉ đọc thì không ghi. Lỗi ở đây không được chặn flush."""
    ids = set()
    try:
        for o in list(session.new) + list(session.dirty) + list(session.deleted):
            if isinstance(o, DuToanBanMuc) and o.du_toan_id:
                ids.add(int(o.du_toan_id))
            elif (isinstance(o, DuToanBan) and o.id and o in session.dirty
                  and session.is_modified(o, include_collections=False)):
                ids.add(int(o.id))
        if not ids:
            return
        luc = _gio_vn()
        for i in ids:
            d = session.get(DuToanBan, i)
            if d is not None and d not in session.deleted:
                d.cap_nhat_luc = luc
    except Exception as e:                                                   # noqa: BLE001
        print(f"[DTB_CAP_NHAT] {type(e).__name__}: {e}")


# ---------- 🎙 mig 177: ghi âm cuộc họp → biên bản + phân tích + kế hoạch (anh Hiếu 04/12/2026) ----------
class HopCuocHop(Base):
    """Một cuộc họp dự án (app/routers/bien_ban_hop.py, trang /hop). Mã <mã dự án>-MOM-nnn."""
    __tablename__ = "hop_cuoc_hop"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma: Mapped[str] = mapped_column(String(80), unique=True)
    du_an_id: Mapped[int | None] = mapped_column(ForeignKey("du_an.id", ondelete="SET NULL"), nullable=True)
    ma_du_an: Mapped[str] = mapped_column(String(40))
    ten_du_an: Mapped[str | None] = mapped_column(String(200), nullable=True)
    so_thu_tu: Mapped[int] = mapped_column(Integer)
    tieu_de: Mapped[str | None] = mapped_column(String(250), nullable=True)
    ngay: Mapped[date | None] = mapped_column(Date, nullable=True)
    gio: Mapped[str | None] = mapped_column(String(5), nullable=True)
    dia_diem: Mapped[str | None] = mapped_column(String(250), nullable=True)
    chu_tri: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tp_khach_hang: Mapped[str | None] = mapped_column(Text, nullable=True)
    tp_svws: Mapped[str | None] = mapped_column(Text, nullable=True)
    ten_khach_hang: Mapped[str | None] = mapped_column(String(200), nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(20), default="DANG_GHI")
    noi_dung_sua: Mapped[str | None] = mapped_column(Text, nullable=True)
    phan_tich: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    loi_phan_tich: Mapped[str | None] = mapped_column(Text, nullable=True)
    drive_file_id: Mapped[str | None] = mapped_column(String(100), nullable=True)        # ☁ biên bản Google Docs
    drive_thu_muc_id: Mapped[str | None] = mapped_column(String(100), nullable=True)     # ☁ thư mục riêng cuộc họp
    drive_ghi_am_id: Mapped[str | None] = mapped_column(String(100), nullable=True)      # ☁ tệp ghi âm gộp (mp3)
    drive_ghi_am_doan: Mapped[int | None] = mapped_column(Integer, nullable=True)
    drive_loi: Mapped[str | None] = mapped_column(Text, nullable=True)
    drive_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tao_boi: Mapped[int | None] = mapped_column(ForeignKey("nguoi_dung.id", ondelete="SET NULL"), nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cap_nhat_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HopDoanGhi(Base):
    """Một đoạn ghi âm (~5 phút) của cuộc họp — tệp trên luu_tru + lời đã chép (stt_gateway)."""
    __tablename__ = "hop_doan_ghi"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cuoc_hop_id: Mapped[int] = mapped_column(ForeignKey("hop_cuoc_hop.id", ondelete="CASCADE"))
    thu_tu: Mapped[int] = mapped_column(Integer)
    tep: Mapped[str] = mapped_column(String(500))
    ten_tep: Mapped[str | None] = mapped_column(String(200), nullable=True)
    mime: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kich_thuoc: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    thoi_luong_giay: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trang_thai: Mapped[str] = mapped_column(String(12), default="CHO")
    van_ban: Mapped[str | None] = mapped_column(Text, nullable=True)
    loi: Mapped[str | None] = mapped_column(Text, nullable=True)
    so_lan_thu: Mapped[int] = mapped_column(Integer, default=0)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HopViec(Base):
    """Việc phát sinh từ cuộc họp (kế hoạch thực hiện của dự án)."""
    __tablename__ = "hop_viec"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ma_du_an: Mapped[str] = mapped_column(String(40))
    cuoc_hop_id: Mapped[int | None] = mapped_column(ForeignKey("hop_cuoc_hop.id", ondelete="SET NULL"), nullable=True)
    ma_bien_ban: Mapped[str | None] = mapped_column(String(80), nullable=True)
    noi_dung: Mapped[str] = mapped_column(Text)
    ben: Mapped[str] = mapped_column(String(20), default="SVWS")
    phu_trach: Mapped[str | None] = mapped_column(String(200), nullable=True)
    han: Mapped[date | None] = mapped_column(Date, nullable=True)
    uu_tien: Mapped[str] = mapped_column(String(12), default="Trung bình")
    trang_thai: Mapped[str] = mapped_column(String(20), default="Chưa làm")
    ghi_chu: Mapped[str | None] = mapped_column(Text, nullable=True)
    can_cu: Mapped[str | None] = mapped_column(Text, nullable=True)
    tao_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cap_nhat_luc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
