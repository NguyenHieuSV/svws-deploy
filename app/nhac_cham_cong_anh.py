"""⏰ Nhắc «CHƯA NHẬN ẢNH KẾT THÚC» (anh Hiếu 04/12/2026) — chạy trong scheduler (5 phút/lần).

Phiên chấm công ảnh còn mở (chưa có ảnh kết thúc) mà đã quá GIỜ DỰ KIẾN XONG (gio_du_kien_den nhân viên khai lúc
chụp bắt đầu; ca qua đêm → sang hôm sau; không khai → bắt đầu + 9h) thêm 30 phút → nhắn Google Chat RIÊNG cho chính
nhân viên đó (KHÔNG báo quản lý — anh Hiếu chốt). Mỗi phiên nhắn 1 lần (mốc bền cham_cong_anh.nhac_ket_thuc_luc).
Chỉ xét phiên bắt đầu trong 2 ngày gần đây để lần chạy đầu không nhắn dồn phiên cũ.
"""
from datetime import datetime, time, timedelta

from sqlalchemy.orm import Session

from .models import ChamCongAnh, NguoiDung, NhanVien

TRE_PHUT = 30            # quá giờ dự kiến xong bao nhiêu phút thì nhắc
MAC_DINH_GIO = 9         # không khai giờ dự kiến → coi như làm tối đa 9h
XET_NGAY = 2


def han_ket_thuc(r: ChamCongAnh) -> datetime:
    """Giờ dự kiến xong của phiên (khung đã khai lúc chụp bắt đầu)."""
    try:
        if r.gio_du_kien_den:
            den = datetime.combine(r.bat_dau_luc.date(), time.fromisoformat(r.gio_du_kien_den))
            if r.gio_du_kien_tu and r.gio_du_kien_den <= r.gio_du_kien_tu:
                den += timedelta(days=1)                     # ca qua đêm
            if den > r.bat_dau_luc:
                return den
    except ValueError:
        pass
    return r.bat_dau_luc + timedelta(hours=MAC_DINH_GIO)


def tin_nhac(ho_ten: str, r: ChamCongAnh, han: datetime) -> str:
    return "\n".join([
        f"⏰ *CHƯA NHẬN ẢNH KẾT THÚC — {ho_ten}*",
        f"• Việc: {r.ten_cong_viec[:150]}",
        f"• Bắt đầu {r.bat_dau_luc:%H:%M %d/%m} · dự kiến xong {han:%H:%M}",
        "• Hệ thống CHƯA nhận được ảnh kết thúc của việc này.",
        "• Đã chụp mà mất sóng: mở app Chấm công ở chỗ có sóng / bật wifi để ảnh tự gửi (ảnh chỉ giữ được 30 phút).",
        "• Chưa chụp: xong việc thì chụp ảnh KẾT THÚC ngay trong app.",
    ])


def nhac_chua_ket_thuc(db: Session, bay_gio: datetime, gui=None) -> dict:
    """Quét phiên mở quá hạn → nhắn riêng NV. `gui(email, noi_dung)` để test; mặc định gửi Google Chat cá nhân."""
    if gui is None:
        from .chat_gateway import dang_bat, lay_chat_provider
        if not dang_bat():
            return {"bo_qua": "chat_tat"}
        gui = lambda email, nd: lay_chat_provider().gui_ca_nhan(email, nd)  # noqa: E731
    rows = (db.query(ChamCongAnh, NhanVien, NguoiDung.email)
            .join(NhanVien, NhanVien.id == ChamCongAnh.nhan_vien_id)
            .outerjoin(NguoiDung, NguoiDung.id == NhanVien.nguoi_dung_id)
            .filter(ChamCongAnh.ket_thuc_luc.is_(None), ChamCongAnh.nhac_ket_thuc_luc.is_(None),
                    ChamCongAnh.bat_dau_luc >= bay_gio - timedelta(days=XET_NGAY))
            .all())
    da_gui, loi = [], []
    for r, nv, email in rows:
        han = han_ket_thuc(r)
        if bay_gio < han + timedelta(minutes=TRE_PHUT):
            continue
        email = (email or nv.email or "").strip()
        r.nhac_ket_thuc_luc = bay_gio.replace(microsecond=0)   # chốt mốc trước khi gửi → không nhắn trùng
        db.commit()
        if not email:
            loi.append({"phien": r.id, "loi": "khong_co_email"})
            continue
        try:
            gui(email, tin_nhac(nv.ho_ten, r, han))
            da_gui.append(r.id)
        except Exception as e:                                  # noqa: BLE001
            loi.append({"phien": r.id, "loi": f"{type(e).__name__}: {e}"[:200]})
    return {"da_gui": da_gui, "loi": loi}
