"""🎙 CỔNG CHUYỂN GIỌNG NÓI THÀNH CHỮ — cho biên bản họp (mig 177, anh Hiếu 04/12/2026).

  • STT_PROVIDER=OPENAI (mặc định): gọi OpenAI /v1/audio/transcriptions bằng OPENAI_API_KEY, model STT_MODEL
    (mặc định gpt-transcribe, tiếng Việt). Giới hạn của OpenAI: mỗi tệp ≤ 25 MB → tệp lớn được cắt trước.
  • STT_PROVIDER=DEMO: không gọi mạng, trả câu giả — để chạy thử / test.

chuan_bi(): nếu máy có ffmpeg thì đổi mọi định dạng (webm / m4a / mp4 / wav…) về mp3 mono 16 kHz 32 kbps
(~240 KB/phút) và cắt theo HOP_DOAN_GIAY giây — đoạn ghi từ điện thoại vốn đã ~5 phút nên thường chỉ 1 phần,
tệp ghi âm cả buổi nhập sẵn thì thành nhiều phần. Không có ffmpeg → gửi nguyên tệp nếu ≤ 24 MB.
"""
import os
import re
import shutil
import subprocess
import tempfile

from .config import settings

_URL = "https://api.openai.com/v1/audio/transcriptions"
_GIOI_HAN = 24 * 1024 * 1024
_DUOI = {"audio/webm": "webm", "video/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "video/mp4": "mp4",
         "audio/x-m4a": "m4a", "audio/m4a": "m4a", "audio/aac": "m4a", "audio/mpeg": "mp3", "audio/mp3": "mp3",
         "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav", "audio/flac": "flac"}
TU_KHOA_NGANH = ["SVWS", "COD", "BOD", "TSS", "pH", "MBR", "MBBR", "RO", "UF", "EDI", "DAF", "P&ID", "PLC", "HMI",
                 "QCVN", "bể điều hòa", "bể thiếu khí", "bể hiếu khí", "bùn hoạt tính", "keo tụ", "tạo bông",
                 "màng lọc", "nước thải", "đấu nối", "nghiệm thu", "chạy thử", "báo giá", "tiến độ"]


class LoiSTT(RuntimeError):
    pass


def dang_bat() -> bool:
    p = (settings.stt_provider or "").upper()
    return p == "DEMO" or (p == "OPENAI" and bool(settings.openai_api_key.strip()))


def co_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def _duoi(ten: str | None, mime: str | None) -> str:
    d = os.path.splitext(ten or "")[1].lower().lstrip(".")
    if d in ("webm", "ogg", "m4a", "mp4", "mp3", "wav", "flac", "mpeg", "mpga", "aac", "amr", "3gp", "opus"):
        return d
    return _DUOI.get((mime or "").split(";")[0].strip().lower(), "webm")


def chuan_bi(data: bytes, ten: str | None = None, mime: str | None = None) -> list[tuple[bytes, str, str, int]]:
    """→ [(bytes, tên tệp, mime, giây bắt đầu của phần)] sẵn sàng gửi đi."""
    if not data:
        raise LoiSTT("Tệp ghi âm rỗng")
    duoi = _duoi(ten, mime)
    if not co_ffmpeg():
        if len(data) > _GIOI_HAN:
            raise LoiSTT("Tệp quá 24 MB và máy chủ chưa có ffmpeg để cắt nhỏ")
        return [(data, f"doan.{duoi}", mime or f"audio/{duoi}", 0)]
    giay = max(60, int(settings.hop_doan_giay or 300))
    with tempfile.TemporaryDirectory() as td:
        vao = os.path.join(td, f"vao.{duoi}")
        with open(vao, "wb") as f:
            f.write(data)
        mau = os.path.join(td, "phan_%03d.mp3")
        lenh = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", vao, "-vn", "-ac", "1", "-ar", "16000",
                "-b:a", "32k", "-f", "segment", "-segment_time", str(giay), "-reset_timestamps", "1", mau]
        r = subprocess.run(lenh, capture_output=True, timeout=900)
        phan = sorted(x for x in os.listdir(td) if x.startswith("phan_"))
        if r.returncode != 0 or not phan:
            if len(data) <= _GIOI_HAN:                     # ffmpeg không đọc được (định dạng lạ) → thử gửi nguyên
                return [(data, f"doan.{duoi}", mime or f"audio/{duoi}", 0)]
            raise LoiSTT("Không đọc được tệp âm thanh: " + r.stderr.decode("utf-8", "replace")[-200:])
        out = []
        for i, p in enumerate(phan):
            with open(os.path.join(td, p), "rb") as f:
                b = f.read()
            if len(b) > 2048:                              # bỏ đuôi rỗng vài trăm byte
                out.append((b, p, "audio/mpeg", i * giay))
        return out or [(data, f"doan.{duoi}", mime or f"audio/{duoi}", 0)]


def _tu_khoa(ds) -> list[str]:
    out, thay = [], set()
    for k in list(ds or []) + TU_KHOA_NGANH:
        k = re.sub(r"[<>\r\n]+", " ", str(k or "")).strip()[:60]
        if k and k.lower() not in thay:
            thay.add(k.lower())
            out.append(k)
    return out[:40]


def chep_loi(data: bytes, ten: str, mime: str, ngu_canh: str = "", tu_khoa=None) -> str:
    """Gửi MỘT phần (≤ 24 MB) đi chép lời → văn bản tiếng Việt."""
    p = (settings.stt_provider or "").upper()
    if p == "DEMO":
        return f"[Bản chép lời thử nghiệm — {len(data)} byte âm thanh]"
    if p != "OPENAI":
        raise LoiSTT(f"STT_PROVIDER «{settings.stt_provider}» chưa được hỗ trợ")
    if not settings.openai_api_key.strip():
        raise LoiSTT("Chưa cấu hình OPENAI_API_KEY trên máy chủ (Render → Environment)")
    import httpx
    model = (settings.stt_model or "gpt-transcribe").strip()
    form: dict = {"model": model, "response_format": "json"}
    if model.startswith("gpt-transcribe"):
        form["languages[]"] = ["vi"]
        if tu_khoa is not None:
            form["keywords[]"] = _tu_khoa(tu_khoa)
        if ngu_canh:
            form["prompt"] = ngu_canh[:800]
    else:
        form["language"] = "vi"
        if ngu_canh and "diarize" not in model:
            form["prompt"] = ngu_canh[:400]
    try:
        r = httpx.post(_URL, headers={"Authorization": "Bearer " + settings.openai_api_key.strip()},
                       data=form, files={"file": (ten, data, mime)}, timeout=600)
    except httpx.HTTPError as e:
        raise LoiSTT(f"Không kết nối được OpenAI: {type(e).__name__}") from e
    if r.status_code != 200:
        try:
            chi_tiet = r.json().get("error", {}).get("message", "")
        except Exception:                                   # noqa: BLE001
            chi_tiet = r.text[:200]
        raise LoiSTT(f"OpenAI báo lỗi {r.status_code}: {chi_tiet[:300]}")
    try:
        return (r.json().get("text") or "").strip()
    except ValueError:
        return r.text.strip()
