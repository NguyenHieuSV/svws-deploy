"""⚠ Tăng ca phải ĐĂNG KÝ (anh Hiếu 02/12/2026 17:47): «đăng ký» = khung giờ dự kiến khai lúc chụp bắt đầu.
Tăng ca chỉ tính phần TRONG khung; ngoài khung (chụp kết thúc trễ…) KHÔNG tính tăng ca — là giờ làm chính.
Phiên có phần ngoài khung → nhắn riêng NV yêu cầu báo cáo / giải trình, đánh dấu ⚠ ở app chấm công."""
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import cham_cong_anh_cong as cong
from app import models as m
from app.routers import cham_cong_anh as cc
from tests.test_cham_cong_anh import _bd, _kt, db, db_cong  # noqa: F401  (fixture dùng chung)


def test_phut_tinh_trong_va_ngoai_khung():
    D = lambda h, mi=0: datetime(2026, 12, 7, h, mi)                      # thứ 2
    P = lambda bd, kt, tu, den: SimpleNamespace(id=1, bat_dau_luc=bd, ket_thuc_luc=kt, gio_du_kien_tu=tu, gio_du_kien_den=den)
    # khai 08:00–19:00, làm 08:00–20:00 → OT 17–20 = 180': trong khung 120' tính; ngoài 60' = giờ làm chính
    p = P(D(8), D(20), "08:00", "19:00")
    assert cong.phut_khong_dk_phien(p, ()) == 60
    assert cong.phut_tang_ca_phien(p, ()) == {"OT_THUONG": 120}
    # khai đủ tới 20:00 → không bị trừ
    assert cong.phut_tang_ca_phien(P(D(8), D(20), "08:00", "20:00"), ()) == {"OT_THUONG": 180}
    # sáng sớm 06:00 chưa khai (khai từ 08:00) → 120' ngoài khung, không tính tăng ca
    assert cong.phut_tang_ca_phien(P(D(6), D(17), "08:00", "17:00"), ()) == {"OT_THUONG": 0}
    # ca đêm khai 22:00–06:00 (qua ngày) → làm 22:00–07:00: chỉ 06:00–07:00 ngoài khung
    q = P(datetime(2026, 12, 7, 22), datetime(2026, 12, 8, 7), "22:00", "06:00")
    assert cong.phut_khong_dk_phien(q, ()) == 60
    # phiên trước ngày hiệu lực → không áp dụng
    assert cong.phut_khong_dk_phien(P(datetime(2026, 12, 2, 8), datetime(2026, 12, 2, 20), "08:00", "17:00"), ()) == 0


def test_khong_dang_ky_tinh_nua_nhan_rieng_va_giai_trinh(db_cong, monkeypatch):
    db = db_cong
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    gui = []
    monkeypatch.setattr(cc, "_nhac_giai_trinh", lambda email, nd: gui.append((email, nd)) or {"da_gui": True})
    # thứ 2 07/12: khai 08:00–17:00 nhưng chụp kết thúc 19:00 → 2h ngoài khung: KHÔNG tăng ca (giờ làm chính)
    db.gio["t"] = datetime(2026, 12, 7, 8, 0, 0)
    r = _bd(db, 1, an)
    db.gio["t"] = datetime(2026, 12, 7, 19, 0, 0)
    k = _kt(db, r["id"], an)
    assert k["tang_ca"] == [] and k["ot_khong_dk_phut"] == 120
    assert db.query(m.NgayNghiOt).count() == 0                               # không có dòng tăng ca ở Working time
    cc_ = db.query(m.ChamCong).filter_by(ngay=date(2026, 12, 7)).one()       # giờ vào / ra vẫn ghi đủ (giờ làm chính)
    assert (cc_.gio_vao.strftime("%H:%M"), cc_.gio_ra.strftime("%H:%M")) == ("08:00", "19:00")
    assert len(gui) == 1 and gui[0][0] == an.email and "GIẢI TRÌNH" in gui[0][1] and "120 phút" in gui[0][1]
    assert "KHÔNG tính tăng ca" in gui[0][1]
    assert db.get(m.ChamCongAnh, r["id"]).nhac_giai_trinh_luc is not None
    # danh sách quản lý: đánh dấu cần giải trình
    ds = cc.danh_sach("2026-12-07", "2026-12-07", None, db, nd=ceo)
    assert ds["tong"][0]["ot_khong_dk_phien"] == 1 and ds["tong"][0]["chua_giai_trinh"] == 1
    # chỉ chính NV đó giải trình được; nội dung quá ngắn bị chặn
    with pytest.raises(HTTPException):
        cc.giai_trinh(r["id"], cc.GiaiTrinhVao(noi_dung="ok"), db, nd=an)
    with pytest.raises(HTTPException) as e:
        cc.giai_trinh(r["id"], cc.GiaiTrinhVao(noi_dung="Khách yêu cầu chạy thử thêm"), db, nd=ceo)
    assert e.value.status_code == 404
    g = cc.giai_trinh(r["id"], cc.GiaiTrinhVao(noi_dung="Khách yêu cầu chạy thử bơm thêm 2 tiếng"), db, nd=an)
    assert g["giai_trinh"].startswith("Khách yêu cầu") and g["tang_ca"] == []                # giải trình không đổi cách tính
    ds = cc.danh_sach("2026-12-07", "2026-12-07", None, db, nd=ceo)
    assert ds["tong"][0]["chua_giai_trinh"] == 0 and ds["phien"][0]["giai_trinh"]
    # khai đúng giờ (tới 19:00) → tính đủ, không nhắn
    db.gio["t"] = datetime(2026, 12, 8, 8, 0, 0)
    r2 = _bd(db, 2, an, gio_tu="08:00", gio_den="19:00")
    db.gio["t"] = datetime(2026, 12, 8, 19, 0, 0)
    k2 = _kt(db, r2["id"], an)
    assert k2["tang_ca"][0]["gio"] == 2.0 and k2["ot_khong_dk_phut"] == 0 and len(gui) == 1
    # Chủ nhật 13/12 khai 08:00–12:00, làm 08:00–14:00 → chỉ 4h đã đăng ký là tăng ca Chủ nhật
    db.gio["t"] = datetime(2026, 12, 13, 8, 0, 0)
    r3 = _bd(db, 1, an, gio_tu="08:00", gio_den="12:00")
    db.gio["t"] = datetime(2026, 12, 13, 14, 0, 0)
    k3 = _kt(db, r3["id"], an)
    assert k3["tang_ca"] == [{"loai": "OT_CUOI_TUAN", "ten": "Chủ nhật", "gio": 4.0}] and len(gui) == 2
    ot = db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 13)).one()
    assert float(ot.so_gio) == 4.0 and "⚠ thêm 2h ngoài giờ đăng ký — không tính tăng ca" in ot.ghi_chu


def test_tin_nhom_ghi_ro_phan_khong_dang_ky():
    t = cong.tin_tang_ca("An", [{"ngay": date(2026, 12, 7), "loai": "OT_THUONG", "gio": 1.0, "tu": "17:00",
                                 "den": "19:00", "cu": None, "khong_dk": 2.0}])
    assert "⚠ thêm 2h ngoài giờ đăng ký, không tính" in t
