"""把 Windows 物理像素缩成模型看到的图，并保留坐标映射。"""

import io
from dataclasses import dataclass

from PIL import Image, ImageDraw

from ..vision import image_data_url
from .windows import DesktopUnavailable

MAX_SIDE = 1280
Rect = tuple[int, int, int, int]
Point = tuple[int, int]


def contains(rect: Rect, point: Point) -> bool:
    x, y = point
    left, top, right, bottom = rect
    return left <= x < right and top <= y < bottom


@dataclass(frozen=True)
class Screenshot:
    bounds: Rect
    size: Point
    masked: tuple[Rect, ...]

    def resolve(self, x: object, y: object) -> Point:
        width, height = self.size
        if type(x) is not int or type(y) is not int or not 0 <= x < width or not 0 <= y < height:
            raise DesktopUnavailable("坐标超出最新截图，请按截图像素重新选择。")
        left, top, right, bottom = self.bounds
        # 中心像素映射到物理像素，保留负坐标和每一轴各自的缩放比。
        point = (left + (2 * x + 1) * (right - left) // (2 * width),
                 top + (2 * y + 1) * (bottom - top) // (2 * height))
        if any(contains(rect, point) for rect in self.masked):
            raise DesktopUnavailable("这个坐标在遮挡区域，需要你自己操作。")
        return point


def render(raw: bytes, bounds: Rect, masked: tuple[Rect, ...] = ()) -> tuple[Screenshot, str]:
    """先缩小，再盖上向外取整的黑色遮挡块，防止缩图混入受保护像素。"""
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    with Image.open(io.BytesIO(raw)) as source:
        if source.size != (width, height):
            raise DesktopUnavailable("截图尺寸变了，重新查看再试。")
        image = source.convert("RGB")
    draw = ImageDraw.Draw(image)
    for x1, y1, x2, y2 in masked:
        draw.rectangle((x1 - left, y1 - top, x2 - left - 1, y2 - top - 1), fill="black")
    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.BOX)
    # PNG 保证遮罩边缘不会因 JPEG 压缩混入邻接色。
    if masked:
        draw = ImageDraw.Draw(image)
        w, h = image.size
        for x1, y1, x2, y2 in masked:
            draw.rectangle(((x1 - left) * w // width, (y1 - top) * h // height,
                            ((x2 - left) * w - 1) // width, ((y2 - top) * h - 1) // height), fill="black")
    return Screenshot(bounds, image.size, masked), image_data_url(image, "PNG" if masked else "JPEG")


def mark_points(image: Image.Image, bounds: Rect, points: tuple[Point, ...]) -> None:
    left, top, _, _ = bounds
    marked = [(x - left, y - top) for x, y in points]
    draw = ImageDraw.Draw(image)
    if len(marked) == 2:
        draw.line(marked, fill="#151515", width=8)
        draw.line(marked, fill="#ffda49", width=4)
    radius = max(12, max(image.size) // 80)
    for i, (x, y) in enumerate(marked, 1):
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill="#151515", outline="#ffda49", width=4)
        draw.text((x, y), str(i), fill="white", anchor="mm")
