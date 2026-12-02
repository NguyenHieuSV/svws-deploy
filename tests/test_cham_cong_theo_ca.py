"""👷 Nhân viên LÀM THEO CA (anh Hiếu 02/12/2026): tăng ca = phần vượt 8h/ngày, Chủ nhật / lễ như ngày thường."""
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import cham_cong_anh_cong as cong
from app import models as m
from app.routers import cham_cong_anh as cc
from tests.test_cham_cong_anh import _bd, _kt, db, db_cong  # noqa: F401  (fixture dùng chung)


def test_tang_ca_theo_ca_qua_8h_ngay():
    """NV làm theo ca: cộng phiên bắt đầu cùng ngày; phần vượt 8h là tăng ca; ca đêm tính cho ngày vào ca."""
    D = lambda d, h, mi=0: datetime(2026, 12, d, h, mi)
    P = lambda i, bd, kt: SimpleNamespace(id=i, bat_dau_luc=bd, ket_thuc_luc=kt)
    tc = cong.tang_ca_theo_ca([P(1, D(6, 6), D(6, 14)),                          # CN 8h đúng → không tăng ca
                               P(2, D(7, 6), D(7, 11)), P(3, D(7, 12), D(7, 16, 30)),   # 5h + 4.5h → vượt 1.5h
                               P(4, D(8, 22), D(9, 7)),                          # ca đêm 9h → vượt 1h, thuộc ngày 8
                               P(5, D(10, 8), None)])                            # đang làm → chưa tính
    assert set(tc) == {3, 4}
    assert round(tc[3][0]) == 90 and tc[3][1] == D(7, 15) and tc[3][2] == D(7, 16, 30)
    assert round(tc[4][0]) == 60 and tc[4][1] == D(9, 6)


def test_nhan_vien_lam_theo_ca_vao_app_chinh(db_cong):
    db = db_cong
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    with pytest.raises(HTTPException) as e:                                  # chỉ CEO / Admin bật được
        cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=True), db, nd=an)
    assert e.value.status_code == 403
    # Chủ nhật 06/12: ca 6:00–15:30 (9.5h). Chưa bật theo ca → cả 9.5h là tăng ca Chủ nhật
    db.gio["t"] = datetime(2026, 12, 6, 6, 0, 0)
    r = _bd(db, 1, an, gio_tu="06:00", gio_den="14:00")
    db.gio["t"] = datetime(2026, 12, 6, 15, 30, 0)
    _kt(db, r["id"], an)
    assert [(x.loai, float(x.so_gio)) for x in db.query(m.NgayNghiOt).all()] == [("OT_CUOI_TUAN", 9.5)]
    # bật làm theo ca → tính lại: Chủ nhật như ngày thường, chỉ phần vượt 8h = 1.5h tăng ca thường
    db.gio["t"] = datetime(2026, 12, 7, 9, 0, 0)
    kq = cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=True), db, nd=ceo)
    assert kq["lam_theo_ca"] is True and kq["tinh_lai_ngay"] == 1
    ot = db.query(m.NgayNghiOt).one()
    assert (ot.loai, float(ot.so_gio), ot.tt_tu, ot.tt_den, ot.trang_thai) == ("OT_THUONG", 1.5, "14:00", "15:30", "CHO_DUYET")
    assert next(x for x in cc.ds_nhan_vien(db, nd=ceo) if x["id"] == 1)["lam_theo_ca"] is True
    ds = cc.danh_sach("2026-12-06", "2026-12-06", None, db, nd=ceo)
    assert ds["phien"][0]["tang_ca"] == [{"loai": "OT_THUONG", "ten": "ngoài giờ", "gio": 1.5}]
    assert ds["tong"][0]["gio_tang_ca"] == 1.5 and ds["tong"][0]["lam_theo_ca"] is True
    # thứ 3 08/12: 7:00–12:00 rồi 13:00–16:00 = 8h → đủ công, KHÔNG tăng ca (dù ngoài khung 8–17 cũng không tính)
    for a, b in (((7, 0), (12, 0)), ((13, 0), (16, 0))):
        db.gio["t"] = datetime(2026, 12, 8, *a)
        r = _bd(db, 1, an)
        db.gio["t"] = datetime(2026, 12, 8, *b)
        _kt(db, r["id"], an)
    assert db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 8)).count() == 0
    # làm thêm 16:30–18:00 → 1.5h vượt 8h
    db.gio["t"] = datetime(2026, 12, 8, 16, 30, 0)
    r = _bd(db, 2, an)
    db.gio["t"] = datetime(2026, 12, 8, 18, 0, 0)
    k = _kt(db, r["id"], an)
    assert k["tang_ca"] == [{"loai": "OT_THUONG", "ten": "ngoài giờ", "gio": 1.5}]
    assert float(db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 8)).one().so_gio) == 1.5
    # tắt lại → về quy tắc thường: CN 06/12 → 9.5h tăng ca Chủ nhật
    cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=False), db, nd=ceo)
    assert float(db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 6), loai="OT_CUOI_TUAN").one().so_gio) == 9.5


def test_tin_tang_ca_ghi_ro_lam_theo_ca():
    t = cong.tin_tang_ca("Trầm Bê Tô", [{"ngay": date(2026, 12, 6), "loai": "OT_THUONG", "gio": 1.5, "tu": "14:00",
                                         "den": "15:30", "cu": None, "theo_ca": True}])
    assert "1.5h (làm theo ca, vượt 8h/ngày)" in t
