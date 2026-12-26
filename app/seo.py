from __future__ import annotations

import os
from dataclasses import dataclass
from html import escape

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


def public_url(path: str = "") -> str:
    return f"{SITE_URL}/{path}"


def home_page(found: bool = True) -> PageMeta:
    return PageMeta(HOME_TITLE, HOME_DESCRIPTION, public_url(), found)


def category_page(category: str) -> PageMeta:
    title, description = CATEGORY_PAGES[category]
    return PageMeta(title, description, public_url(f"?category={category}"))


def product_page(product_id: int, name: str, specs: str) -> PageMeta:
    return PageMeta(
        f"{name}: Price History and Deals | {SITE_NAME}",
        f"Compare {name} prices by retailer and country, with a price history chart. Specs: {specs}.",
        public_url(f"?product={product_id}"),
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

    tags = [
        f"<title>{title}</title>",
        f'<meta name="description" content="{description}" />',
        *address_tags,
        '<meta property="og:type" content="website" />',
        '<meta property="og:site_name" content="PixelBugle Deals" />',
        f'<meta property="og:title" content="{title}" />',
        f'<meta property="og:description" content="{description}" />',
        '<meta name="twitter:card" content="summary" />',
        f'<meta name="twitter:title" content="{title}" />',
        f'<meta name="twitter:description" content="{description}" />',
    ]
    before, _, rest = template.partition(SEO_START)
    _, _, after = rest.partition(SEO_END)
    return before + "\n  ".join(tags) + after
