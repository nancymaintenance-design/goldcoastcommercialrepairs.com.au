"""Responsive variants of licensed or generated scenes already in the site."""
from html import escape


VARIANTS = {
    'coastal-maintenance-editorial.png': ('coastal-maintenance-editorial', (480, 800, 1200, 1672)),
    'coast-hero.webp': ('coast-hero', (768, 1344, 1536, 1672)),
}


def image_source(name):
    if name not in VARIANTS:
        return name
    stem, widths = VARIANTS[name]
    return f'{stem}-{widths[-1]}.webp'


def responsive_attributes(name, asset, sizes):
    if name not in VARIANTS:
        return ''
    stem, widths = VARIANTS[name]
    sources = ', '.join(f'{asset(f"{stem}-{width}.webp")} {width}w' for width in widths)
    return f' width="1672" height="941" srcset="{escape(sources, quote=True)}" sizes="{escape(sizes, quote=True)}"'
