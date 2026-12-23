import asyncio
import threading
import unittest

from tests.unit.async_test_utils import (AsyncTestCase, MockResponse, RecordingLogger, create_async_communicator, json_response,
                                         read_all, serve, wait_until)

from worldline.acquiring.sdk.aio.communication.async_default_connection import CHUNK_SIZE
from worldline.acquiring.sdk.communication.communication_exception import CommunicationException
from worldline.acquiring.sdk.communication.response_exception import ResponseException

PDF_HEADERS = (("Content-Type", "application/pdf"),)
BIG_BODY = b"0123456789abcdef" * 131072  # 2 MiB, much more than fits in the buffers between the server and the client
TIMEOUT = 5
# httpx hands out a body in chunks of the chunk size, so a first part of that size is there before the rest
FIRST = b"f" * CHUNK_SIZE


class AsyncBinaryResponseTest(AsyncTestCase):
    """Tests that a binary response is streamed, and that its connection is released however the response ends"""

    async def assert_connection_is_free(self, communicator, server):
        """With one connection in the pool, a new call only completes when the connection of the earlier call was released"""
        before = len(server.requests)
        headers, chunks = await asyncio.wait_for(communicator.get_with_binary_response("/v1/next", None, None, None), TIMEOUT)
        self.assertTrue(len(server.requests) > before)
        await asyncio.wait_for(read_all(chunks), TIMEOUT)

    async def test_the_body_is_streamed(self):
        release = threading.Event()
        self.addCleanup(release.set)
        response = MockResponse(headers=PDF_HEADERS, body=[FIRST, b"second"], chunk_wait=lambda index: release.wait(TIMEOUT) if index == 0 else None)
        with serve(response) as server:
            async with create_async_communicator(server.address, socket_timeout=TIMEOUT) as communicator:
                headers, chunks = await asyncio.wait_for(communicator.get_with_binary_response("/v1/doc", None, None, None), TIMEOUT)

                self.assertEqual("application/pdf", headers["Content-Type"])
                self.assertEqual(FIRST, await asyncio.wait_for(chunks.__anext__(), TIMEOUT))
                self.assertFalse(release.is_set())
                release.set()
                self.assertEqual(b"second", await asyncio.wait_for(chunks.__anext__(), TIMEOUT))
                with self.assertRaises(StopAsyncIteration):
                    await chunks.__anext__()
                with self.assertRaises(StopAsyncIteration):
                    await chunks.__anext__()

    async def test_chunks_are_not_larger_than_the_chunk_size(self):
        content = bytes(range(256)) * 200
        with serve(MockResponse(headers=PDF_HEADERS, body=content)) as server:
            async with create_async_communicator(server.address) as communicator:
                _, chunks = await communicator.get_with_binary_response("/v1/doc", None, None, None)
                received = [chunk async for chunk in chunks]

        self.assertTrue(all(0 < len(chunk) <= CHUNK_SIZE for chunk in received))
        self.assertEqual(content, b"".join(received))

    async def test_the_connection_is_released_when_the_body_has_been_read(self):
        with serve(MockResponse(headers=PDF_HEADERS, body=b"content")) as server:
            async with create_async_communicator(server.address, max_connections=1) as communicator:
                for _ in range(3):
                    _, chunks = await asyncio.wait_for(communicator.get_with_binary_response("/v1/doc", None, None, None), TIMEOUT)
                    self.assertEqual(b"content", await asyncio.wait_for(read_all(chunks), TIMEOUT))
                self.assertEqual(3, len(server.requests))

    async def test_closing_early_releases_the_connection(self):
        with serve(MockResponse(headers=PDF_HEADERS, body=BIG_BODY)) as server:
            async with create_async_communicator(server.address, socket_timeout=TIMEOUT, max_connections=1) as communicator:
                _, chunks = await asyncio.wait_for(communicator.get_with_binary_response("/v1/doc", None, None, None), TIMEOUT)
                first = await asyncio.wait_for(chunks.__anext__(), TIMEOUT)
                self.assertTrue(0 < len(first) < len(BIG_BODY))

                await chunks.aclose()

                await self.assert_connection_is_free(communicator, server)

    async def test_closing_more_than_once(self):
        with serve(MockResponse(headers=PDF_HEADERS, body=BIG_BODY)) as server:
            async with create_async_communicator(server.address, socket_timeout=TIMEOUT, max_connections=1) as communicator:
                _, chunks = await communicator.get_with_binary_response("/v1/doc", None, None, None)
                await chunks.__anext__()
                await chunks.aclose()
                await chunks.aclose()
                with self.assertRaises(StopAsyncIteration):
                    await chunks.__anext__()
                await self.assert_connection_is_free(communicator, server)

    async def test_closing_after_the_body_has_been_read(self):
        with serve(MockResponse(headers=PDF_HEADERS, body=b"content")) as server:
            async with create_async_communicator(server.address, max_connections=1) as communicator:
                _, chunks = await communicator.get_with_binary_response("/v1/doc", None, None, None)
                await read_all(chunks)
                await chunks.aclose()
                await chunks.aclose()
                await self.assert_connection_is_free(communicator, server)

    async def test_async_with_closes_the_chunks(self):
        with serve(MockResponse(headers=PDF_HEADERS, body=BIG_BODY)) as server:
            async with create_async_communicator(server.address, socket_timeout=TIMEOUT, max_connections=1) as communicator:
                _, chunks = await communicator.get_with_binary_response("/v1/doc", None, None, None)
                async with chunks:
                    await chunks.__anext__()
                await self.assert_connection_is_free(communicator, server)

    async def test_async_with_closes_the_chunks_after_an_error(self):
        with serve(MockResponse(headers=PDF_HEADERS, body=BIG_BODY)) as server:
            async with create_async_communicator(server.address, socket_timeout=TIMEOUT, max_connections=1) as communicator:
                _, chunks = await communicator.get_with_binary_response("/v1/doc", None, None, None)
                with self.assertRaises(KeyError):
                    async with chunks:
                        await chunks.__anext__()
                        raise KeyError("test")
                await self.assert_connection_is_free(communicator, server)

    async def test_cancelling_while_the_body_is_read_releases_the_connection(self):
        release = threading.Event()
        self.addCleanup(release.set)
        response = MockResponse(headers=PDF_HEADERS, body=[FIRST, b"second"], chunk_wait=lambda index: release.wait(TIMEOUT) if index == 0 else None)
        received = []

        async def read(chunks):
            async for chunk in chunks:
                received.append(chunk)

        with serve(response) as server:
            async with create_async_communicator(server.address, socket_timeout=TIMEOUT, max_connections=1) as communicator:
                _, chunks = await communicator.get_with_binary_response("/v1/doc", None, None, None)
                task = asyncio.ensure_future(read(chunks))
                self.assertTrue(await wait_until(lambda: received == [FIRST]))

                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                release.set()

                await self.assert_connection_is_free(communicator, server)

    async def test_cancelling_while_waiting_for_the_response_releases_the_connection(self):
        release = threading.Event()
        self.addCleanup(release.set)
        slow = [True]

        def responder(request):
            if slow[0]:
                release.wait(TIMEOUT)
            return MockResponse(headers=PDF_HEADERS, body=b"content")

        with serve(responder) as server:
            async with create_async_communicator(server.address, socket_timeout=TIMEOUT, max_connections=1) as communicator:
                task = asyncio.ensure_future(communicator.get_with_binary_response("/v1/doc", None, None, None))
                self.assertTrue(await wait_until(lambda: len(server.requests) == 1))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                slow[0] = False
                release.set()

                await self.assert_connection_is_free(communicator, server)

    async def test_a_timeout_while_the_body_is_read_releases_the_connection(self):
        release = threading.Event()
        self.addCleanup(release.set)
        slow = [True]

        def responder(request):
            if slow[0]:
                return MockResponse(headers=PDF_HEADERS, body=[FIRST, b"second"], chunk_wait=lambda index: release.wait(TIMEOUT) if index == 0 else None)
            return MockResponse(headers=PDF_HEADERS, body=b"content")

        logger = RecordingLogger()
        with serve(responder) as server:
            async with create_async_communicator(server.address, socket_timeout=0.2, max_connections=1) as communicator:
                communicator.enable_logging(logger)
                _, chunks = await communicator.get_with_binary_response("/v1/doc", None, None, None)
                self.assertEqual(FIRST, await chunks.__anext__())
                with self.assertRaises(CommunicationException):
                    await chunks.__anext__()
                slow[0] = False
                release.set()

                await self.assert_connection_is_free(communicator, server)

        # request, response and the error that ended the body
        self.assertIsNotNone(logger.entries[2][1])

    async def test_a_connection_that_breaks_while_the_body_is_read(self):
        def break_connection(index):
            raise ConnectionError("the server stops")

        slow = [True]

        def responder(request):
            if slow[0]:
                return MockResponse(headers=PDF_HEADERS, body=[FIRST, b"second"], chunk_wait=break_connection)
            return MockResponse(headers=PDF_HEADERS, body=b"content")

        with serve(responder) as server:
            async with create_async_communicator(server.address, max_connections=1) as communicator:
                _, chunks = await communicator.get_with_binary_response("/v1/doc", None, None, None)
                with self.assertRaises(CommunicationException):
                    await asyncio.wait_for(read_all(chunks), TIMEOUT)
                slow[0] = False

                await self.assert_connection_is_free(communicator, server)

    async def test_a_binary_error_response_releases_the_connection(self):
        slow = [True]

        def responder(request):
            if slow[0]:
                return json_response('{"errorId": "1"}', status=500)
            return MockResponse(headers=PDF_HEADERS, body=b"content")

        with serve(responder) as server:
            async with create_async_communicator(server.address, max_connections=1) as communicator:
                for _ in range(3):
                    with self.assertRaises(ResponseException) as context:
                        await asyncio.wait_for(communicator.get_with_binary_response("/v1/doc", None, None, None), TIMEOUT)
                    self.assertEqual(500, context.exception.status_code)
                slow[0] = False

                await self.assert_connection_is_free(communicator, server)

    async def test_the_other_methods_with_a_binary_response(self):
        with serve(MockResponse(headers=PDF_HEADERS, body=b"content")) as server:
            async with create_async_communicator(server.address, max_connections=1) as communicator:
                for call in (communicator.delete_with_binary_response,):
                    _, chunks = await call("/v1/doc", None, None, None)
                    self.assertEqual(b"content", await read_all(chunks))
                for call in (communicator.post_with_binary_response, communicator.put_with_binary_response):
                    _, chunks = await call("/v1/doc", None, None, {"a": "b"}, None)
                    self.assertEqual(b"content", await read_all(chunks))

        self.assertEqual(["DELETE", "POST", "PUT"], [request.method for request in server.requests])


if __name__ == '__main__':
    unittest.main()
