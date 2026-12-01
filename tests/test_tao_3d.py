"""
🧊 App «Tạo 3D Design» (mig 176): đọc SCHEMA không cần Node, chuẩn hoá thông số, lắp HTML + dữ liệu khởi tạo,
luồng tạo file → kho tệp + Google Drive (giả lập), AI đọc SOW (giả lập), chặn trùng Rev. SQLite, không gọi mạng.
"""
import asyncio
import io
import json
import zipfile

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app import models as m
from app import tk3d_builder as tb
from app.routers import tao_3d as t3

CORE = r"""/* =====================================================================
 * SVWS-DV-TST-100WW-1226 — Hệ thử · Nhà máy MẪU ABC
 * ===================================================================== */
'use strict';
const STD_OPTS = ['QCVN 40 cột A', 'QCVN 40 cột B']; // chú thích có dấu ' nháy
const LIB = {
  // bơm — comment chứa { ngoặc } và 'nháy'
  pump: [ { m: 'Bơm A (1,5 kW)', kW: 1.5 }, /* giữa */ { m: "Bơm B 2\" ren", kW: 2.2 } ],
  pipe: { 'uPVC PN10': { rho: 1.42 }, 'Inox 304': { rho: 7.93 } },
};
const SCHEMA = [
  { g: 'Dự án & hồ sơ', gEn: 'Project' },
  { k: 'ma', t: 'txt', vi: 'Mã thiết kế', en: 'Code', def: 'SVWS-DV-TST-100WW-1226' },
  { k: 'rev', t: 'txt', vi: 'Revision', def: 'A' },
  { k: 'duAn', t: 'txt', vi: 'Tên dự án', def: 'Hệ thử — Nhà máy MẪU ABC' },
  { k: 'khach', t: 'txt', vi: 'Chủ đầu tư', def: 'Công ty MẪU' },
  { g: 'Thông số', gEn: 'Data' },
  { k: 'Q', t: 'n', vi: 'Lưu lượng', u: 'm³/ngày', def: 100, min: 10, max: 500, s: 10 },
  { k: 'kPeak', t: 'n', vi: 'Hệ số', def: 1.5, min: 1, max: 4, s: 0.1, show: p => p.Q > 1 },
  { k: 'std', t: 'sel', vi: 'Quy chuẩn', def: 'QCVN 40 cột B', o: () => STD_OPTS },
  { k: 'n', t: 'sel', vi: 'Số bơm', def: '2', o: () => ['1', '2'] },
  { k: 'pump', t: 'sel', vi: 'Bơm', def: LIB.pump[0].m, o: () => ['Tự chọn'].concat(LIB.pump.map(x => x.m)) },
  { k: 'pipe', t: 'sel', vi: 'Ống', def: 'uPVC PN10', o: () => Object.keys(LIB.pipe) },
  { k: 'la', t: 'sel', vi: 'Lạ', def: 'x', o: () => lamGi() },
];
function defaults() { const p = {}; SCHEMA.forEach(s => { if (s.k) p[s.k] = s.def; }); return p; }
"""
APP = "const STATE = { p: defaults(), edits: { boq: {} } };\n"
TEMPLATE = "<html><head><script>/*THREE*/</script><script>window.SVWS_LOGO='data:image/jpeg;base64,/*LOGO*/';</script></head><body>Nhà máy MẪU ABC<script>/*APP*/</script></body></html>"


def _zip(meta=None, bo=()) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        files = {"mau.json": json.dumps(meta or {"ma": "TST", "ten": "Mẫu thử", "thay_chuoi": [
            {"cu": "Nhà máy MẪU ABC", "nhan": "Tên nhà máy"}]}, ensure_ascii=False),
            "template.html": TEMPLATE, "src/01_core.js": CORE, "src/09_app.js": APP,
            "build/three.min.js": "var THREE={};", "build/logo.b64": "QUJD\n"}
        for k, v in files.items():
            if k not in bo:
                z.writestr(k, v)
    return buf.getvalue()


# ---------------------------------------------------------------- bộ đọc SCHEMA
def test_doc_schema_giai_tuy_chon_va_chu_thich():
    sc = tb.doc_schema(CORE)
    k = {s["k"]: s for s in sc if "k" in s}
    assert [s["g"] for s in sc if "g" in s and "k" not in s] == ["Dự án & hồ sơ", "Thông số"]
    assert k["Q"] == {"k": "Q", "t": "n", "vi": "Lưu lượng", "u": "m³/ngày", "def": 100, "min": 10, "max": 500, "s": 10}
    assert "show" not in k["kPeak"] and k["kPeak"]["def"] == 1.5
    assert k["std"]["o"] == ["QCVN 40 cột A", "QCVN 40 cột B"]
    assert k["n"]["o"] == ["1", "2"]
    assert k["pump"]["o"] == ["Tự chọn", "Bơm A (1,5 kW)", 'Bơm B 2" ren']
    assert k["pump"]["def"] == "Bơm A (1,5 kW)"                     # def: LIB.pump[0].m
    assert k["pipe"]["o"] == ["uPVC PN10", "Inox 304"]
    assert k["la"].get("tu_do") is True and "o" not in k["la"]


def test_goi_mau_thieu_thanh_phan():
    with pytest.raises(tb.LoiGoiMau, match="01_core"):
        tb.GoiMau(_zip(bo=("src/01_core.js",)))
    with pytest.raises(tb.LoiGoiMau, match="three"):
        tb.GoiMau(_zip(bo=("build/three.min.js",)))
    with pytest.raises(tb.LoiGoiMau, match="zip"):
        tb.GoiMau(b"khong phai zip")


def test_chuan_hoa_thong_so():
    sc = tb.doc_schema(CORE)
    p, cb = tb.chuan_hoa_thong_so(sc, {"Q": "1.200,5".replace(".", ""), "kPeak": "9", "std": "QCVN 40 cột C",
                                       "n": "1", "khong_co": 1, "la": "tuỳ ý", "duAn": "  Dự án X ", "khach": ""})
    assert p == {"Q": 500, "kPeak": 4, "n": "1", "la": "tuỳ ý", "duAn": "Dự án X"}
    assert any("lớn hơn giới hạn 500" in c for c in cb) and any("cột C" in c for c in cb)
    assert any("khong_co" in c for c in cb)


def test_kiem_ma_rev():
    tb.kiem_ma_rev("SVWS-DV-COH-110WW-0926", "B")
    for ma, rev in (("x", "A"), ("SVWS DV", "A"), ("SVWS-DV-1", "b1x")):
        with pytest.raises(ValueError):
            tb.kiem_ma_rev(ma, rev)


def test_dung_html_gan_du_lieu_khoi_tao_va_thay_chuoi():
    g = tb.GoiMau(_zip())
    html = tb.dung_html(g, {"ma": "SVWS-DV-NEW-50WW-1226", "Q": 50, "duAn": "</script><b>"}, None,
                        {"Nhà máy MẪU ABC": "NHÀ MÁY XYZ"}, {"mau": "TST"})
    assert "/*APP*/" not in html and "/*THREE*/" not in html and "var THREE={};" in html and "base64,QUJD'" in html
    assert "NHÀ MÁY XYZ" in html and "Nhà máy MẪU ABC" not in html
    assert html.index("const SCHEMA") < html.index("DỮ LIỆU KHỞI TẠO") < html.rindex("</script>")
    assert "<\\/script><b>" in html                                   # chuỗi người nhập không phá thẻ script
    js = json.loads(tb.json_du_an(g, {**g.mac_dinh(), "Q": 50}, None))
    assert js["app"] == "SVWS-3D-Design" and js["p"]["Q"] == 50 and js["p"]["std"] == "QCVN 40 cột B"


def test_dung_html_chay_that_bang_node(tmp_path):
    """Có Node thì chạy thật: giá trị form thành STATE.p và SCHEMA.def."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("không có node")
    g = tb.GoiMau(_zip())
    html = tb.dung_html(g, {"ma": "SVWS-DV-NEW-50WW-1226", "Q": 50}, {"boq": {"A1": 1}}, {}, {"mau": "TST"})
    js = html.split("<script>")[-1].split("</script>")[0]
    f = tmp_path / "a.js"
    f.write_text("var window={};" + js + ";console.log(JSON.stringify([STATE.p.Q, STATE.p.ma, SCHEMA[6].def,"
                 " STATE.edits.boq.A1, window.SVWS_TAO_3D.mau]))", encoding="utf-8")
    out = subprocess.run([node, str(f)], capture_output=True, text=True, timeout=30)
    assert json.loads(out.stdout) == [50, "SVWS-DV-NEW-50WW-1226", 50, 1, "TST"], out.stderr


# ---------------------------------------------------------------- luồng tạo file (router)
@pytest.fixture()
def moi_truong(monkeypatch, tmp_path):
    monkeypatch.setattr(t3, "ghi_audit", lambda *a, **k: None)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    for k in ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    eng = create_engine("sqlite://")
    for t in (m.VaiTro, m.NguoiDung, m.Tk3dMau, m.Tk3dLanTao):
        t.__table__.create(eng)
    Phien = sessionmaker(eng, expire_on_commit=False)
    dem = {}

    @event.listens_for(Phien, "before_flush")
    def _ids(sess, _c, _i):
        for o in sess.new:
            if getattr(o, "id", None) is None:
                dem[type(o)] = dem.get(type(o), 0) + 1
                o.id = dem[type(o)]

    s = Phien()
    s.add(m.VaiTro(ma="CEO", ten="Giám đốc")); s.flush()
    s.add(m.NguoiDung(email="ceo@x.vn", mat_khau_hash="x", vai_tro_id=1, trang_thai="HOAT_DONG")); s.commit()
    monkeypatch.setattr(t3, "SessionLocal", Phien)

    # Google Drive giả lập
    drive = {"tep": {}, "thu_muc": {}}
    dg = t3.drive_gateway
    monkeypatch.setattr(dg, "thu_muc_3d", lambda: "ROOT")
    monkeypatch.setattr(dg, "co_khoa", lambda: True)
    monkeypatch.setattr(dg, "tim_hoac_tao_thu_muc", lambda ten, cha: drive["thu_muc"].setdefault((cha, ten), f"F{len(drive['thu_muc']) + 1}"))
    monkeypatch.setattr(dg, "tim_tep", lambda ten, cha: next((k for k, v in drive["tep"].items() if v["ten"] == ten and v["cha"] == cha), None))

    def _len(data, ten, cha, mime="", mo_ta=""):
        fid = f"T{len(drive['tep']) + 1}"
        drive["tep"][fid] = {"ten": ten, "cha": cha, "data": data, "mime": mime}
        return fid

    def _thay(fid, data, mime, mo_ta=""):
        drive["tep"][fid]["data"] = data
        drive["tep"][fid]["ghi_de"] = True
        return fid
    monkeypatch.setattr(dg, "tai_len", _len)
    monkeypatch.setattr(dg, "thay_noi_dung", _thay)

    # chạy nền → chạy luôn
    class _Th:
        def __init__(self, target, args, daemon):
            self.f, self.a = target, args

        def start(self):
            self.f(*self.a)
    monkeypatch.setattr(t3.threading, "Thread", _Th)
    return s, drive


def _up(data: bytes, ten: str) -> UploadFile:
    return UploadFile(file=io.BytesIO(data), filename=ten)


def _tai_mau(s):
    nd = s.get(m.NguoiDung, 1)
    return asyncio.run(t3.tai_mau(file=_up(_zip(), "TST.zip"), ma="", ten="", mo_ta="", nd=nd, db=s))


def test_tai_mau_va_tao_file_len_drive(moi_truong):
    s, drive = moi_truong
    nd = s.get(m.NguoiDung, 1)
    mau = _tai_mau(s)
    assert mau["ma"] == "TST" and mau["so_thong_so"] == 11 and mau["phien_ban"] == 1
    assert _tai_mau(s)["phien_ban"] == 2                                    # tải lại cùng mã = bản mới
    vao = {"ma": "SVWS-DV-ABC-80WW-1226", "rev": "a", "duAn": "XLNT 80", "khach": "Công ty ABC", "Q": "80"}
    kq = asyncio.run(t3.tao(mau_id=1, thong_so=json.dumps(vao), thay_chuoi=json.dumps({"Nhà máy MẪU ABC": "NHÀ MÁY ABC",
                                                                                         "lạ": "x"}),
                            dung_ai=False, ghi_de=False, sow=None, nd=nd, db=s))
    s.expire_all()
    lan = s.get(m.Tk3dLanTao, kq["id"])
    assert lan.trang_thai == "XONG", lan.loi
    assert lan.rev == "A" and lan.thay_chuoi == {"Nhà máy MẪU ABC": "NHÀ MÁY ABC"}
    ten = sorted(v["ten"] for v in drive["tep"].values())
    assert ten == ["SVWS-DV-ABC-80WW-1226_RevA.html", "SVWS-DV-ABC-80WW-1226_RevA.json"]
    assert all(v["cha"] == "F1" for v in drive["tep"].values()) and ("ROOT", "SVWS-DV-ABC-80WW-1226") in drive["thu_muc"]
    html = next(v["data"] for v in drive["tep"].values() if v["ten"].endswith(".html")).decode()
    assert '"Q": 80' in html and "NHÀ MÁY ABC" in html
    js = json.loads(next(v["data"] for v in drive["tep"].values() if v["ten"].endswith(".json")))
    assert js["p"]["Q"] == 80 and js["p"]["std"] == "QCVN 40 cột B" and js["p"]["ma"] == "SVWS-DV-ABC-80WW-1226"
    d = t3.xem_lan(lan.id, nd=nd, db=s)
    assert d["drive_html"].endswith("/view") and d["co_file"]

    # cùng Rev lần nữa, không chọn ghi đè → LỖI, không đụng file cũ
    kq2 = asyncio.run(t3.tao(mau_id=1, thong_so=json.dumps(vao), thay_chuoi="{}", dung_ai=False, ghi_de=False,
                             sow=None, nd=nd, db=s))
    s.expire_all()
    lan2 = s.get(m.Tk3dLanTao, kq2["id"])
    assert lan2.trang_thai == "LOI" and "đã có SVWS-DV-ABC-80WW-1226_RevA.html" in lan2.loi
    assert len(drive["tep"]) == 2

    # chọn ghi đè → thay nội dung, giữ id
    kq3 = asyncio.run(t3.tao(mau_id=1, thong_so=json.dumps(vao), thay_chuoi="{}", dung_ai=False, ghi_de=True,
                             sow=None, nd=nd, db=s))
    s.expire_all()
    assert s.get(m.Tk3dLanTao, kq3["id"]).trang_thai == "XONG" and len(drive["tep"]) == 2
    assert all(v.get("ghi_de") for v in drive["tep"].values())


def test_tao_kiem_dau_vao(moi_truong):
    s, _ = moi_truong
    nd = s.get(m.NguoiDung, 1)
    _tai_mau(s)
    with pytest.raises(HTTPException) as e:
        asyncio.run(t3.tao(mau_id=1, thong_so=json.dumps({"ma": "sai ma"}), thay_chuoi="{}", dung_ai=False,
                           ghi_de=False, sow=None, nd=nd, db=s))
    assert e.value.status_code == 400
    with pytest.raises(HTTPException, match="đính kèm"):
        asyncio.run(t3.tao(mau_id=1, thong_so=json.dumps({"ma": "SVWS-DV-A-1-1226"}), thay_chuoi="{}",
                           dung_ai=True, ghi_de=False, sow=None, nd=nd, db=s))


def test_ai_doc_sow_giu_o_nguoi_dung_nhap(moi_truong, monkeypatch):
    s, drive = moi_truong
    nd = s.get(m.NguoiDung, 1)
    _tai_mau(s)
    nhan = {}

    def _ai(sow, ten, mime, mau, nguoi_nhap):
        nhan["nguoi_nhap"] = dict(nguoi_nhap)
        return {"mau_phu_hop": False, "ly_do_mau": "SOW là khí thải", "p": {"std": "QCVN 40 cột A", "Q": 9999},
                "nguon": {"std": "mục 3.2"}, "tom_tat": "Tóm tắt", "mau_thuan": ["Lưu lượng lệch"],
                "gia_dinh": [], "cau_hoi": ["Đề nghị Quý Chủ đầu tư xác nhận lưu lượng."]}
    monkeypatch.setattr(t3, "ai_doc_sow", _ai)
    vao = {"ma": "SVWS-DV-ABC-80WW-1226", "rev": "B", "Q": 80}
    kq = asyncio.run(t3.tao(mau_id=1, thong_so=json.dumps(vao), thay_chuoi="{}", dung_ai=True, ghi_de=False,
                            sow=_up(b"%PDF-1.4 sow", "SOW.pdf"), nd=nd, db=s))
    s.expire_all()
    lan = s.get(m.Tk3dLanTao, kq["id"])
    assert lan.trang_thai == "XONG", lan.loi
    assert nhan["nguoi_nhap"]["Q"] == 80
    js = json.loads(next(v["data"] for v in drive["tep"].values() if v["ten"].endswith(".json")))
    assert js["p"]["Q"] == 80 and js["p"]["std"] == "QCVN 40 cột A"     # người nhập thắng; AI điền ô còn lại
    md = next(v["data"] for v in drive["tep"].values() if v["ten"].endswith("_Ghi_chu_AI.md")).decode()
    assert "CẢNH BÁO: mẫu có thể không phù hợp" in md and "mục 3.2" in md and "Đề nghị Quý Chủ đầu tư" in md
    assert lan.canh_bao[0].startswith("AI đánh giá mẫu có thể KHÔNG phù hợp")


def test_khong_co_drive_van_tao_file(moi_truong, monkeypatch):
    s, drive = moi_truong
    nd = s.get(m.NguoiDung, 1)
    monkeypatch.setattr(t3.drive_gateway, "thu_muc_3d", lambda: "")
    _tai_mau(s)
    kq = asyncio.run(t3.tao(mau_id=1, thong_so=json.dumps({"ma": "SVWS-DV-X-1-1226"}), thay_chuoi="{}",
                            dung_ai=False, ghi_de=False, sow=None, nd=nd, db=s))
    s.expire_all()
    lan = s.get(m.Tk3dLanTao, kq["id"])
    assert lan.trang_thai == "XONG" and lan.duong_dan_html and not drive["tep"]
    assert any("DRIVE_3D_DESIGN_FOLDER_ID" in c for c in lan.canh_bao)
