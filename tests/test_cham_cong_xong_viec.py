"""✔ Xong việc (anh Hiếu 09/12/2026): NV chụp nhiều đoạn xong mà việc vẫn nằm trong «Việc của tôi» →
nút «Xong việc» / ô «việc đã xong hẳn» khi chụp kết thúc: tiến độ 100% + hoan_thanh_luc → ẩn khỏi danh sách;
việc người khác giao → nhắn người giao như báo cáo ngày đạt 100%."""
import asyncio
from datetime import datetime

import pytest
from fastapi import HTTPException

from app import models as m
from app import tien_do_service
from app.routers import cham_cong_anh as cc
from tests.test_cham_cong_anh import _bd, _kt, _up, db  # noqa: F401  (fixture dùng chung)


def _ds_viec(db, nd):
    return [v["id"] for v in cc.cua_toi(db, nd=nd)["viec"]]


def test_nut_xong_viec_an_khoi_danh_sach_va_bao_nguoi_giao(db, monkeypatch):
    an, binh = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 2)
    db.get(m.GiaoViec, 1).nguoi_giao = 3                                  # CEO giao việc 1
    db.commit()
    bao = []
    monkeypatch.setattr(tien_do_service, "thong_bao_hoan_thanh", lambda db_, g, nv, ngay: bao.append((g.id, nv.id)) or {})
    r = _bd(db, 1, an)
    with pytest.raises(HTTPException) as e:                                # đang làm dở → phải chụp kết thúc trước
        cc.xong_viec(1, None, db, nd=an)
    assert e.value.status_code == 409
    db.gio["t"] = datetime(2026, 11, 30, 11, 0, 0)
    _kt(db, r["id"], an)
    assert 1 in _ds_viec(db, an)                                           # chụp xong đoạn: việc vẫn còn (đúng ý)
    with pytest.raises(HTTPException) as e:                                # việc của người khác
        cc.xong_viec(1, None, db, nd=binh)
    assert e.value.status_code in (403, 404)
    kq = cc.xong_viec(1, None, db, nd=an)
    assert kq["da_xong"] and kq["moi"]
    g = db.get(m.GiaoViec, 1)
    assert float(g.tien_do) == 100 and g.hoan_thanh_luc is not None
    assert 1 not in _ds_viec(db, an) and 2 in _ds_viec(db, an)             # ẩn khỏi «Việc của tôi»
    assert bao == [(1, 1)]                                                 # nhắn người giao (CEO)
    assert cc.xong_viec(1, None, db, nd=an)["moi"] is False and len(bao) == 1   # bấm lại không nhắn trùng
    assert any(p["giao_viec_id"] == 1 for p in cc.cua_toi(db, nd=an)["gan_day"])  # lịch sử vẫn còn


def test_o_xong_han_khi_chup_ket_thuc(db, monkeypatch):
    an = db.get(m.NguoiDung, 1)
    bao = []
    monkeypatch.setattr(tien_do_service, "thong_bao_hoan_thanh", lambda *a: bao.append(1) or {})
    r = _bd(db, 2, an)                                                     # việc 2: không có người giao → không nhắn
    db.gio["t"] = datetime(2026, 11, 30, 10, 0, 0)
    k = asyncio.run(cc.ket_thuc(r["id"], anh=_up(), tuoi_anh="2", vi_do=None, kinh_do=None, sai_so=None, ghi_chu=None,
                                phan_tram="100", tu_danh_gia="Đã đi xong toàn bộ ống", xong_viec="1", db=db, nd=an))
    assert k["xong_viec"] is True and db.get(m.GiaoViec, 2).hoan_thanh_luc is not None
    assert 2 not in _ds_viec(db, an) and bao == []
    # không tích → việc vẫn còn
    r2 = _bd(db, 1, an)
    db.gio["t"] = datetime(2026, 11, 30, 11, 0, 0)
    assert _kt(db, r2["id"], an)["xong_viec"] is False and 1 in _ds_viec(db, an)
