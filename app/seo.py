from __future__ import annotations

import json
import os
from dataclasses import dataclass
from html import escape
from typing import Any, Optional

SITE_NAME = "SiliconPulse"

# One fixed public address. Reading it from the request would let the Railway
# address, or a forged Host header, declare itself canonical.
SITE_URL = os.environ.get("PUBLIC_SITE_URL", "").strip().rstrip("/") or "https://deals.pixelbugle.com"

SEO_START = "<!-- seo:start"
SEO_END = "<!-- seo:end -->"

HOME_TITLE = f"GPU, RAM & SSD Price Tracker and Deals | {SITE_NAME}"
HOME_DESCRIPTION = (
    "Compare graphics card, memory and SSD prices by retailer and country, "
    "with price history charts and price-drop alerts."
)

# static/app.js repeats these titles for changes of view without a page load.
CATEGORY_PAGES: dict[str, tuple[str, str]] = {
    "GPU": (
        f"Graphics Card (GPU) Prices and Deals | {SITE_NAME}",
        "Compare NVIDIA, AMD and Intel graphics card prices by retailer and country, "
        "with price history charts.",
    ),
    "RAM": (
        f"RAM Prices and Deals: DDR5, DDR4, DDR3 | {SITE_NAME}",
        "Compare DDR5, DDR4 and DDR3 memory kit prices by retailer and country, "
        "with price history charts and cost per GB.",
    ),
    "SSD": (
        f"SSD and Hard Drive Prices and Deals | {SITE_NAME}",
        "Compare NVMe SSD, SATA SSD and hard drive prices by retailer and country, "
        "with price history charts and cost per GB.",
    ),
}


@dataclass(frozen=True)
class PageMeta:
    title: str
    description: str
    canonical: str
    found: bool = True
    image_url: str = ""
    json_ld: Optional[dict[str, Any]] = None


def public_url(path: str = "") -> str:
    return f"{SITE_URL}/{path}"


def home_page(found: bool = True) -> PageMeta:
    ld = (
        {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": SITE_NAME,
            "url": public_url(),
            "description": HOME_DESCRIPTION,
        }
        if found
        else None
    )
    return PageMeta(HOME_TITLE, HOME_DESCRIPTION, public_url(), found, json_ld=ld)


def category_page(category: str) -> PageMeta:
    title, description = CATEGORY_PAGES[category]
    return PageMeta(title, description, public_url(f"?category={category}"))


def product_page(
    product_id: int,
    name: str,
    specs: str,
    image_url: str = "",
    brand: str = "",
    category: str = "",
    price: Optional[float] = None,
    currency: str = "USD",
    in_stock: bool = True,
) -> PageMeta:
    canonical = public_url(f"?product={product_id}")
    safe_img = image_url.strip() if image_url and image_url.strip().startswith(("http://", "https://")) else ""
    ld: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": name,
        "description": f"{name} ({specs})",
        "url": canonical,
    }
    if brand:
        ld["brand"] = {"@type": "Brand", "name": brand}
    if category:
        ld["category"] = category
    if safe_img:
        ld["image"] = safe_img
    if price is not None:
        ld["offers"] = {
            "@type": "Offer",
            "url": canonical,
            "priceCurrency": currency or "USD",
            "price": round(float(price), 2),
            "availability": "https://schema.org/InStock" if in_stock else "https://schema.org/OutOfStock",
        }
    return PageMeta(
        f"{name}: Price History and Deals | {SITE_NAME}",
        f"Compare {name} prices by retailer and country, with a price history chart. Specs: {specs}.",
        canonical,
        image_url=safe_img,
        json_ld=ld,
    )


def render_page(template: str, meta: PageMeta) -> str:
    """Replace the seo block of index.html with the tags for one address."""
    title = escape(meta.title)
    description = escape(meta.description)
    canonical = escape(meta.canonical)
    if meta.found:
        address_tags = [
            f'<link rel="canonical" href="{canonical}" />',
            f'<meta property="og:url" content="{canonical}" />',
        ]
    else:
        address_tags = ['<meta name="robots" content="noindex" />']

    rss_href = escape(public_url("deals.xml"))
    card_type = "summary_large_image" if meta.image_url else "summary"
    image_tags: list[str] = []
    if meta.image_url:
        img_esc = escape(meta.image_url)
        image_tags = [
            f'<meta property="og:image" content="{img_esc}" />',
            f'<meta name="twitter:image" content="{img_esc}" />',
        ]

    ld_tags: list[str] = []
    if meta.json_ld:
        raw_json = (
            json.dumps(meta.json_ld, ensure_ascii=False)
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026")
        )
        ld_tags = [f'<script type="application/ld+json">{raw_json}</script>']

    tags = [
        f"<title>{title}</title>",
        f'<meta name="description" content="{description}" />',
        *address_tags,
        f'<link rel="alternate" type="application/rss+xml" title="{escape(SITE_NAME)} Top Deals" href="{rss_href}" />',
        '<meta property="og:type" content="website" />',
        '<meta property="og:site_name" content="PixelBugle Deals" />',
        f'<meta property="og:title" content="{title}" />',
        f'<meta property="og:description" content="{description}" />',
        *image_tags,
        f'<meta name="twitter:card" content="{card_type}" />',
        f'<meta name="twitter:title" content="{title}" />',
        f'<meta name="twitter:description" content="{description}" />',
        *ld_tags,
    ]
    before, _, rest = template.partition(SEO_START)
    _, _, after = rest.partition(SEO_END)
    return before + "\n  ".join(tags) + after
