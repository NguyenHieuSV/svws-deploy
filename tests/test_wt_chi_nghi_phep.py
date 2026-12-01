"""
⏱ Từ 01/12/2026 (anh Hiếu): nhân viên chỉ tự đăng ký NGHỈ PHÉP ở Working time của app chính.
Tăng ca + giờ vào / ra ghi tự động từ app chấm công ảnh (/cham-cong) → nhân viên không tự đăng ký / sửa / hủy tăng ca,
không báo cáo lại tăng ca lấy từ ảnh. Nghỉ phép vẫn đăng ký / hủy như cũ.
"""
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import tests.conftest  # noqa: F401  (JSONB → SQLite)
from app import models as m
from app.routers import nhan_su as ns
from app.schemas import DangKyOtVao
BaoCaoOtVao = ns.BaoCaoOtVao


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setattr(ns, "ghi_audit", lambda *a, **k: None)
    eng = create_engine("sqlite://")
    for t in (m.VaiTro, m.NguoiDung, m.NhanVien, m.NgayNghiOt, m.AuditLog):
        t.__table__.create(eng)
    s = sessionmaker(eng)()
    n = {}

    @event.listens_for(s, "before_flush")
    def _ids(sess, _c, _i):
        for o in sess.new:
            if getattr(o, "id", None) is None:
                n[type(o)] = n.get(type(o), 0) + 1
                o.id = n[type(o)]
    s.add(m.VaiTro(ma="NV_DA", ten="NV")); s.flush()
    s.add(m.NguoiDung(email="an@x.vn", mat_khau_hash="x", vai_tro_id=1, trang_thai="HOAT_DONG")); s.flush()
    s.add(m.NhanVien(ma="NV01", ho_ten="An", trang_thai="DANG_LAM", nguoi_dung_id=1)); s.commit()
    return s


def test_nhan_vien_khong_tu_dang_ky_tang_ca(db):
    an = db.get(m.NguoiDung, 1)
    for body in (DangKyOtVao(ngay=date(2026, 12, 2), tu_gio=17, den_gio=19),
                 DangKyOtVao(ngay=date(2026, 12, 2), loai="OT_THUONG", so_gio=2)):
        with pytest.raises(HTTPException) as e:
            ns.dang_ky_ot(body, db, nd=an)
        assert e.value.status_code == 400 and "/cham-cong" in e.value.detail
    assert db.query(m.NgayNghiOt).count() == 0


def test_nghi_phep_van_dang_ky_va_huy_duoc(db, monkeypatch):
    an = db.get(m.NguoiDung, 1)
    r = ns.dang_ky_ot(DangKyOtVao(ngay=date(2026, 12, 2), den_ngay=date(2026, 12, 3), loai="NGHI_PHEP",
                                  ghi_chu="Về quê"), db, nd=an)
    assert len(r["phan"]) == 2
    p = db.query(m.NgayNghiOt).first()
    assert ns.huy_dang_ky_ot(p.id, db, nd=an) == {"da_huy": True}


def test_khong_sua_huy_bao_cao_tang_ca_tu_anh(db):
    an = db.get(m.NguoiDung, 1)
    db.add(m.NgayNghiOt(nhan_vien_id=1, ngay=date(2026, 12, 1), loai="OT_THUONG", so_gio=2, so_ngay=0,
                        ghi_chu="[Chấm công ảnh] #5 17:00–19:00", trang_thai="CHO_DUYET"))
    db.commit()
    ot = db.query(m.NgayNghiOt).one()
    with pytest.raises(HTTPException):                                # không tự hủy tăng ca do app ghi
        ns.huy_dang_ky_ot(ot.id, db, nd=an)
    with pytest.raises(HTTPException):                                # không tự sửa tăng ca
        ns.sua_dang_ky_cua_toi(ot.id, ns.WtSuaVao(so_gio=5), db, nd=an)
    ot.trang_thai = "DA_DUYET"; db.commit()
    with pytest.raises(HTTPException) as e:                           # giờ thực tế đã lấy từ ảnh
        ns.bao_cao_ot(ot.id, BaoCaoOtVao(tt_tu="17:00", tt_den="20:00", ket_qua_cv="x"), db, nd=an)
    assert "ảnh" in e.value.detail
    assert float(db.get(m.NgayNghiOt, ot.id).so_gio) == 2
