"""Regressions for bilingual build encoding and environment-specific indexing."""
import json
import os
import re
from shutil import copy2, copytree
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


class BuildEncodingTest(unittest.TestCase):
    def test_build_with_ascii_default_preserves_chinese_html(self):
        # Simulate a non-UTF-8 locale on any OS, including modern UTF-8 Windows.
        script = """
import io, runpy
original_open = io.open
def locale_open(file, mode='r', buffering=-1, encoding=None, *args, **kwargs):
    if 'b' not in mode and encoding in (None, 'locale'):
        encoding = 'ascii'
    return original_open(file, mode, buffering, encoding, *args, **kwargs)
io.open = locale_open
runpy.run_path('build.py', run_name='__main__')
"""
        result = subprocess.run([sys.executable, '-c', script], cwd=ROOT,
                                capture_output=True, env=os.environ)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertIn('黄金海岸', (ROOT / 'dist/zh/index.html').read_text(encoding='utf-8'))
        self.assertEqual(len(list((ROOT / 'dist').rglob('*.html'))), 69)

    def test_vercel_indexing_requires_production_and_opt_in(self):
        artifacts = ROOT / 'artifacts'
        artifacts.mkdir(exist_ok=True)
        preview_robots = (ROOT / 'dist/robots.txt').read_bytes()
        config = json.loads((ROOT / 'vercel.json').read_text(encoding='utf-8'))
        build_command = config['buildCommand'].split()
        output_directory = config['outputDirectory']
        with TemporaryDirectory(dir=artifacts) as scratch:
            project = Path(scratch)
            dist = project / output_directory
            copy2(ROOT / build_command[1], project)
            copytree(ROOT / 'src', project / 'src')
            copytree(ROOT / 'dist', dist)
            for target, enabled, indexable in (
                ('production', '1', True),
                ('preview', '1', False),
                ('production', None, False),
                (None, '1', False),
            ):
                with self.subTest(target=target, enabled=enabled):
                    env = os.environ.copy()
                    for key, value in (('VERCEL_ENV', target), ('GOLD_COAST_INDEXING', enabled)):
                        env.pop(key, None)
                        if value is not None:
                            env[key] = value
                    result = subprocess.run(
                        [sys.executable, *build_command[1:]], cwd=project, env=env, capture_output=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
                    self.assertEqual((dist / 'sitemap.xml').is_file(), indexable)
                    self.assertEqual((dist / 'robots.txt').read_bytes() == preview_robots, not indexable)
                    for route in ('index.html', 'zh/index.html'):
                        self.assertEqual(b'noindex' in (dist / route).read_bytes(), not indexable)
                    self.assertIn(b'content="noindex"', (dist / '404.html').read_bytes())

    def test_production_metadata_and_sitemap_are_isolated_from_preview(self):
        dist = ROOT / 'dist'
        preview_robots = (dist / 'robots.txt').read_bytes()
        preview_home = (dist / 'index.html').read_bytes()
        artifacts = ROOT / 'artifacts'
        artifacts.mkdir(exist_ok=True)
        origin = 'https://www.goldcoastcommercialrepairs.com.au'
        with TemporaryDirectory(dir=artifacts) as scratch:
            output = Path(scratch) / 'production'
            result = subprocess.run(
                [sys.executable, 'build.py', '--production-dir', str(output)],
                cwd=ROOT, capture_output=True, encoding='utf-8',
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            namespace = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
            locations = [
                loc.text for loc in ET.parse(output / 'sitemap.xml').iter(f'{namespace}loc')
            ]
            expected = set()
            organization_id = origin + '/#organization'
            entity_counts = {'Organization': 0, 'Service': 0, 'Article': 0}
            for page in output.rglob('index.html'):
                parts = page.relative_to(output).parent.parts
                route = '/' + '/'.join(parts) + '/' if parts else '/'
                en_parts = parts[1:] if parts and parts[0] == 'zh' else parts
                en_route = '/' + '/'.join(en_parts) + '/' if en_parts else '/'
                canonical = origin + route
                expected.add(canonical)
                html = page.read_text(encoding='utf-8')
                self.assertIn(f'<link rel="canonical" href="{canonical}">', html)
                self.assertIn(f'hreflang="en-AU" href="{origin + en_route}"', html)
                self.assertIn(f'hreflang="zh-CN" href="{origin + "/zh" + en_route}"', html)
                self.assertIn(f'hreflang="x-default" href="{origin + en_route}"', html)
                self.assertIn(f'property="og:image" content="{origin}/assets/', html)
                self.assertNotIn('<meta name="robots"', html)
                schemas = {
                    item['@type']: item
                    for item in map(json.loads, re.findall(r'<script type="application/ld\+json">(.*?)</script>', html))
                }
                if en_route == '/':
                    self.assertNotIn('BreadcrumbList', schemas)
                    self.assertNotIn('class="site-breadcrumbs"', html)
                else:
                    crumbs = schemas['BreadcrumbList']['itemListElement']
                    self.assertEqual([item['position'] for item in crumbs], list(range(1, len(crumbs) + 1)))
                    prefix = '/zh' if route.startswith('/zh/') else ''
                    urls = [origin + prefix + '/']
                    if len(en_parts) > 1:
                        urls.append(origin + prefix + '/' + en_parts[0] + '/')
                    self.assertEqual([item['item'] for item in crumbs], urls + [canonical])
                    self.assertIn('<li aria-current="page">', html)
                if en_route in ('/', '/about/', '/contact/'):
                    self.assertEqual(schemas['Organization']['@id'], organization_id)
                    self.assertEqual(schemas['Organization']['url'], origin + '/')
                if len(en_parts) == 2 and en_parts[0] == 'services':
                    service = schemas['Service']
                    self.assertEqual(service['provider'], {'@id': organization_id})
                    self.assertEqual(service['url'], canonical)
                if len(en_parts) == 2 and en_parts[0] == 'news':
                    article = schemas['Article']
                    self.assertEqual(article['publisher'], {'@id': organization_id})
                    self.assertEqual(article['url'], canonical)
                    self.assertEqual(article['inLanguage'], 'zh-CN' if route.startswith('/zh/') else 'en-AU')
                    self.assertTrue((output / article['image'].removeprefix(origin + '/')).is_file())
                for schema_type in schemas.keys() & entity_counts.keys():
                    entity_counts[schema_type] += 1
                preview_html = (dist / page.relative_to(output)).read_text(encoding='utf-8')
                self.assertIn('<meta name="robots" content="noindex,nofollow">', preview_html)
                production_without_default = html.replace(
                    f'<link rel="alternate" hreflang="x-default" href="{origin + en_route}">', '',
                )
                preview_without_robots = preview_html.replace('<meta name="robots" content="noindex,nofollow">', '')
                self.assertEqual(production_without_default, preview_without_robots)
            self.assertEqual(len(expected), 68)
            self.assertEqual(entity_counts, {'Organization': 6, 'Service': 24, 'Article': 12})
            self.assertEqual(locations, sorted(expected))
            self.assertEqual(
                (output / 'robots.txt').read_text(encoding='utf-8'),
                f'User-agent: *\nDisallow:\nSitemap: {origin}/sitemap.xml\n',
            )
            self.assertIn('content="noindex"', (output / '404.html').read_text(encoding='utf-8'))
            self.assertEqual(
                (output / '404.html').read_bytes(), (dist / '404.html').read_bytes(),
            )
            for name in ('style.css', 'gc-inner-v4.js', 'assets/coast-hero.webp'):
                self.assertEqual((output / name).read_bytes(), (dist / name).read_bytes())
        self.assertEqual((dist / 'robots.txt').read_bytes(), preview_robots)
        self.assertEqual((dist / 'index.html').read_bytes(), preview_home)
        self.assertFalse((dist / 'sitemap.xml').exists())


if __name__ == '__main__':
    unittest.main()
