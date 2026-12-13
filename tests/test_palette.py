"""Whole-poster quantization, actual build entry points and cache identity."""
import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from collector import calendar_ocr
from PIL import Image
from material_color_utilities import Hct, get_contrast_ratio

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import artwork
from palette import ALGORITHM, extract_theme, refresh_manifest, themed

spec = importlib.util.spec_from_file_location("event_artwork", Path(artwork.__file__).with_name("event-artwork.py"))
event_artwork = importlib.util.module_from_spec(spec)
spec.loader.exec_module(event_artwork)


def poster(color):
    image = Image.new("RGB", (540, 320), color)
    image.paste("#333333", (0,0,540,16))
    return image


def angular_distance(a,b):
    delta = abs(a-b) % 360
    return min(delta, 360-delta)


class Monet(unittest.TestCase):
    def test_identical_edges_distinct_interior_hues(self):
        themes=[]
        for color in ("#f4a3b6","#90d69c","#93c9ee"):
            theme=extract_theme(poster(color)); themes.append(theme)
            self.assertFalse(theme["dark"])
            self.assertLess(angular_distance(Hct(theme["seed"]).hue,Hct(color).hue),15)
            self.assertLess(angular_distance(Hct(theme["background"]).hue,Hct(color).hue),20)
            self.assertGreater(Hct(theme["background"]).chroma,15)
        self.assertEqual(len({t["background"] for t in themes}),3)

    def test_colored_inks_work_on_light_and_dark_surfaces(self):
        for color, dark in (("#f6ba72",False),("#c0df97",False),("#221539",True),("#0d3e35",True)):
            with self.subTest(color=color):
                result=extract_theme(poster(color))
                self.assertIs(result["dark"],dark)
                self.assertGreaterEqual(get_contrast_ratio(result["foreground"],result["background"]),7)
                self.assertGreaterEqual(get_contrast_ratio(result["link"],result["background"]),4.5)
                for role in ("foreground","link","background","seed"):
                    self.assertRegex(result[role],r"^#[0-9a-f]{6}$")

    def test_transparent_and_achromatic_art(self):
        image=Image.new("RGBA",(320,200),(255,0,0,0))
        with self.assertRaises(ValueError): extract_theme(image)
        image.paste((96,96,96,255),(90,60,250,140))
        theme=extract_theme(image)
        self.assertLess(Hct(theme["background"]).chroma,3)
        self.assertEqual(theme["seed"][1:3],theme["seed"][3:5])

    def test_verify_exact_image_even_when_url_and_filename_do_not_change(self):
        with tempfile.TemporaryDirectory() as folder:
            file=Path(folder)/"poster.webp"; poster("#f5a3b1").save(file,lossless=True)
            entry=themed({"src":"assets/poster.webp","original":"https://example.invalid/poster","hasText":True},file)
            self.assertEqual(entry["themeAlgorithm"],ALGORITHM)
            self.assertEqual(entry["themeArtworkSha256"],hashlib.sha256(file.read_bytes()).hexdigest())
            with patch("palette.extract_theme",side_effect=AssertionError("unchanged poster must stay cached")):
                self.assertEqual(themed(entry,file),entry)
            poster("#98d994").save(file,lossless=True)
            other=themed(entry,file)
            self.assertNotEqual(entry["theme"],other["theme"])
            self.assertNotEqual(entry["themeArtworkSha256"],other["themeArtworkSha256"])

    def test_game_manifest_backfills_a_reverified_poster_without_downloading_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            url='https://launcher-webstatic.mihoyo.com/cover.webp'
            image=poster('#94caee')
            for name in ('genshin.webp','genshin-small.webp'):
                image.save(out/name)
            (out/'games.json').write_text(json.dumps({'genshin':{'src':'assets/genshin.webp',
                'small':'assets/genshin-small.webp','original':url}}))
            def catalogue(endpoint,limit):
                if endpoint==artwork.LAUNCHER:
                    return json.dumps({'retcode':0,'data':{'games':[{'id':'1Z8W5NHUQb','biz':'hk4e_cn',
                        'display':{'name':'原神','language':'zh-cn','background':{'url':url}}}]}}).encode()
                if endpoint==url:raise AssertionError('matching verified pixels should be reused')
                raise OSError('test has no other sources')
            with patch.object(artwork,'fetch',side_effect=catalogue):
                artwork.update(out,out/'http-cache')
            row=json.loads((out/'games.json').read_text())['genshin']
            self.assertEqual(row['themeArtworkSha256'],hashlib.sha256((out/'genshin.webp').read_bytes()).hexdigest())
            self.assertEqual(row['gallerySrc'],row['src'])
            self.assertIn('background',row['theme'])

    def test_event_manifest_backfills_cached_art_and_drops_legacy_edge_color(self):
        with tempfile.TemporaryDirectory() as tmp:
            previous_dir=Path.cwd()
            try:
                os.chdir(tmp)
                root=Path("public/assets");root.mkdir(parents=True)
                data=Path("public/data/v1");data.mkdir(parents=True)
                url="https://upload-bbs.miyoushe.com/example/game.png"
                source="https://www.miyoushe.com/ys/article/1"
                data.joinpath("events.json").write_text(json.dumps({"events":[{"eventId":"verified","status":"active",
                    "editorialAssets":[{"url":url,"sourceUrl":source,"evidence":"官方主题封面"}]},
                    {"eventId":"unverified","status":"active","sourceUrl":source,"assets":[{"url":url}]}]}))
                stem="event-"+hashlib.sha256(url.encode()).hexdigest()[:16]
                image=poster("#ffba77")
                for suffix in ("","-small"):
                    image.save(root/(stem+suffix+".webp"))
                root.joinpath("events.json").write_text(json.dumps({url:{"src":"assets/"+stem+".webp",
                    "small":"assets/"+stem+"-small.webp","source":source,"hasText":True,"backdrop":"#333333"}}))
                with patch.object(calendar_ocr,"read_image",side_effect=AssertionError):
                    event_artwork.run()
                result=json.loads(root.joinpath("events.json").read_text())[url]
                self.assertEqual(result["eventIds"],["verified"])
                self.assertIn("theme",result); self.assertNotIn("backdrop",result)
                self.assertNotEqual(result["theme"]["background"],"#333333")
            finally:
                os.chdir(previous_dir)

    def test_poster_download_retries_transient_failures(self):
        url = "https://upload-bbs.miyoushe.com/example/game.png"
        image = poster("#ffba77")
        with (
            patch.object(calendar_ocr, "read_image", side_effect=[
                HTTPError(url, 503, "Service Unavailable", {}, None),
                URLError("connection reset"),
                image,
            ]) as download,
            patch.object(calendar_ocr, "sleep") as pause,
        ):
            self.assertIs(event_artwork.download_poster(url), image)
        self.assertEqual(download.call_count, 3)
        self.assertEqual([call.args for call in pause.call_args_list], [(1,), (3,)])

    def test_poster_download_bounds_retries_and_defers_server_cooldowns(self):
        url = "https://upload-bbs.miyoushe.com/example/game.png"
        for status, headers, attempts in ((503, {}, 3), (503, {"Retry-After": "60"}, 1),
                                          (429, {}, 1), (404, {}, 1)):
            with (
                self.subTest(status=status, headers=headers),
                patch.object(calendar_ocr, "read_image", side_effect=[
                    HTTPError(url, status, "Download failed", headers, None) for _ in range(attempts)
                ]) as download,
                patch.object(calendar_ocr, "sleep") as pause,
            ):
                with self.assertRaises(HTTPError):
                    event_artwork.download_poster(url)
                self.assertEqual(download.call_count, attempts)
                self.assertEqual(pause.call_count, attempts - 1)
