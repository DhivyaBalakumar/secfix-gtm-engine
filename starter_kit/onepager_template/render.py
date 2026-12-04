"""Render a one-pager: python render.py data.json out.pdf (needs jinja2, pillow, playwright)"""
import base64, io, json, sys
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

here = Path(__file__).parent
FONTS = here / "fonts"


def platform_screenshot(first_name, company):
    """Personalise the platform home screen: 'Hi <first name>!' and '<company>'s estimated compliance health score'."""
    im = Image.open(here / "platform_home_base.png").convert("RGB")
    d = ImageDraw.Draw(im)
    bg, fg = (249, 250, 251), (17, 24, 39)
    d.rectangle([360, 132, 1180, 256], fill=bg)
    d.text((368, 143 - 6), f"Hi {first_name}!", font=ImageFont.truetype(str(FONTS / "Inter-Bold.otf"), 29), fill=fg)
    d.text((368, 228 - 4), f"{company}’s estimated compliance health score", font=ImageFont.truetype(str(FONTS / "Inter-SemiBold.otf"), 21), fill=fg)
    im.thumbnail((1200, 1200))
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def company_logo(value, base):
    """Optional customer logo: a file path (relative to the JSON) or a data: URL. None -> name chip."""
    if not value:
        return None
    if value.startswith("data:"):
        return value
    return "data:image/png;base64," + base64.b64encode((base / value).read_bytes()).decode()


if __name__ == "__main__":
    src = Path(sys.argv[1])
    data = json.loads(src.read_text())
    data["company_logo_src"] = company_logo(data.get("company_logo"), src.parent)
    data["platform_src"] = platform_screenshot(data["contact_first_name"], data.get("company_short", data["company"]))
    data["logo_src"] = "data:image/png;base64," + base64.b64encode((here / "secfix_logo.png").read_bytes()).decode()
    html = Environment(loader=FileSystemLoader(here), autoescape=select_autoescape()).get_template("onepager_template.html").render(**data)
    out = Path(sys.argv[2])
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(); pg.set_content(html, wait_until="load")
        pg.pdf(path=str(out), format="A4", print_background=True); b.close()
    print("->", out)
