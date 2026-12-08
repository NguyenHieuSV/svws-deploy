"""⏱ ĐĂNG KÝ TĂNG CA (anh Hiếu 02/12 + 08/12/2026): tăng ca CHỈ tính cho phiên «Đăng ký tăng ca» — nêu nội dung
công việc + ảnh bắt đầu + ảnh kết quả; không cần duyệt trước. Phiên thường làm ngoài giờ → giờ làm chính (không tăng
ca), nhắn riêng NV yêu cầu báo cáo / giải trình, đánh dấu ⚠. Áp dụng cả NV hành chính lẫn NV làm theo ca."""
import asyncio
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import cham_cong_anh_cong as cong
from app import models as m
from app.routers import cham_cong_anh as cc
from tests.test_cham_cong_anh import _bd, _kt, _up, db, db_cong  # noqa: F401  (fixture dùng chung)


def _tc(db, gv_id, nd, noi_dung="Chạy thử bơm định lượng sau giờ theo yêu cầu khách", gio_tu="17:00", gio_den="19:00"):
    """Đăng ký tăng ca = bắt đầu phiên với tang_ca=1 + nội dung + ảnh bắt đầu."""
    return asyncio.run(cc.bat_dau(giao_viec_id=gv_id, anh=_up(), tuoi_anh="3", vi_do=None, kinh_do=None, sai_so=None,
                                  ghi_chu=None, muc_tieu=None, gio_tu=gio_tu, gio_den=gio_den,
                                  tang_ca="1", noi_dung_tang_ca=noi_dung, db=db, nd=nd))


def test_chi_phien_dang_ky_tang_ca_moi_tinh():
    D = lambda h, mi=0: datetime(2026, 12, 14, h, mi)                     # thứ 2
    P = lambda bd, kt, tc=False: SimpleNamespace(id=1, bat_dau_luc=bd, ket_thuc_luc=kt, la_tang_ca=tc)
    # phiên thường 08:00–20:00 → 3h ngoài giờ nhưng KHÔNG đăng ký → không tính, 180' cần giải trình
    assert cong.phut_tang_ca_phien(P(D(8), D(20)), ()) == {"OT_THUONG": 0}
    assert cong.phut_khong_dk_phien(P(D(8), D(20)), ()) == 180
    # phiên đăng ký tăng ca 17:00–20:00 → 3h tăng ca, không cần giải trình
    assert cong.phut_tang_ca_phien(P(D(17), D(20), True), ()) == {"OT_THUONG": 180}
    assert cong.phut_khong_dk_phien(P(D(17), D(20), True), ()) == 0
    # đăng ký tăng ca nhưng làm trong giờ hành chính → không phải tăng ca
    assert cong.phut_tang_ca_phien(P(D(14), D(16), True), ()) == {}
    # phiên trước ngày hiệu lực → giữ cách tính cũ
    cu = P(datetime(2026, 12, 7, 8), datetime(2026, 12, 7, 20))
    assert cong.phut_tang_ca_phien(cu, ()) == {"OT_THUONG": 180} and cong.phut_khong_dk_phien(cu, ()) == 0


def test_dang_ky_tang_ca_bat_buoc_noi_dung(db_cong):
    db = db_cong
    an = db.get(m.NguoiDung, 1)
    db.gio["t"] = datetime(2026, 12, 14, 17, 0, 0)
    for rong in ("", "  ", "ngắn"):
        with pytest.raises(HTTPException) as e:
            _tc(db, 1, an, noi_dung=rong)
        assert e.value.status_code == 400 and "nội dung công việc" in e.value.detail
    r = _tc(db, 1, an)
    assert r["la_tang_ca"] is True and r["noi_dung_tang_ca"].startswith("Chạy thử bơm")
    assert db.get(m.ChamCongAnh, r["id"]).muc_tieu.startswith("Chạy thử bơm")     # nội dung = mục tiêu phiên


def test_luong_hanh_chinh_va_giai_trinh(db_cong, monkeypatch):
    db = db_cong
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    gui = []
    monkeypatch.setattr(cc, "_nhac_giai_trinh", lambda email, nd: gui.append((email, nd)) or {"da_gui": True})
    # thứ 2 14/12: phiên thường 08:00 → chụp kết thúc 19:00 (KHÔNG đăng ký) → không tăng ca, nhắn giải trình
    db.gio["t"] = datetime(2026, 12, 14, 8, 0, 0)
    r = _bd(db, 1, an)
    db.gio["t"] = datetime(2026, 12, 14, 19, 0, 0)
    k = _kt(db, r["id"], an)
    assert k["tang_ca"] == [] and k["ot_khong_dk_phut"] == 120 and db.query(m.NgayNghiOt).count() == 0
    c = db.query(m.ChamCong).filter_by(ngay=date(2026, 12, 14)).one()
    assert (c.gio_vao.strftime("%H:%M"), c.gio_ra.strftime("%H:%M")) == ("08:00", "19:00")       # giờ làm chính đủ
    assert len(gui) == 1 and "KHÔNG đăng ký tăng ca" in gui[0][1] and "Đăng ký tăng ca" in gui[0][1]
    # giải trình: chỉ chính NV; vẫn không tính tăng ca
    with pytest.raises(HTTPException):
        cc.giai_trinh(r["id"], cc.GiaiTrinhVao(noi_dung="ok"), db, nd=an)
    with pytest.raises(HTTPException) as e:
        cc.giai_trinh(r["id"], cc.GiaiTrinhVao(noi_dung="Khách yêu cầu chạy thử thêm"), db, nd=ceo)
    assert e.value.status_code == 404
    g = cc.giai_trinh(r["id"], cc.GiaiTrinhVao(noi_dung="Quên đăng ký, khách yêu cầu chạy thử thêm"), db, nd=an)
    assert g["giai_trinh"] and g["tang_ca"] == []
    # thứ 3 15/12: giờ chính 08:00–17:00, rồi ĐĂNG KÝ TĂNG CA 17:05–19:05 → 2h tăng ca chờ duyệt, không nhắn
    db.gio["t"] = datetime(2026, 12, 15, 8, 0, 0)
    r1 = _bd(db, 1, an)
    db.gio["t"] = datetime(2026, 12, 15, 17, 0, 0)
    _kt(db, r1["id"], an)
    db.gio["t"] = datetime(2026, 12, 15, 17, 5, 0)
    r2 = _tc(db, 2, an)
    db.gio["t"] = datetime(2026, 12, 15, 19, 5, 0)
    k2 = _kt(db, r2["id"], an)
    assert k2["tang_ca"] == [{"loai": "OT_THUONG", "ten": "ngoài giờ", "gio": 2.0}] and k2["ot_khong_dk_phut"] == 0
    ot = db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 15)).one()
    assert float(ot.so_gio) == 2.0 and ot.trang_thai == "CHO_DUYET" and len(gui) == 1
    # Chủ nhật 20/12: có đăng ký tăng ca → cả phiên tăng ca Chủ nhật
    db.gio["t"] = datetime(2026, 12, 20, 8, 0, 0)
    r3 = _tc(db, 1, an, gio_tu="08:00", gio_den="12:00")
    db.gio["t"] = datetime(2026, 12, 20, 12, 0, 0)
    assert _kt(db, r3["id"], an)["tang_ca"] == [{"loai": "OT_CUOI_TUAN", "ten": "Chủ nhật", "gio": 4.0}]
    # danh sách quản lý: đánh dấu, đếm chưa giải trình
    ds = cc.danh_sach("2026-12-14", "2026-12-20", None, db, nd=ceo)
    assert ds["tong"][0]["ot_khong_dk_phien"] == 1 and ds["tong"][0]["chua_giai_trinh"] == 0
    assert any(p["la_tang_ca"] and p["noi_dung_tang_ca"] for p in ds["phien"])


def test_lam_theo_ca_cung_phai_dang_ky(db_cong, monkeypatch):
    """NV làm theo ca: phần vượt 8h/ngày chỉ là tăng ca khi nằm trong phiên đăng ký tăng ca."""
    db = db_cong
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    monkeypatch.setattr(cc, "_nhac_giai_trinh", lambda email, nd: {"da_gui": True})
    cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=True), db, nd=ceo)
    # thứ 2 14/12: ca 06:00–14:00 (8h) rồi đăng ký tăng ca 14:00–15:30 → 1.5h
    db.gio["t"] = datetime(2026, 12, 14, 6, 0, 0)
    r = _bd(db, 1, an, gio_tu="06:00", gio_den="14:00")
    db.gio["t"] = datetime(2026, 12, 14, 14, 0, 0)
    _kt(db, r["id"], an)
    r2 = _tc(db, 2, an, gio_tu="14:00", gio_den="15:30")
    db.gio["t"] = datetime(2026, 12, 14, 15, 30, 0)
    k = _kt(db, r2["id"], an)
    assert k["tang_ca"] == [{"loai": "OT_THUONG", "ten": "ngoài giờ", "gio": 1.5}]
    # thứ 3 15/12: ca thường 06:00–15:30 (9.5h) KHÔNG đăng ký → không tăng ca, 90' cần giải trình
    db.gio["t"] = datetime(2026, 12, 15, 6, 0, 0)
    r3 = _bd(db, 1, an, gio_tu="06:00", gio_den="14:00")
    db.gio["t"] = datetime(2026, 12, 15, 15, 30, 0)
    k3 = _kt(db, r3["id"], an)
    assert k3["tang_ca"] == [] and k3["ot_khong_dk_phut"] == 90


def test_tin_giai_trinh_va_tin_nhom():
    r = SimpleNamespace(bat_dau_luc=datetime(2026, 12, 14, 8), ket_thuc_luc=datetime(2026, 12, 14, 19),
                        ten_cong_viec="Lắp bơm")
    t = cong.tin_giai_trinh("An", r, 120)
    assert "KHÔNG đăng ký tăng ca" in t and "120 phút" in t and "⏱ Đăng ký tăng ca" in t
    t2 = cong.tin_tang_ca("An", [{"ngay": date(2026, 12, 14), "loai": "OT_THUONG", "gio": 1.0, "tu": "17:00",
                                  "den": "19:00", "cu": None, "khong_dk": 2.0}])
    assert "⚠ thêm 2h ngoài giờ không đăng ký, không tính" in t2
