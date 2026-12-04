"""⏰ Nhắc «chưa nhận ảnh kết thúc» (anh Hiếu 04/12/2026): quá giờ dự kiến xong 30' → nhắn RIÊNG NV, 1 lần/phiên."""
from datetime import datetime

from app import models as m
from app.nhac_cham_cong_anh import han_ket_thuc, nhac_chua_ket_thuc
from tests.test_cham_cong_anh import _bd, _kt, db  # noqa: F401  (fixture dùng chung)


def test_han_ket_thuc_theo_khung_da_khai():
    P = lambda bd, tu, den: m.ChamCongAnh(bat_dau_luc=bd, gio_du_kien_tu=tu, gio_du_kien_den=den)
    assert han_ket_thuc(P(datetime(2026, 12, 7, 8), "08:00", "17:00")) == datetime(2026, 12, 7, 17)
    assert han_ket_thuc(P(datetime(2026, 12, 7, 22), "22:00", "06:00")) == datetime(2026, 12, 8, 6)   # ca qua đêm
    assert han_ket_thuc(P(datetime(2026, 12, 7, 8), None, None)) == datetime(2026, 12, 7, 17)          # không khai: +9h


def test_nhac_rieng_nhan_vien_mot_lan(db):
    an = db.get(m.NguoiDung, 1)
    db.gio["t"] = datetime(2026, 12, 7, 8, 0, 0)
    r = _bd(db, 1, an)                                                     # khai 08:00–17:00 (mặc định test)
    gui = []
    f = lambda email, nd: gui.append((email, nd))
    assert nhac_chua_ket_thuc(db, datetime(2026, 12, 7, 17, 20), gui=f)["da_gui"] == []        # chưa quá 30'
    kq = nhac_chua_ket_thuc(db, datetime(2026, 12, 7, 17, 31), gui=f)
    assert kq["da_gui"] == [r["id"]] and len(gui) == 1
    email, nd = gui[0]
    assert email == an.email and "CHƯA NHẬN ẢNH KẾT THÚC" in nd and "dự kiến xong 17:00" in nd
    assert db.get(m.ChamCongAnh, r["id"]).nhac_ket_thuc_luc is not None
    assert nhac_chua_ket_thuc(db, datetime(2026, 12, 7, 18, 30), gui=f)["da_gui"] == []        # không nhắn lại
    assert len(gui) == 1


def test_khong_nhac_phien_da_ket_thuc_hoac_qua_cu(db):
    an = db.get(m.NguoiDung, 1)
    db.gio["t"] = datetime(2026, 12, 7, 8, 0, 0)
    r = _bd(db, 1, an)
    db.gio["t"] = datetime(2026, 12, 7, 16, 0, 0)
    _kt(db, r["id"], an)
    gui = []
    assert nhac_chua_ket_thuc(db, datetime(2026, 12, 7, 18, 0), gui=lambda e, n: gui.append(e))["da_gui"] == []
    db.gio["t"] = datetime(2026, 12, 1, 8, 0, 0)
    _bd(db, 2, an)                                                         # phiên mở từ 6 ngày trước → bỏ qua
    assert nhac_chua_ket_thuc(db, datetime(2026, 12, 7, 18, 0), gui=lambda e, n: gui.append(e))["da_gui"] == []
    assert gui == []
