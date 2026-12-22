"""Visual understanding helpers and local fallback media generation.

- Vision-capable models receive real image data URLs (and extracted video
  frames) through the standard OpenAI multimodal message format.
- Text-only models receive a deterministic local visual analysis: dimensions,
  dominant colours and a luminance grid, so they can still reason about media.
- Local procedural image/video generation is always available as a fallback
  for models/providers without native generation endpoints. If an
  OpenAI-compatible provider has an ``image_model`` configured, Studio calls
  its real ``/images/generations`` endpoint first.
"""

from __future__ import annotations

import base64
import hashlib
import math
import random
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

VISION_HINTS = (
    "vision", "-vl", "_vl", "vl-", "gpt-4o", "gpt-4.1", "gpt-5", "gpt-6", "claude", "gemini", "omni", "llava", "pixtral",
    "qwen-vl", "qwen2-vl", "qwen3-vl", "glm-4v", "glm-4.5v", "internvl", "mimo-vl", "deepseek-vl", "kimi-vl", "grok-4",
)
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"}
FRAME_DIR_NAME = "tmp_frames"


def is_vision_model(provider: dict[str, Any], model: str) -> bool:
    config = provider.get("config") or {}
    if "vision" in config and isinstance(config.get("vision"), bool):
        return bool(config["vision"])
    lowered = (model or "").lower()
    return any(hint in lowered for hint in VISION_HINTS)


def _ffmpeg() -> str:
    return shutil.which("ffmpeg") or shutil.which("ffmpeg.exe") or ""


def describe_local(path: Path, *, title: str = "") -> str:
    try:
        from PIL import Image  # type: ignore
    except Exception:
        return f"{title or path.name}: image file ({path.stat().st_size if path.exists() else 0} bytes); Pillow is not available for local visual analysis."
    try:
        with Image.open(path) as image:
            fmt = image.format or path.suffix.upper().lstrip(".")
            width, height = image.size
            mode = image.mode
            rgb = image.convert("RGB")
            small = rgb.resize((24, 12))
            pixels = list(small.get_flattened_data()) if hasattr(small, "get_flattened_data") else list(small.getdata())
            avg_r = sum(p[0] for p in pixels) // max(1, len(pixels))
            avg_g = sum(p[1] for p in pixels) // max(1, len(pixels))
            avg_b = sum(p[2] for p in pixels) // max(1, len(pixels))
            # Dominant colour families from a coarse quantized histogram.
            buckets: dict[str, int] = {}
            for r, g, b in pixels:
                key = f"#{r // 64 * 64:02x}{g // 64 * 64:02x}{b // 64 * 64:02x}"
                buckets[key] = buckets.get(key, 0) + 1
            dominant = ", ".join(key for key, _count in sorted(buckets.items(), key=lambda item: item[1], reverse=True)[:3])
            ramp = " .:-=+*#%@"
            rows = []
            for y in range(12):
                line_chars = []
                for x in range(24):
                    r, g, b = small.getpixel((x, y))
                    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
                    line_chars.append(ramp[min(len(ramp) - 1, int(lum * len(ramp)))])
                rows.append("".join(line_chars))
            mood = "dark" if (avg_r + avg_g + avg_b) / 3 < 70 else "light" if (avg_r + avg_g + avg_b) / 3 > 190 else "balanced"
            return (
                f"{title or path.name}: {fmt} {width}x{height} ({mode}), average color rgb({avg_r},{avg_g},{avg_b}) [{mood}], dominant tones: {dominant}.\n"
                f"Luminance layout (24x12, dark→light):\n" + "\n".join(rows)
            )
    except Exception as exc:
        return f"{title or path.name}: local image analysis failed ({type(exc).__name__})."


def prepare_visuals(attachments: list[dict[str, Any]] | None, data_dir: Path) -> dict[str, Any]:
    """Return image files (images + extracted video frames) and local text notes."""
    if not attachments:
        return {"image_paths": [], "notes": "", "video_frames": 0}
    image_paths: list[str] = []
    notes: list[str] = []
    frames_total = 0
    for attachment in attachments[:8]:
        path = Path(str(attachment.get("path") or ""))
        if not path.is_file():
            continue
        kind = str(attachment.get("kind") or "")
        mime = str(attachment.get("mime") or "")
        name = str(attachment.get("name") or path.name)
        if kind == "image" or mime.startswith("image/") or path.suffix.lower() in IMAGE_EXTENSIONS:
            if path.stat().st_size <= 12 * 1024 * 1024:
                image_paths.append(str(path))
            notes.append(describe_local(path, title=name))
        elif kind == "video" or mime.startswith("video/"):
            ffmpeg = _ffmpeg()
            extracted: list[str] = []
            if ffmpeg and path.stat().st_size <= 300 * 1024 * 1024:
                target_dir = Path(data_dir) / FRAME_DIR_NAME
                target_dir.mkdir(parents=True, exist_ok=True)
                pattern = target_dir / f"{attachment.get('id') or 'video'}-%02d.jpg"
                try:
                    completed = subprocess.run(
                        [ffmpeg, "-y", "-loglevel", "error", "-i", str(path), "-vf", "thumbnail,scale=640:-1", "-frames:v", "3", "-q:v", "4", str(pattern)],
                        capture_output=True, timeout=45,
                    )
                    if completed.returncode == 0:
                        extracted = sorted(str(item) for item in target_dir.glob(f"{attachment.get('id') or 'video'}-*.jpg"))
                except Exception:
                    extracted = []
            if extracted:
                frames_total += len(extracted)
                image_paths.extend(extracted[:3])
                notes.append(f"Video {name}: {len(extracted)} representative frame(s) extracted locally and attached/sent for visual understanding." + ("\n" + "\n".join(describe_local(Path(frame), title=f"Frame {index + 1} of {name}").split("\n")[0] for index, frame in enumerate(extracted[:3]))))
            else:
                notes.append(f"Video {name}: stored in Studio ({attachment.get('size', path.stat().st_size)} bytes); frame extraction was unavailable (ffmpeg missing or unsupported codec).")
        elif kind == "pdf" or path.suffix.lower() == ".pdf":
            try:
                from pypdf import PdfReader  # type: ignore

                reader = PdfReader(str(path))
                pages = min(len(reader.pages), 30)
                snippet = "\n".join((reader.pages[index].extract_text() or "") for index in range(pages))
                snippet = re.sub(r"\s+", " ", snippet)[:900]
                notes.append(f"PDF {name}: {len(reader.pages)} pages; first-page text excerpt: {snippet}")
            except Exception:
                notes.append(f"PDF {name}: attached PDF document ({attachment.get('size', 0)} bytes).")
    return {"image_paths": image_paths[:6], "notes": "\n".join(notes)[:2600], "video_frames": frames_total}


def image_data_url(path: str | Path) -> tuple[str, str]:
    target = Path(path)
    mime = "image/jpeg" if target.suffix.lower() in {".jpg", ".jpeg"} else "image/webp" if target.suffix.lower() == ".webp" else "image/gif" if target.suffix.lower() == ".gif" else "image/png"
    return mime, base64.b64encode(target.read_bytes()).decode("ascii")


def _font(size: int) -> Any:
    from PIL import ImageFont  # type: ignore

    for candidate in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _palette(seed: int) -> tuple[tuple[int, int, int], tuple[int, int, int], list[tuple[int, int, int]]]:
    palettes = [
        ((13, 27, 58), (38, 77, 160), [(90, 190, 255), (255, 180, 80), (170, 130, 255)]),
        ((20, 22, 40), (112, 45, 128), [(255, 130, 170), (255, 210, 110), (110, 220, 255)]),
        ((8, 40, 48), (22, 110, 96), [(120, 240, 190), (255, 220, 130), (100, 190, 255)]),
        ((34, 24, 18), (140, 80, 45), [(255, 190, 120), (255, 110, 100), (150, 210, 255)]),
        ((18, 20, 56), (66, 70, 190), [(255, 150, 220), (120, 230, 255), (255, 225, 140)]),
    ]
    return palettes[seed % len(palettes)]


def generate_image_local(prompt: str, out_path: Path, *, title: str = "NeuroForge Studio Beta") -> dict[str, Any]:
    from PIL import Image, ImageDraw  # type: ignore

    started = time.perf_counter()
    seed = int(hashlib.sha256((prompt or "neuroforge").encode("utf-8")).hexdigest()[:12], 16)
    rng = random.Random(seed)
    width, height = 1024, 768
    dark, mid, accents = _palette(seed)
    image = Image.new("RGB", (width, height), dark)
    pixels = image.load()
    # Smooth diagonal gradient.
    for y in range(height):
        t = y / max(1, height - 1)
        for x in range(width):
            u = (x / max(1, width - 1) * 0.65 + t * 0.35)
            pixels[x, y] = (
                int(dark[0] + (mid[0] - dark[0]) * u),
                int(dark[1] + (mid[1] - dark[1]) * u),
                int(dark[2] + (mid[2] - dark[2]) * u),
            )
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for _ in range(22):
        cx, cy = rng.randint(-80, width + 80), rng.randint(-80, height + 80)
        radius = rng.randint(50, 240)
        color = rng.choice(accents)
        alpha = rng.randint(18, 58)
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(*color, alpha))
    for index in range(7):
        color = rng.choice(accents)
        points = []
        amplitude = rng.randint(30, 110)
        phase = rng.random() * math.tau
        baseline = int(height * (0.22 + index * 0.1))
        for x in range(0, width + 32, 32):
            points.append((x, baseline + int(math.sin(x / 130.0 + phase) * amplitude * 0.5)))
        draw.line(points, fill=(*color, rng.randint(70, 150)), width=rng.randint(2, 6), joint="curve")
    for _ in range(16):
        x, y = rng.randint(40, width - 40), rng.randint(40, height - 40)
        size = rng.randint(8, 28)
        color = rng.choice(accents)
        if rng.random() > 0.5:
            draw.ellipse((x - size, y - size, x + size, y + size), outline=(*color, 170), width=2)
        else:
            draw.regular_polygon((x, y, size), n_sides=rng.choice([3, 4, 6]), outline=(*color, 170), width=2)
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(image)
    title_font = _font(42)
    body_font = _font(24)
    small_font = _font(18)
    cleaned = re.sub(r"\s+", " ", prompt or "").strip() or title
    words = cleaned.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = (current + " " + word).strip()
        if len(candidate) > 38 and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    lines = lines[:3]
    y = 66
    for line in lines:
        draw.rounded_rectangle((54, y + 46, 54 + int(draw.textlength(line, font=title_font)) + 26, y + 58), radius=4, fill=accents[0])
        draw.text((60, y), line, font=title_font, fill=(246, 251, 255))
        y += 56
    draw.text((62, height - 62), f"{title} · local procedural illustration", font=small_font, fill=(210, 230, 250))
    draw.text((62, height - 90), "seed " + hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:10] + " · generated offline", font=body_font, fill=(170, 205, 240))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(out_path, "PNG")
    return {"ok": True, "path": str(out_path), "engine": "local-procedural", "width": width, "height": height, "duration_ms": int((time.perf_counter() - started) * 1000)}


def generate_image_external(provider: dict[str, Any], model: str, prompt: str, out_path: Path, api_key: str, *, size: str = "1024x1024") -> dict[str, Any]:
    import httpx

    base = str(provider.get("base_url") or "").rstrip("/")
    if not base:
        return {"ok": False, "error": "provider base_url is empty"}
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "Accept": "application/json"}
    body = {"model": model, "prompt": prompt, "n": 1, "size": size, "response_format": "b64_json"}
    try:
        with httpx.Client(timeout=180) as client:
            response = client.post(f"{base}/images/generations", headers=headers, json=body)
        if response.status_code >= 400:
            return {"ok": False, "error": f"image endpoint returned HTTP {response.status_code}", "http_status": response.status_code}
        payload = response.json()
        items = payload.get("data") or []
        if not items:
            return {"ok": False, "error": "image endpoint returned no images"}
        item = items[0]
        raw: bytes
        if item.get("b64_json"):
            raw = base64.b64decode(item["b64_json"])
        elif item.get("url"):
            with httpx.Client(timeout=120, follow_redirects=True) as client:
                download = client.get(item["url"])
            if download.status_code >= 400:
                return {"ok": False, "error": f"image download failed HTTP {download.status_code}"}
            raw = download.content
        else:
            return {"ok": False, "error": "image endpoint returned an unsupported payload"}
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(raw)
        return {"ok": True, "path": str(out_path), "engine": f"external:{model}", "bytes": len(raw)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _render_frame(prompt: str, frame: int, total: int, size: tuple[int, int]) -> Any:
    from PIL import Image, ImageDraw  # type: ignore

    width, height = size
    seed = int(hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12], 16)
    dark, mid, accents = _palette(seed)
    t = frame / max(1, total - 1)
    image = Image.new("RGB", size, dark)
    draw = ImageDraw.Draw(image, "RGBA")
    for y in range(0, height, 4):
        k = (y / height * 0.6 + t * 0.4)
        color = (int(dark[0] + (mid[0] - dark[0]) * k), int(dark[1] + (mid[1] - dark[1]) * k), int(dark[2] + (mid[2] - dark[2]) * k), 255)
        draw.rectangle((0, y, width, y + 4), fill=color)
    rng = random.Random(seed)
    for index in range(7):
        color = accents[index % len(accents)]
        radius = rng.randint(34, 120)
        orbit = rng.randint(120, 240)
        angle = rng.random() * math.tau + t * rng.choice([-1, 1]) * math.tau * 1.4
        cx = width / 2 + math.cos(angle) * orbit
        cy = height / 2 + math.sin(angle) * orbit * 0.55
        draw.ellipse((cx - radius * (0.6 + 0.4 * math.sin(t * math.pi + index)), cy - radius, cx + radius, cy + radius), outline=(*color, 180), width=3, fill=(*color, 26))
    # Moving pulse ring.
    pulse = 24 + int(26 * (0.5 + 0.5 * math.sin(t * math.tau * 2)))
    draw.ellipse((width / 2 - pulse, height / 2 - pulse, width / 2 + pulse, height / 2 + pulse), outline=(235, 250, 255, 190), width=3)
    title_font = _font(28)
    small_font = _font(14)
    cleaned = re.sub(r"\s+", " ", prompt or "NeuroForge Studio Beta").strip()[:54]
    draw.text((26, 22), cleaned, font=title_font, fill=(245, 251, 255, 255))
    draw.text((26, height - 34), f"NeuroForge Studio Beta · local procedural motion · frame {frame + 1}/{total}", font=small_font, fill=(200, 225, 250, 230))
    return image


def generate_video_local(prompt: str, out_path: Path, *, title: str = "NeuroForge Studio Beta", fps: int = 12, seconds: int = 3) -> dict[str, Any]:
    started = time.perf_counter()

    width, height = 640, 360
    total = fps * seconds
    ffmpeg = _ffmpeg()
    frames_dir = out_path.parent / (out_path.stem + "-frames")
    frames_dir.mkdir(parents=True, exist_ok=True)
    try:
        frames = []
        for index in range(total):
            frame = _render_frame(prompt, index, total, (width, height))
            frame_path = frames_dir / f"frame-{index:03d}.png"
            frame.save(frame_path, "PNG")
            frames.append(frame)
        if ffmpeg:
            mp4_path = out_path.with_suffix(".mp4")
            command = [ffmpeg, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(frames_dir / "frame-%03d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4_path)]
            completed = subprocess.run(command, capture_output=True, timeout=90)
            if completed.returncode != 0:
                # Retry with a broadly available encoder before falling back to GIF.
                command[command.index("libx264")] = "mpeg4"
                completed = subprocess.run(command, capture_output=True, timeout=90)
            if completed.returncode == 0 and mp4_path.is_file() and mp4_path.stat().st_size > 0:
                return {"ok": True, "path": str(mp4_path), "engine": "local-procedural-mp4", "width": width, "height": height, "frames": total, "fps": fps, "seconds": seconds, "duration_ms": int((time.perf_counter() - started) * 1000), "note": "MP4 encoded locally with ffmpeg."}
        gif_path = out_path.with_suffix(".gif")
        frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=int(1000 / fps), loop=0, optimize=True)
        return {"ok": True, "path": str(gif_path), "engine": "local-procedural-gif", "width": width, "height": height, "frames": total, "fps": fps, "seconds": seconds, "duration_ms": int((time.perf_counter() - started) * 1000), "note": "ffmpeg was unavailable, so an animated GIF was generated instead."}
    finally:
        shutil.rmtree(frames_dir, ignore_errors=True)
