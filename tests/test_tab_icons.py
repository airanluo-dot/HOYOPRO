"""The tab brush must paint only the supplied ring in every raster/vector fallback."""
import struct
import unittest
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageChops, ImageStat


BRAND = Path(__file__).resolve().parents[1] / "public" / "brand"
TAB = BRAND / "tab-ring-v2"
SVG = "{http://www.w3.org/2000/svg}"


class TabIcons(unittest.TestCase):
    def assert_transparent_ring(self, image):
        alpha = image.convert("RGBA").getchannel("A")
        width, height = image.size
        self.assertEqual(width, height)
        histogram = alpha.histogram()
        self.assertGreater(histogram[0], width * height * .25)
        self.assertGreater(sum(histogram[192:]), width * height * .10)
        for point in ((0,0),(width-1,0),(0,height-1),(width-1,height-1),(width//2,height//2)):
            self.assertEqual(alpha.getpixel(point), 0, point)

    def test_vectors_keep_original_geometry_and_have_no_background_shape(self):
        master = ElementTree.parse(BRAND / "hoyopro-emblem-original.svg").getroot()
        supplied = ElementTree.parse(BRAND / "favicon.svg").getroot()
        for name, ink in (("ink.svg","#202020"),("white.svg","#ffffff")):
            svg = ElementTree.parse(TAB / name).getroot()
            self.assertEqual(svg.attrib["viewBox"], supplied.attrib["viewBox"])
            paintable = [e.tag for e in svg.iter() if e.tag not in (SVG+"title",SVG+"desc")]
            self.assertEqual(paintable,[SVG+"svg",SVG+"g",SVG+"path"])
            self.assertEqual(svg.find(SVG+"g").attrib["transform"],supplied.find(SVG+"g").attrib["transform"])
            ring = svg.find(".//"+SVG+"path")
            self.assertEqual(ring.attrib["d"],master.find(SVG+"path").attrib["d"])
            self.assertEqual(ring.attrib["fill-rule"],"evenodd")
            self.assertEqual(ring.attrib["fill"],ink)
            self.assertFalse(any("style" in e.attrib for e in svg.iter()))

    def test_both_png_themes_have_identical_alpha_and_a_transparent_center(self):
        with Image.open(BRAND/"favicon-32x32.png") as source, Image.open(TAB/"ink-32.png") as ink, Image.open(TAB/"white-32.png") as white:
            self.assertEqual(ink.size,(32,32))
            self.assertEqual(ink.convert("RGBA").tobytes(),source.convert("RGBA").tobytes())
            self.assert_transparent_ring(ink)
            self.assert_transparent_ring(white)
            self.assertEqual(ink.getchannel("A").tobytes(),white.getchannel("A").tobytes())
            self.assertTrue(all(white.getchannel(channel).getextrema()==(255,255) for channel in "RGB"))

    def test_all_seven_layers_of_both_ico_schemes_match_original_coverage(self):
        original = BRAND/"favicon.ico"
        self.assertEqual((TAB/"ring.ico").read_bytes(),original.read_bytes())
        self.assertEqual((BRAND.parent/"favicon.ico").read_bytes(),original.read_bytes())
        for name in ("ring.ico","white.ico"):
            payload = (TAB/name).read_bytes()
            self.assertEqual(struct.unpack_from("<3H",payload),(0,1,7))
            with Image.open(TAB/name) as icon, Image.open(original) as supplied:
                self.assertEqual(icon.ico.sizes(),{(n,n) for n in (16,24,32,48,64,128,256)})
                for index in range(7):
                    w,h,_,_,_,bits,size,offset = struct.unpack_from("<BBBBHHII",payload,6+index*16)
                    dimension = (w or 256,h or 256)
                    layer = icon.ico.getimage(dimension).convert("RGBA")
                    self.assert_transparent_ring(layer)
                    alpha=layer.getchannel("A")
                    self.assertEqual(alpha.tobytes(),supplied.ico.getimage(dimension).convert("RGBA").getchannel("A").tobytes())
                    if name=="white.ico":
                        for channel in "RGB":
                            self.assertEqual(ImageStat.Stat(layer.getchannel(channel),mask=alpha).extrema[0],(255,255))
                    data = payload[offset:offset+size]
                    if data.startswith(b"\x89PNG\r\n\x1a\n"):
                        continue
                    width,height = dimension
                    self.assertEqual(bits,32)
                    header_size = struct.unpack_from("<I",data)[0]
                    stride = ((width+31)//32)*4
                    mask = data[header_size+4*width*height:]
                    self.assertEqual(len(mask),stride*height)
                    for y in range(height):
                        for x in range(width):
                            bit = mask[(height-1-y)*stride+x//8] & (1 << (7-x%8))
                            if bool(bit) != (alpha.getpixel((x,y))==0):
                                self.fail(f"Incorrect AND mask in {name} {width}px at {x},{y}")

    def test_high_resolution_any_and_touch_candidates_preserve_the_supplied_ring(self):
        with Image.open(BRAND/"favicon-32x32.png") as supplied:
            reference=supplied.getchannel("A")
        for size in (120,152,167,180,192,384,512,1024):
            with self.subTest(size=size), Image.open(TAB/f"ring-{size}.png") as icon:
                self.assertEqual(icon.size,(size,size))
                self.assert_transparent_ring(icon)
                alpha=icon.getchannel("A")
                comparison=ImageChops.difference(reference,alpha.resize(reference.size,Image.Resampling.LANCZOS))
                self.assertLess(ImageStat.Stat(comparison).mean[0],2.0)
                self.assertEqual(ImageStat.Stat(icon.convert("RGB"),mask=alpha).extrema,[(32,32)]*3)

    def test_original_install_assets_and_maskable_backgrounds_remain_intact(self):
        for name in ("apple-touch-icon.png","pwa-icon-192.png","pwa-maskable-512.png"):
            with Image.open(BRAND/name) as icon:
                self.assertEqual(icon.convert("RGBA").getchannel("A").getextrema(),(255,255),name)
