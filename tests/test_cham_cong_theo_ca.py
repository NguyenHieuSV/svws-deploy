"""👷 Nhân viên LÀM THEO CA (anh Hiếu 02/12/2026): tăng ca = phần vượt 8h/ngày, Chủ nhật / lễ như ngày thường."""
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import cham_cong_anh_cong as cong
from app import models as m
from app.routers import cham_cong_anh as cc
from tests.test_cham_cong_anh import _bd, _kt, db, db_cong  # noqa: F401  (fixture dùng chung)


@pytest.fixture(autouse=True)
def _tat_quy_tac_dang_ky(monkeypatch):
    """File này chỉ kiểm quy tắc LÀM THEO CA — tắt quy tắc «không đăng ký → 1/2» (có test riêng)."""
    monkeypatch.setattr(cong, "HIEU_LUC_DK", date(2099, 1, 1))


def test_tang_ca_theo_ca_qua_8h_ngay():
    """Thứ 2–7: cộng phiên bắt đầu cùng ngày, phần vượt 8h là tăng ca (ca đêm tính cho ngày vào ca).
    Chủ nhật / lễ: cả ca là tăng ca CN / lễ như mọi người."""
    D = lambda d, h, mi=0: datetime(2026, 12, d, h, mi)
    P = lambda i, bd, kt: SimpleNamespace(id=i, bat_dau_luc=bd, ket_thuc_luc=kt)
    tc = cong.tang_ca_theo_ca([P(1, D(6, 6), D(6, 10)),                          # CN 4h → cả 4h tăng ca CN
                               P(2, D(7, 6), D(7, 11)), P(3, D(7, 12), D(7, 16, 30)),   # T2 5h + 4.5h → vượt 1.5h
                               P(4, D(8, 22), D(9, 7)),                          # ca đêm 9h → vượt 1h, thuộc ngày 8
                               P(6, D(9, 8), D(9, 16)),                          # lễ (giả định 09/12) 8h → cả 8h lễ
                               P(7, D(10, 8), D(10, 16)),                        # T5 đúng 8h → không tăng ca
                               P(5, D(11, 8), None)],                            # đang làm → chưa tính
                              le={date(2026, 12, 9)})
    assert set(tc) == {1, 3, 4, 6}
    assert round(tc[1][0]) == 240 and tc[1][3] == "OT_CUOI_TUAN"
    assert round(tc[3][0]) == 90 and tc[3][1] == D(7, 15) and tc[3][2] == D(7, 16, 30) and tc[3][3] == "OT_THUONG"
    assert round(tc[4][0]) == 60 and tc[4][1] == D(9, 6) and tc[4][3] == "OT_THUONG"
    assert round(tc[6][0]) == 480 and tc[6][3] == "OT_LE"


def test_nhan_vien_lam_theo_ca_vao_app_chinh(db_cong):
    db = db_cong
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    with pytest.raises(HTTPException) as e:                                  # chỉ CEO / Admin bật được
        cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=True), db, nd=an)
    assert e.value.status_code == 403
    # thứ 2 07/12: ca 6:00–14:30 (8.5h). Chưa bật theo ca → ngoài khung 8–17: 6:00–8:00 = 2h tăng ca thường
    db.gio["t"] = datetime(2026, 12, 7, 6, 0, 0)
    r = _bd(db, 1, an, gio_tu="06:00", gio_den="14:00")
    db.gio["t"] = datetime(2026, 12, 7, 14, 30, 0)
    _kt(db, r["id"], an)
    assert [(x.loai, float(x.so_gio)) for x in db.query(m.NgayNghiOt).all()] == [("OT_THUONG", 2.0)]
    # Chủ nhật 06/12: 6:00–15:30 (9.5h) → cả ca tăng ca Chủ nhật
    db.gio["t"] = datetime(2026, 12, 6, 6, 0, 0)
    r = _bd(db, 2, an, tuoi="3")
    db.gio["t"] = datetime(2026, 12, 6, 15, 30, 0)
    _kt(db, r["id"], an)
    # bật làm theo ca → tính lại: thứ 2 chỉ phần vượt 8h = 0.5h; Chủ nhật GIỮ cả 9.5h tăng ca CN như mọi người
    db.gio["t"] = datetime(2026, 12, 8, 9, 0, 0)
    kq = cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=True), db, nd=ceo)
    assert kq["lam_theo_ca"] is True and kq["tinh_lai_ngay"] == 2
    t2 = db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 7)).one()
    assert (t2.loai, float(t2.so_gio), t2.tt_tu, t2.tt_den, t2.trang_thai) == ("OT_THUONG", 0.5, "14:00", "14:30", "CHO_DUYET")
    cn = db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 6)).one()
    assert (cn.loai, float(cn.so_gio)) == ("OT_CUOI_TUAN", 9.5)
    assert next(x for x in cc.ds_nhan_vien(db, nd=ceo) if x["id"] == 1)["lam_theo_ca"] is True
    ds = cc.danh_sach("2026-12-06", "2026-12-07", None, db, nd=ceo)
    assert {p["bat_dau_luc"][:10]: p["tang_ca"] for p in ds["phien"]} == {
        "2026-12-07": [{"loai": "OT_THUONG", "ten": "ngoài giờ", "gio": 0.5}],
        "2026-12-06": [{"loai": "OT_CUOI_TUAN", "ten": "Chủ nhật", "gio": 9.5}]}
    assert ds["tong"][0]["gio_tang_ca"] == 10.0 and ds["tong"][0]["lam_theo_ca"] is True
    # ngày lễ (thêm 10/12 là lễ): ca 8:00–12:00 → cả 4h tăng ca ngày lễ
    cc.them_ngay_le(cc.NgayLeVao(ngay=date(2026, 12, 10), ten="Lễ thử"), db, nd=ceo)
    db.gio["t"] = datetime(2026, 12, 10, 8, 0, 0)
    r = _bd(db, 1, an)
    db.gio["t"] = datetime(2026, 12, 10, 12, 0, 0)
    k = _kt(db, r["id"], an)
    assert k["tang_ca"] == [{"loai": "OT_LE", "ten": "ngày lễ", "gio": 4.0}]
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
    # tắt lại → về quy tắc thường: thứ 2 07/12 lại 2h ngoài giờ
    db.gio["t"] = datetime(2026, 12, 9, 9, 0, 0)
    cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=False), db, nd=ceo)
    assert float(db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 7)).one().so_gio) == 2.0


def test_tin_tang_ca_ghi_ro_lam_theo_ca():
    t = cong.tin_tang_ca("Trầm Bê Tô", [{"ngay": date(2026, 12, 6), "loai": "OT_THUONG", "gio": 1.5, "tu": "14:00",
                                         "den": "15:30", "cu": None, "theo_ca": True}])
    assert "1.5h (làm theo ca, vượt 8h/ngày)" in t
    t2 = cong.tin_tang_ca("Trầm Bê Tô", [{"ngay": date(2026, 12, 6), "loai": "OT_CUOI_TUAN", "gio": 9.5, "tu": "06:00",
                                          "den": "15:30", "cu": None, "theo_ca": True}])
    assert "9.5h (Chủ nhật)" in t2 and "theo ca" not in t2
