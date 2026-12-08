import unittest

from airthumb.mjpeg import extract_jpeg_frames


class MJPEGTests(unittest.TestCase):
    def test_extracts_multiple_jpegs_and_keeps_partial_frame(self):
        buffer = bytearray(
            b"header\xff\xd8first\xff\xd9tail\xff\xd8second\xff\xd9"
            b"next\xff\xd8partial"
        )

        frames = extract_jpeg_frames(buffer)

        self.assertEqual(
            [b"\xff\xd8first\xff\xd9", b"\xff\xd8second\xff\xd9"],
            frames,
        )
        self.assertEqual(b"\xff\xd8partial", bytes(buffer))


if __name__ == "__main__":
    unittest.main()
