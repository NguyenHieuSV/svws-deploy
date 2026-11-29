"""🖼 Đóng dấu giờ / người / việc lên ảnh chấm công (mig 173 · app/routers/cham_cong_anh.py).

Đóng dấu PHÍA MÁY CHỦ để giờ in trên ảnh trùng đúng giờ ghi vào CSDL — nhân viên không sửa được.
Ảnh được xoay theo EXIF, thu về cạnh dài ≤ 1600 px, lưu JPEG ~82% (≈ 200–400 KB/ảnh).
Thiếu Pillow (môi trường dev chưa cài) → trả nguyên ảnh gốc, không chặn chấm công.
"""
import io

from .config import settings

CANH_TOI_DA = 1600


def _font(duong_dan: str, co: int):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(duong_dan, co)
    except OSError:
        try:
            return ImageFont.load_default(size=co)
        except TypeError:                      # Pillow < 10.1
            return ImageFont.load_default()


def dong_dau(data: bytes, dong: list[str], mau_dong_dau=(255, 122, 122)) -> bytes:
    """Vẽ dải chữ ở đáy ảnh: dòng 1 đậm (màu `mau_dong_dau`), các dòng sau chữ trắng. ValueError nếu không phải ảnh."""
    try:
        from PIL import Image, ImageDraw, ImageOps
    except ImportError:
        return data
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im).convert("RGB")
    except Exception as e:
        raise ValueError("Tệp gửi lên không phải ảnh hợp lệ") from e
    im.thumbnail((CANH_TOI_DA, CANH_TOI_DA))
    w, h = im.size
    co = max(16, round(min(w, h) / 26))
    pad, lh = round(co * 0.6), round(co * 1.35)
    cao = pad * 2 + lh * len(dong)
    nen = Image.new("RGBA", (w, cao), (8, 20, 38, 190))
    im.paste(nen, (0, h - cao), nen)
    ve = ImageDraw.Draw(im)
    dam, thuong = _font(settings.pdf_font_bold_path, co), _font(settings.pdf_font_path, round(co * 0.8))
    for i, chu in enumerate(dong):
        f = dam if i == 0 else thuong
        s = str(chu or "")
        while len(s) > 4 and ve.textlength(s, font=f) > w - pad * 2:
            s = s[:-2].rstrip() + "…"
        ve.text((pad, h - cao + pad + i * lh), s, font=f, fill=mau_dong_dau if i == 0 else (255, 255, 255))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=82, optimize=True)
    return out.getvalue()
