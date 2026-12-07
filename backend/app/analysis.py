import base64, hashlib, io
from PIL import Image, ExifTags
from PIL import ImageOps
import cv2
import numpy as np
from PIL import Image as PILImage

try:
    import imagehash
except ImportError:  # Lightweight test/dev environments can use the OpenCV equivalent below.
    imagehash = None

PILImage.MAX_IMAGE_PIXELS = 25_000_000

ALLOWED = {"image/jpeg", "image/png", "image/webp"}

def inspect_image(data: bytes) -> dict:
    source = Image.open(io.BytesIO(data))
    source.verify()
    image = Image.open(io.BytesIO(data))
    width, height = image.size
    if width * height > 25_000_000:
        raise ValueError("Image dimensions exceed processing limit")
    exif_count = len(image.getexif())
    exif = image.getexif()
    exif_by_name = {ExifTags.TAGS.get(tag, str(tag)): value for tag, value in exif.items()}
    thumb_image = ImageOps.exif_transpose(image.copy())
    thumb_image.thumbnail((180, 180))
    thumb_data = io.BytesIO()
    thumb_image.convert("RGB").save(thumb_data, format="JPEG", quality=65, optimize=True)
    analysis_image = ImageOps.exif_transpose(image.copy()).convert("RGB")
    analysis_image.thumbnail((1024, 1024))
    pixels = np.asarray(analysis_image)
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    edges = float(cv2.Canny(gray, 100, 200).mean() / 255.0)
    color_bins = {channel: np.histogram(pixels[:, :, i], bins=4, range=(0, 256))[0].astype(int).tolist() for i, channel in enumerate(("red", "green", "blue"))}
    inconsistencies = []
    exif_width = exif_by_name.get("PixelXDimension")
    exif_height = exif_by_name.get("PixelYDimension")
    if exif_width and int(exif_width) != width:
        inconsistencies.append("EXIF pixel width differs from decoded image width")
    if exif_height and int(exif_height) != height:
        inconsistencies.append("EXIF pixel height differs from decoded image height")
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "phash": str(imagehash.phash(image)) if imagehash else _opencv_phash(image),
        "dimensions": {"width": width, "height": height},
        "format": image.format,
        "file_size_bytes": len(data),
        "thumbnail": "data:image/jpeg;base64," + base64.b64encode(thumb_data.getvalue()).decode("ascii"),
        "resolution_megapixels": round(width * height / 1_000_000, 3),
        "metadata": {
            "exif_present": exif_count > 0, "exif_fields": exif_count,
            "captured_at": str(exif_by_name.get("DateTimeOriginal") or exif_by_name.get("DateTime") or "") or None,
            "camera_make": str(exif_by_name["Make"]) if exif_by_name.get("Make") else None,
            "camera_model": str(exif_by_name["Model"]) if exif_by_name.get("Model") else None,
            "software": str(exif_by_name["Software"]) if exif_by_name.get("Software") else None,
            "metadata_removal_indicator": exif_count == 0,
            "inconsistencies": inconsistencies,
        },
        "color_distribution": {"mean_rgb": [round(float(x), 1) for x in pixels.mean(axis=(0, 1))], "histogram_4_bins": color_bins},
        "signals": {"edge_density": round(edges, 4), "jpeg_quantization_tables": len(getattr(image, "quantization", {}) or {}), "note": "Descriptive compression and edge statistics can have false positives; they are not proof of editing or authenticity. Reliable resizing or AI-generation classification is not provided."},
        "similarity": {"status": "not_configured", "matches": [], "message": "No authorized collection or OpenCLIP index is configured."},
        "authenticity": {"status": "limited_indicators", "message": "This analysis cannot establish whether an image is authentic, manipulated, resized, or AI-generated. Missing metadata is common and is not suspicious by itself."},
    }

def _opencv_phash(image: Image.Image) -> str:
    resized = image.convert("L").resize((32, 32), Image.Resampling.BOX)
    low_frequency = cv2.dct(np.float32(np.asarray(resized)))[:8, :8]
    median = float(np.median(low_frequency))
    value = 0
    for bit in (low_frequency > median).flatten():
        value = (value << 1) | int(bit)
    return f"{value:016x}"
