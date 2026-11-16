import struct
import unittest
import zlib
import hashlib
import itertools

from pycommander.settings import settings_check_icon_png,settings_radio_icon_png


def pixels(png):
    size=struct.unpack('>I',png[16:20])[0]
    offset=8;compressed=bytearray()
    while offset<len(png):
        length=struct.unpack('>I',png[offset:offset+4])[0]
        if png[offset+4:offset+8]==b'IDAT':compressed.extend(png[offset+8:offset+8+length])
        offset+=length+12
    rows=zlib.decompress(compressed);stride=1+4*size
    return [tuple(rows[y*stride+1+x*4:y*stride+5+x*4]) for y in range(size) for x in range(size)]


class SettingsCheckIconTests(unittest.TestCase):
    def test_reference_0194_png_bytes_at_small_and_large_reading_sizes(self):
        golden={18:'9395d38405cc1ba94a8c83a0584d2075e47543d2c0440ab2cca6b4bfe64743df',
            20:'fe831215930eef7ead5f23e19bada0c78bc920614802f9262de0a7f92626e549',
            24:'fe83ef064b9c4ec028a3275e7b33e98506789328b98d418611fd4ff92f43c93c',
            36:'fa311b839475f1646b445dcb8a9278e02b1008e7a9dad3446e22f0f1f26c8369',
            60:'44d28e5a3c48341c03523767d7178b27f69c75b20092323c6b3d58cd3b85e4d8',
            96:'5788fac9c962d9b88f715a37f938bd3ec003c4969e60f0315736b3bae1358043',
            128:'51c9e40cbe47f4498294f22eee11be1133a7e0e73b4f489ae96520480ab37e29'}
        for size,expected in golden.items():
            digest=hashlib.sha256()
            for render in (settings_check_icon_png,settings_radio_icon_png):
                for flags in itertools.product((False,True),repeat=3):digest.update(render(size,*flags))
            self.assertEqual(digest.hexdigest(),expected,size)

    def test_four_distinct_states_and_antialiased_edges(self):
        for size in (18,20,24):
            for dark in (False,True):
                images=[]
                for selected,disabled in ((False,False),(True,False),(False,True),(True,True)):
                    png=settings_check_icon_png(size,selected,disabled,dark)
                    self.assertEqual(struct.unpack('>II',png[16:24]),(size,size))
                    rgba=pixels(png)
                    self.assertEqual(rgba[0][3],0)
                    self.assertTrue(any(0<p[3]<255 for p in rgba))
                    images.append(png)
                self.assertEqual(len(set(images)),4)

    def test_enabled_symbol_is_a_tick_not_cross(self):
        rgba=pixels(settings_check_icon_png(20,True,False,False))
        for x,y in ((5,10),(8,13),(14,7)):
            self.assertEqual(rgba[y*20+x],(255,255,255,255))
        for x,y in ((5,5),(14,14),(10,6)):
            self.assertEqual(rgba[y*20+x],(23,111,188,255))

    def test_bytes_reused_without_interpreter_owned_image_cache(self):
        self.assertIs(settings_check_icon_png(20,True,False,False),
                      settings_check_icon_png(20,True,False,False))


if __name__=='__main__':unittest.main()
