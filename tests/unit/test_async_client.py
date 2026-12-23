import unittest
from unittest.mock import AsyncMock, MagicMock

from tests.unit.async_test_utils import AsyncTestCase, FakeConnection, MockAsyncAuthenticator, RecordingLogger

from worldline.acquiring.sdk.aio.async_client import AsyncClient
from worldline.acquiring.sdk.aio.async_communicator import AsyncCommunicator
from worldline.acquiring.sdk.communication.metadata_provider import MetadataProvider
from worldline.acquiring.sdk.factory import Factory
from worldline.acquiring.sdk.json.default_marshaller import DefaultMarshaller
from worldline.acquiring.sdk.log.body_obfuscator import BodyObfuscator
from worldline.acquiring.sdk.log.header_obfuscator import HeaderObfuscator

try:
    from worldline.acquiring.sdk.aio.v1.async_v1_client import AsyncV1Client
except ImportError:  # the clients of the API are generated from its specification, and are not there when the SDK is generated on its own
    AsyncV1Client = None


def create_communicator(connection=None):
    return AsyncCommunicator("https://localhost", connection if connection is not None else FakeConnection(),
                             MockAsyncAuthenticator(), MetadataProvider("Worldline"), DefaultMarshaller.instance())


class AsyncClientTest(AsyncTestCase):
    """Tests for the AsyncClient class: it passes settings and closing on to its communicator"""

    @unittest.skipIf(AsyncV1Client is None, "the clients of the API are not generated")
    async def test_v1(self):
        client = AsyncClient(create_communicator())
        self.assertIsInstance(client.v1(), AsyncV1Client)

    async def test_the_communicator_is_required(self):
        with self.assertRaises(ValueError):
            AsyncClient(None)

    async def test_logging_and_obfuscation_are_passed_to_the_communicator(self):
        communicator = MagicMock(spec=AsyncCommunicator)
        client = AsyncClient(communicator)
        logger, body_obfuscator, header_obfuscator = RecordingLogger(), BodyObfuscator(), HeaderObfuscator()

        client.enable_logging(logger)
        client.set_body_obfuscator(body_obfuscator)
        client.set_header_obfuscator(header_obfuscator)
        client.disable_logging()

        communicator.enable_logging.assert_called_once_with(logger)
        communicator.set_body_obfuscator.assert_called_once_with(body_obfuscator)
        communicator.set_header_obfuscator.assert_called_once_with(header_obfuscator)
        communicator.disable_logging.assert_called_once_with()

    async def test_aclose_closes_the_communicator(self):
        communicator = MagicMock(spec=AsyncCommunicator)
        communicator.aclose = AsyncMock()
        client = AsyncClient(communicator)

        await client.aclose()

        communicator.aclose.assert_awaited_once_with()

    async def test_aclose_can_be_called_more_than_once(self):
        connection = FakeConnection()
        client = AsyncClient(create_communicator(connection))
        await client.aclose()
        await client.aclose()
        self.assertEqual(2, connection.closed)

    async def test_async_with_closes_the_client(self):
        connection = FakeConnection()
        async with AsyncClient(create_communicator(connection)) as client:
            self.assertIsInstance(client, AsyncClient)
            self.assertEqual(0, connection.closed)
        self.assertEqual(1, connection.closed)

    async def test_async_with_closes_the_client_after_an_error(self):
        connection = FakeConnection()
        with self.assertRaises(KeyError):
            async with AsyncClient(create_communicator(connection)):
                raise KeyError("test")
        self.assertEqual(1, connection.closed)

    async def test_the_client_from_the_factory_uses_the_communicator(self):
        communicator = create_communicator()
        client = Factory.create_async_client_from_communicator(communicator)
        self.assertIs(communicator, client._communicator)


if __name__ == '__main__':
    unittest.main()
