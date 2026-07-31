import unittest

from app_main import JpegStreamPublisher


def stream_config(**overrides):
    cfg = {
        "enabled": True,
        "host": "",
        "port": 8000,
        "max_clients": 1,
        "every_n_frames": 4,
        "jpeg_quality": 65,
        "max_consecutive_errors": 3,
    }
    cfg.update(overrides)
    return cfg


class FakeErr:
    @staticmethod
    def check_raise(result, message):
        if result not in (None, 0):
            raise RuntimeError(message)


class FakeStream:
    def __init__(self, host, port, max_clients, write_result=0):
        self.bound_host = host
        self.bound_port = port
        self.max_clients = max_clients
        self.write_result = write_result
        self.writes = []
        self.stop_count = 0

    def start(self):
        return 0

    def stop(self):
        self.stop_count += 1
        return 0

    def write(self, image):
        self.writes.append(image)
        return self.write_result

    def host(self):
        return "0.0.0.0"

    def port(self):
        return self.bound_port


class FakeHttp:
    def __init__(self, write_result=0):
        self.write_result = write_result
        self.created = []

    def JpegStreamer(self, host, port, max_clients):
        stream = FakeStream(
            host, port, max_clients, write_result=self.write_result
        )
        self.created.append(stream)
        return stream


class FakeSourceImage:
    def __init__(self):
        self.qualities = []

    def to_jpeg(self, quality):
        self.qualities.append(quality)
        return ("source-jpeg", quality)


class JpegStreamPublisherTests(unittest.TestCase):
    def test_disabled_stream_does_not_construct_http_server(self):
        http = FakeHttp()
        publisher = JpegStreamPublisher(
            {"enabled": False, "port": "unused"}
        )

        self.assertFalse(publisher.start(http, FakeErr()))
        self.assertEqual(http.created, [])
        self.assertFalse(publisher.active)

    def test_valid_stream_starts_and_uses_independent_frame_interval(self):
        http = FakeHttp()
        publisher = JpegStreamPublisher(stream_config())

        self.assertTrue(publisher.start(http, FakeErr()))
        self.assertEqual(
            [index for index in range(9) if publisher.due(index)],
            [0, 4, 8],
        )
        self.assertEqual(len(http.created), 1)
        self.assertEqual(http.created[0].bound_port, 8000)

    def test_publish_encodes_the_supplied_source_image(self):
        http = FakeHttp()
        publisher = JpegStreamPublisher(stream_config())
        publisher.start(http, FakeErr())
        source = FakeSourceImage()

        self.assertTrue(publisher.publish(source))
        self.assertEqual(source.qualities, [65])
        self.assertEqual(
            http.created[0].writes, [("source-jpeg", 65)]
        )
        self.assertEqual(publisher.frames_written, 1)

    def test_stream_write_errors_never_escape_and_disable_only_stream(self):
        http = FakeHttp(write_result=1)
        publisher = JpegStreamPublisher(stream_config())
        publisher.start(http, FakeErr())
        source = FakeSourceImage()

        self.assertFalse(publisher.publish(source))
        self.assertFalse(publisher.publish(source))
        self.assertTrue(publisher.active)
        self.assertFalse(publisher.publish(source))
        self.assertFalse(publisher.active)
        self.assertEqual(http.created[0].stop_count, 1)

    def test_invalid_enabled_configuration_fails_open(self):
        http = FakeHttp()
        publisher = JpegStreamPublisher(
            stream_config(jpeg_quality=50)
        )

        self.assertFalse(publisher.start(http, FakeErr()))
        self.assertFalse(publisher.active)
        self.assertEqual(http.created, [])


if __name__ == "__main__":
    unittest.main()
