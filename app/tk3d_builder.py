"""🧊 Bộ lắp file «3D Design» phía máy chủ — dùng cho app Tạo 3D Design (/tao-3d, anh Hiếu 01/12/2026).

GÓI MẪU (.zip) đóng bằng tools/dong_goi_mau.py của engine kit (C:\\Claud\\SVWS-3D-Design-Kit):
    mau.json · template.html · src/NN_*.js · build/three.min.js · build/logo.b64
Gói mẫu KHÔNG nằm trong repo (repo công khai) — CEO tải lên qua app, lưu ở kho tệp (B2) như mọi tệp đính kèm.

Lắp file giống build.py của kit: template.html + three.js + logo + các module theo thứ tự tên, rồi GẮN THÊM một
module cuối «99 — dữ liệu khởi tạo» ghi giá trị form vào SCHEMA.def + STATE.p (nút «Trả về mặc định» trong tool
cũng về đúng số đã nhập). Chuỗi riêng của dự án mẫu (vd «BOX-PAK VSIP I») thay theo danh sách thay_chuoi của gói.

doc_schema() đọc bảng thông số SCHEMA trong 01_core.js KHÔNG cần Node: mỗi dòng SCHEMA là một object literal JS;
tùy chọn của ô chọn (o: () => …) giải được 3 dạng: mảng chuỗi, tên hằng mảng (STD_OPTS), […].concat(LIB.x.map(s => s.m))
và Object.keys(LIB.x). Dạng khác → ô nhập tự do (tool tự kiểm khi mở).
"""
from __future__ import annotations

import datetime
import io
import json
import re
import zipfile

GIOI_HAN_GOI = 25 * 1024 * 1024          # gói mẫu ≤ 25 MB
_MODULE = re.compile(r"^(?:src/)?(\d\d_[A-Za-z0-9_\-]+\.js)$")


class LoiGoiMau(ValueError):
    pass


# ---------------------------------------------------------------- quét literal JS (đủ dùng cho SCHEMA / LIB)
def _bo_qua_chuoi(s: str, i: int) -> int:
    """i đứng ở dấu nháy mở → trả vị trí ngay sau dấu nháy đóng."""
    q = s[i]
    i += 1
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == q:
            return i + 1
        i += 1
    return i


def _bo_qua_chu_thich(s: str, i: int) -> int:
    """Nếu s[i:] mở đầu chú thích // hoặc /* … */ → vị trí sau chú thích; không thì trả i."""
    if s.startswith("//", i):
        j = s.find("\n", i)
        return len(s) if j < 0 else j + 1
    if s.startswith("/*", i):
        j = s.find("*/", i + 2)
        return len(s) if j < 0 else j + 2
    return i


def _bo_qua_trang(s: str, i: int, them: str = "") -> int:
    while i < len(s):
        if s[i] in " \t\r\n" + them:
            i += 1
            continue
        j = _bo_qua_chu_thich(s, i)
        if j == i:
            return i
        i = j
    return i


def _quet_gia_tri(s: str, i: int, dung: str = ",}") -> int:
    """Quét một biểu thức từ i tới dấu `dung` ở mức ngoài cùng (không nằm trong chuỗi / ngoặc / chú thích)."""
    sau = 0
    while i < len(s):
        c = s[i]
        if c in "'\"`":
            i = _bo_qua_chuoi(s, i)
            continue
        if c == "/":
            j = _bo_qua_chu_thich(s, i)
            if j != i:
                i = j
                continue
        if c in "([{":
            sau += 1
        elif c in ")]}":
            if sau == 0:
                return i
            sau -= 1
        elif c in dung and sau == 0:
            return i
        i += 1
    return i


def _giai_chuoi(raw: str) -> str:
    body = raw[1:-1]
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            n = body[i + 1]
            if n == "u" and re.match(r"[0-9a-fA-F]{4}", body[i + 2:i + 6]):
                out.append(chr(int(body[i + 2:i + 6], 16)))
                i += 6
                continue
            out.append({"n": "\n", "t": "\t", "r": "\r"}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


_SO = re.compile(r"^-?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$", re.I)


def gia_tri_literal(raw: str):
    """Literal JS → Python. Không phải literal đơn giản → {'expr': raw}."""
    r = raw.strip()
    if len(r) >= 2 and r[0] in "'\"" and r[-1] == r[0] and _bo_qua_chuoi(r, 0) == len(r):
        return _giai_chuoi(r)
    if len(r) >= 2 and r[0] == "`" and r[-1] == "`" and "${" not in r and _bo_qua_chuoi(r, 0) == len(r):
        return _giai_chuoi(r)
    if _SO.match(r):
        v = float(r)
        return int(v) if v.is_integer() and "e" not in r.lower() and "." not in r else v
    if r in ("true", "false"):
        return r == "true"
    if r in ("null", "undefined"):
        return None
    return {"expr": r}


def _bo_chu_thich_dau_cuoi(raw: str) -> str:
    """Bỏ chú thích // … ở cuối một biểu thức thô (chú thích giữa chuỗi đã được bỏ qua khi quét)."""
    r = raw.strip()
    i, n = 0, len(r)
    while i < n:
        c = r[i]
        if c in "'\"`":
            i = _bo_qua_chuoi(r, i)
            continue
        if r.startswith("//", i) or r.startswith("/*", i):
            j = _bo_qua_trang(r, i)
            if j >= n:
                return r[:i].strip()
            i = j
            continue
        i += 1
    return r


def doc_object(s: str, i: int = 0) -> tuple[dict, int]:
    """s[i] == '{' → (dict khoá → chuỗi biểu thức thô, vị trí sau '}')."""
    if s[i] != "{":
        raise ValueError("không phải object")
    i += 1
    kq: dict[str, str] = {}
    while i < len(s):
        i = _bo_qua_trang(s, i, ",")
        if i >= len(s) or s[i] == "}":
            return kq, i + 1
        if s[i] in "'\"":
            j = _bo_qua_chuoi(s, i)
            khoa = _giai_chuoi(s[i:j])
        else:
            m = re.match(r"[A-Za-z_$][\w$]*", s[i:])
            if not m:
                raise ValueError(f"khoá lạ ở …{s[i:i + 20]}")
            khoa, j = m.group(0), i + len(m.group(0))
        j = _bo_qua_trang(s, j)
        if j >= len(s) or s[j] != ":":            # khoá rút gọn { a, b }
            kq[khoa] = khoa
            i = j
            continue
        k = _quet_gia_tri(s, j + 1)
        kq[khoa] = _bo_chu_thich_dau_cuoi(s[j + 1:k])
        i = k
    return kq, i


def doc_mang(s: str, i: int) -> tuple[list[str], int]:
    """s[i] == '[' → (danh sách phần tử thô, vị trí sau ']')."""
    if s[i] != "[":
        raise ValueError("không phải mảng")
    i += 1
    pt: list[str] = []
    while i < len(s):
        i = _bo_qua_trang(s, i, ",")
        if i >= len(s) or s[i] == "]":
            return pt, i + 1
        k = _quet_gia_tri(s, i, ",]")
        pt.append(_bo_chu_thich_dau_cuoi(s[i:k]))
        i = k
    return pt, i


def _tim_mo(js: str, mau: str) -> int | None:
    m = re.search(mau, js)
    return None if not m else m.end() - 1


def _mang_chuoi(js: str, i: int) -> list[str] | None:
    pt, _ = doc_mang(js, i)
    vals = [gia_tri_literal(x) for x in pt]
    return vals if all(isinstance(v, str) for v in vals) else None


def _thu_vien(js: str, khoa: str) -> tuple[str, int] | None:
    """Vị trí `khoa: [` hoặc `khoa: {` trong khối const LIB = { … }."""
    i = _tim_mo(js, r"\bconst\s+LIB\s*=\s*\{")
    if i is None:
        return None
    lib, _ = doc_object(js, i)
    raw = lib.get(khoa)
    if raw is None:
        return None
    return raw, 0


def giai_tuy_chon(expr: str, js: str) -> list[str] | None:
    """Biểu thức o: () => … → danh sách lựa chọn (None nếu không giải được)."""
    e = expr.strip()
    m = re.match(r"^\(\s*\)\s*=>\s*([\s\S]+)$", e)
    if not m:
        return None
    e = m.group(1).strip()
    try:
        if e.startswith("["):
            pt, k = doc_mang(e, 0)
            dau = [gia_tri_literal(x) for x in pt]
            if not all(isinstance(v, str) for v in dau):
                return None
            con = e[k:].strip()
            if not con:
                return dau
            mc = re.match(r"^\.concat\(\s*([\s\S]+)\)$", con)
            if mc:
                sau = giai_tuy_chon("() => " + mc.group(1), js)
                return None if sau is None else dau + sau
            return None
        if re.match(r"^[A-Z_][A-Z0-9_]*$", e):                       # STD_OPTS
            i = _tim_mo(js, r"\bconst\s+" + e + r"\s*=\s*\[")
            return None if i is None else _mang_chuoi(js, i)
        mm = re.match(r"^LIB\.(\w+)\.map\(\s*\(?\s*(\w+)\s*\)?\s*=>\s*\2\.(\w+)\s*\)$", e)
        if mm:
            tv = _thu_vien(js, mm.group(1))
            if not tv or not tv[0].startswith("["):
                return None
            pt, _ = doc_mang(tv[0], 0)
            out = []
            for x in pt:
                if not x.startswith("{"):
                    return None
                ob, _ = doc_object(x, 0)
                v = gia_tri_literal(ob.get(mm.group(3), "undefined"))
                if not isinstance(v, str):
                    return None
                out.append(v)
            return out
        mk = re.match(r"^Object\.keys\(\s*LIB\.(\w+)\s*\)$", e)
        if mk:
            tv = _thu_vien(js, mk.group(1))
            if not tv or not tv[0].startswith("{"):
                return None
            ob, _ = doc_object(tv[0], 0)
            return list(ob.keys())
    except (ValueError, IndexError):
        return None
    return None


def _giai_bieu_thuc_lib(expr: str, js: str):
    """def: LIB.x[0].m → giá trị; không giải được → None (tool tự lấy mặc định của nó)."""
    m = re.match(r"^LIB\.(\w+)\[(\d+)\]\.(\w+)$", expr.strip())
    if not m:
        return None
    tv = _thu_vien(js, m.group(1))
    if not tv or not tv[0].startswith("["):
        return None
    pt, _ = doc_mang(tv[0], 0)
    i = int(m.group(2))
    if i >= len(pt) or not pt[i].startswith("{"):
        return None
    ob, _ = doc_object(pt[i], 0)
    v = gia_tri_literal(ob.get(m.group(3), "undefined"))
    return v if isinstance(v, (str, int, float)) else None


def doc_schema(core_js: str) -> list[dict]:
    """Bảng thông số SCHEMA của 01_core.js → [{g:…} | {k, t, vi, en, u, def, min, max, s, o?, tu_do?}]."""
    i = _tim_mo(core_js, r"\bconst\s+SCHEMA\s*=\s*\[")
    if i is None:
        raise LoiGoiMau("01_core.js không có «const SCHEMA = [» — gói mẫu không đúng chuẩn 3D Design.")
    pt, _ = doc_mang(core_js, i)
    out: list[dict] = []
    for raw in pt:
        if not raw.startswith("{"):
            continue
        try:
            ob, _ = doc_object(raw, 0)
        except ValueError:
            continue
        d: dict = {}
        for k, v in ob.items():
            if k == "o":
                continue
            val = gia_tri_literal(v)
            if isinstance(val, dict):            # hàm / biểu thức (vd show: p => …) → bỏ
                continue
            d[k] = val
        if "g" in d and "k" not in d:
            out.append({"g": d.get("g"), "gEn": d.get("gEn")})
            continue
        if "k" not in d:
            continue
        if "def" in ob and isinstance(gia_tri_literal(ob["def"]), dict):
            d["def"] = _giai_bieu_thuc_lib(ob["def"], core_js)
        if "o" in ob:
            opts = giai_tuy_chon(ob["o"], core_js)
            if opts is None:
                d["tu_do"] = True
            else:
                d["o"] = opts
        out.append(d)
    if not any("k" in x for x in out):
        raise LoiGoiMau("Không đọc được dòng thông số nào trong SCHEMA.")
    return out


# ---------------------------------------------------------------- gói mẫu
class GoiMau:
    def __init__(self, data: bytes):
        if len(data) > GIOI_HAN_GOI:
            raise LoiGoiMau("Gói mẫu quá lớn (> 25 MB).")
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise LoiGoiMau("File không phải .zip — đóng gói bằng tools/dong_goi_mau.py của engine kit.")
        ten = {n.replace("\\", "/"): n for n in z.namelist() if not n.endswith("/")}

        def doc(*cac_ten: str, bat_buoc: bool = True) -> str | None:
            for t in cac_ten:
                if t in ten:
                    return z.read(ten[t]).decode("utf-8-sig")
            if bat_buoc:
                raise LoiGoiMau(f"Gói mẫu thiếu {cac_ten[0]}.")
            return None

        self.meta = json.loads(doc("mau.json", bat_buoc=False) or "{}")
        self.template = doc("template.html", "src/template.html")
        self.three = doc("build/three.min.js", "three.min.js")
        self.logo = doc("build/logo.b64", "logo.b64").strip()
        self.modules: dict[str, str] = {}
        for t in sorted(ten):
            m = _MODULE.match(t)
            if m:
                self.modules[m.group(1)] = z.read(ten[t]).decode("utf-8-sig")
        self.modules = dict(sorted(self.modules.items()))
        core = next((v for k, v in self.modules.items() if k.startswith("01_")), None)
        if core is None:
            raise LoiGoiMau("Gói mẫu thiếu src/01_core.js.")
        for dau in ("/*THREE*/", "/*LOGO*/", "/*APP*/"):
            if dau not in self.template:
                raise LoiGoiMau(f"template.html thiếu chỗ chèn {dau}.")
        if not any(k.startswith("09_") for k in self.modules):
            raise LoiGoiMau("Gói mẫu thiếu src/09_app.js (khung app).")
        self.core = core
        self.schema = doc_schema(core)
        m = re.search(r"/\*[\s\*]*=*\s*\n\s*\*\s*([^\n]+)", core)
        self.tieu_de_nguon = (m.group(1).strip() if m else "")[:300]

    def mac_dinh(self) -> dict:
        return {s["k"]: s.get("def") for s in self.schema if "k" in s}

    def thay_chuoi(self) -> list[dict]:
        return [t for t in (self.meta.get("thay_chuoi") or []) if isinstance(t, dict) and t.get("cu")]


# ---------------------------------------------------------------- kiểm & chuẩn hoá giá trị form
def chuan_hoa_thong_so(schema: list[dict], vao: dict) -> tuple[dict, list[str]]:
    """Giá trị form (chuỗi/số) → giá trị đúng kiểu theo SCHEMA. Trả (p hợp lệ, danh sách cảnh báo)."""
    theo_khoa = {s["k"]: s for s in schema if "k" in s}
    p, cb = {}, []
    for k, v in (vao or {}).items():
        s = theo_khoa.get(k)
        if s is None:
            cb.append(f"Bỏ qua «{k}» — mẫu không có thông số này.")
            continue
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        t = s.get("t")
        nhan = s.get("vi") or k
        if t == "n":
            try:
                x = float(str(v).replace(",", ".")) if not isinstance(v, (int, float)) else float(v)
            except ValueError:
                cb.append(f"«{nhan}»: «{v}» không phải số — giữ mặc định.")
                continue
            lo, hi = s.get("min"), s.get("max")
            if isinstance(lo, (int, float)) and x < lo:
                cb.append(f"«{nhan}» = {x:g} nhỏ hơn giới hạn {lo:g} — lấy {lo:g}.")
                x = float(lo)
            if isinstance(hi, (int, float)) and x > hi:
                cb.append(f"«{nhan}» = {x:g} lớn hơn giới hạn {hi:g} — lấy {hi:g}.")
                x = float(hi)
            p[k] = int(x) if x.is_integer() else x
        elif t == "sel":
            v = str(v)
            if s.get("o") and v not in s["o"]:
                cb.append(f"«{nhan}»: «{v}» không có trong danh sách chọn — giữ mặc định.")
                continue
            p[k] = v
        elif isinstance(s.get("def"), bool):
            p[k] = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "co", "có", "on", "yes")
        else:
            p[k] = str(v).strip()[:500]
    return p, cb


_MA_TK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_.]{2,79}$")
_REV = re.compile(r"^[A-Z]{1,3}\d{0,2}$")


def kiem_ma_rev(ma: str, rev: str) -> None:
    if not _MA_TK.match(ma or ""):
        raise ValueError("Mã thiết kế chỉ gồm chữ không dấu, số, «-», «_», «.» (vd SVWS-DV-COH-110WW-0926).")
    if not _REV.match(rev or ""):
        raise ValueError("Rev là chữ in hoa (A, B, … hoặc A1).")


def ten_file(ma: str, rev: str, duoi: str = "html") -> str:
    return f"{ma}_Rev{rev}.{duoi}"


# ---------------------------------------------------------------- lắp file
def _js_an_toan(obj) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def module_khoi_tao(p: dict, edits: dict | None, nhan: dict) -> str:
    return (
        "\n/* =====================================================================\n"
        " * 99 — DỮ LIỆU KHỞI TẠO do app «Tạo 3D Design» (svws-app /tao-3d) ghi vào.\n"
        " * Giá trị form trở thành giá trị mặc định của bảng thông số (nút «Trả về mặc định» về đúng các số này).\n"
        " * ===================================================================== */\n"
        "(function () {\n"
        f"  var SEED = {_js_an_toan({'p': p, 'edits': edits or {}, 'nguon': nhan})};\n"
        "  try {\n"
        "    SCHEMA.forEach(function (s) { if (s.k && Object.prototype.hasOwnProperty.call(SEED.p, s.k)) s.def = SEED.p[s.k]; });\n"
        "    Object.keys(SEED.p).forEach(function (k) { STATE.p[k] = SEED.p[k]; });\n"
        "    Object.keys(SEED.edits).forEach(function (k) { STATE.edits[k] = SEED.edits[k]; });\n"
        "    window.SVWS_TAO_3D = SEED.nguon;\n"
        "  } catch (e) { if (window.console) console.error('[Tạo 3D Design] không nạp được dữ liệu khởi tạo', e); }\n"
        "})();\n"
    )


def dung_html(goi: GoiMau, p: dict, edits: dict | None = None, thay: dict[str, str] | None = None,
              nhan: dict | None = None) -> str:
    """Ghép file HTML offline. `p` đã qua chuan_hoa_thong_so; `thay` = {chuỗi cũ: chuỗi mới}."""
    cap = [(c, m) for c, m in (thay or {}).items() if c and m and c != m]
    cap.sort(key=lambda x: -len(x[0]))                       # chuỗi dài thay trước

    def _thay(s: str) -> str:
        for c, m in cap:
            s = s.replace(c, m)
        return s

    js = "\n".join(_thay(t) for t in goi.modules.values())
    js += module_khoi_tao(p, edits, nhan or {})
    t = _thay(goi.template)
    t = (t.replace("/*THREE*/", goi.three.replace("</script>", "<\\/script>"))
          .replace("/*LOGO*/", goi.logo)
          .replace("/*APP*/", js.replace("</script>", "<\\/script>")))
    luc = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=7)
    return t + (f"\n<!-- Lắp bởi svws-app /tao-3d · mẫu {goi.meta.get('ma', '?')} · "
                f"{luc:%d/%m/%Y %H:%M} (giờ VN) -->\n")


def json_du_an(goi: GoiMau, p_day_du: dict, edits: dict | None) -> str:
    """File JSON dự án đúng khuôn luuJSON() của tool → mở lại bằng nút «Mở JSON»."""
    return json.dumps({"app": "SVWS-3D-Design", "loai": goi.meta.get("ten") or goi.tieu_de_nguon,
                       "ver": "tao-3d (mẫu " + str(goi.meta.get("ma", "")) + ")",
                       "saved": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                       "p": p_day_du, "edits": edits or {}, "showPrice": True}, ensure_ascii=False, indent=1)
