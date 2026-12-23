import os
import ssl
import tempfile
import unittest
import warnings
from urllib.parse import urlparse

from tests.unit.async_test_utils import AsyncTestCase, FakeConnection, MockAsyncAuthenticator

from worldline.acquiring.sdk.aio.async_client import AsyncClient
from worldline.acquiring.sdk.aio.async_communicator import AsyncCommunicator
from worldline.acquiring.sdk.aio.authentication.async_oauth2_authenticator import AsyncOAuth2Authenticator
from worldline.acquiring.sdk.aio.communication.async_default_connection import AsyncDefaultConnection
from worldline.acquiring.sdk.authentication.authorization_type import AuthorizationType
from worldline.acquiring.sdk.communication.metadata_provider import MetadataProvider
from worldline.acquiring.sdk.communicator_configuration import CommunicatorConfiguration
from worldline.acquiring.sdk.factory import Factory
from worldline.acquiring.sdk.json.default_marshaller import DefaultMarshaller
from worldline.acquiring.sdk.proxy_configuration import ProxyConfiguration

CLIENT_ID = "someId"
CLIENT_SECRET = "someSecret"
ENDPOINT = "https://api.preprod.acquiring.worldline-solutions.com"
TOKEN_URI = "https://sso.preprod.acquiring.worldline-solutions.com/auth/realms/acquiring_api/protocol/openid-acquiring/token"

CONFIGURATION = """[AcquiringSDK]
acquiring.api.endpoint.host=api.preprod.acquiring.worldline-solutions.com
acquiring.api.authorizationType=OAuth2
acquiring.api.oauth2.tokenUri={token_uri}
acquiring.api.connectTimeout=1000
acquiring.api.socketTimeout=1000
acquiring.api.maxConnections=25
acquiring.api.integrator=Worldline
{extra}
"""


def create_configuration_file(directory: str, extra: str = "") -> str:
    path = os.path.join(directory, "configuration.ini")
    with open(path, "w", encoding="utf-8") as written:
        written.write(CONFIGURATION.format(token_uri=TOKEN_URI, extra=extra))
    return path


def create_configuration(**kwargs) -> CommunicatorConfiguration:
    arguments = dict(api_endpoint=ENDPOINT, authorization_type=AuthorizationType.OAUTH2,
                     oauth2_client_id=CLIENT_ID, oauth2_client_secret=CLIENT_SECRET, oauth2_token_uri=TOKEN_URI,
                     connect_timeout=2, socket_timeout=3, max_connections=11, integrator="Worldline")
    arguments.update(kwargs)
    return CommunicatorConfiguration(**arguments)


class AsyncFactoryTest(AsyncTestCase):
    """Tests that the factory is capable of correctly creating asynchronous communicators and clients"""

    def setUp(self) -> None:
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.configuration_file = create_configuration_file(directory.name)
        self.directory = directory.name

    # noinspection PyUnresolvedReferences
    async def test_create_communicator_from_configuration(self):
        configuration = create_configuration()
        communicator = Factory.create_async_communicator_from_configuration(configuration)
        self.assertIsInstance(communicator, AsyncCommunicator)
        self.assertIs(DefaultMarshaller.instance(), communicator.marshaller)

        connection = communicator._AsyncCommunicator__connection
        self.assertIsInstance(connection, AsyncDefaultConnection)
        self.assertEqual(2, connection.connect_timeout)
        self.assertEqual(3, connection.socket_timeout)
        self.assertEqual(11, connection.max_connections)

        authenticator = communicator._AsyncCommunicator__authenticator
        self.assertIsInstance(authenticator, AsyncOAuth2Authenticator)
        self.assertEqual(CLIENT_ID, authenticator._AsyncOAuth2Authenticator__client_id)
        self.assertEqual(CLIENT_SECRET, authenticator._AsyncOAuth2Authenticator__client_secret)
        self.assertEqual(TOKEN_URI, authenticator._AsyncOAuth2Authenticator__token_uri)

        metadata_provider = communicator._AsyncCommunicator__metadata_provider
        self.assertIsInstance(metadata_provider, MetadataProvider)
        request_headers = metadata_provider.metadata_headers
        self.assertEqual(1, len(request_headers))
        self.assertEqual("X-WL-ServerMetaInfo", request_headers[0].name)
        self.assertEqual(urlparse(ENDPOINT), communicator._AsyncCommunicator__api_endpoint)
        await communicator.aclose()

    # noinspection PyUnresolvedReferences
    async def test_create_communicator_with_a_proxy(self):
        proxy_configuration = ProxyConfiguration("localhost", 8080, username="user", password="pass")
        communicator = Factory.create_async_communicator_from_configuration(create_configuration(proxy_configuration=proxy_configuration))

        connection = communicator._AsyncCommunicator__connection
        self.assertEqual("http://user:pass@localhost:8080", connection._AsyncDefaultConnection__proxy)
        authenticator = communicator._AsyncCommunicator__authenticator
        self.assertIs(proxy_configuration, authenticator._AsyncOAuth2Authenticator__proxy_configuration)

    # noinspection PyUnresolvedReferences
    async def test_the_authenticator_uses_the_ssl_context_of_the_connection(self):
        context = ssl.create_default_context()
        connection = AsyncDefaultConnection(2, 3, ssl_context=context)

        communicator = Factory.create_async_communicator_from_configuration(create_configuration(), connection=connection)
        client = Factory.create_async_client_from_configuration(create_configuration(), connection=connection)

        for authenticator in (communicator._AsyncCommunicator__authenticator, client._communicator._AsyncCommunicator__authenticator):
            self.assertIs(context, authenticator._AsyncOAuth2Authenticator__ssl_context)

    # noinspection PyUnresolvedReferences
    async def test_the_authenticator_has_no_ssl_context_when_the_connection_has_none(self):
        communicator = Factory.create_async_communicator_from_configuration(create_configuration())
        self.assertIsNone(communicator._AsyncCommunicator__authenticator._AsyncOAuth2Authenticator__ssl_context)
        await communicator.aclose()

    # noinspection PyUnresolvedReferences
    async def test_create_communicator_from_file(self):
        communicator = Factory.create_async_communicator_from_file(self.configuration_file, CLIENT_ID, CLIENT_SECRET)

        connection = communicator._AsyncCommunicator__connection
        self.assertIsInstance(connection, AsyncDefaultConnection)
        self.assertEqual(1000, connection.connect_timeout)
        self.assertEqual(1000, connection.socket_timeout)
        self.assertEqual(25, connection.max_connections)
        authenticator = communicator._AsyncCommunicator__authenticator
        self.assertIsInstance(authenticator, AsyncOAuth2Authenticator)
        self.assertEqual(CLIENT_ID, authenticator._AsyncOAuth2Authenticator__client_id)
        self.assertEqual(CLIENT_SECRET, authenticator._AsyncOAuth2Authenticator__client_secret)
        self.assertEqual(urlparse(ENDPOINT), communicator._AsyncCommunicator__api_endpoint)
        await communicator.aclose()

    # noinspection PyUnresolvedReferences
    async def test_create_communicator_with_the_given_components(self):
        connection = FakeConnection()
        authenticator = MockAsyncAuthenticator()
        metadata_provider = MetadataProvider("Other")
        marshaller = DefaultMarshaller()

        communicator = Factory.create_async_communicator_from_file(self.configuration_file, CLIENT_ID, CLIENT_SECRET,
                                                                   metadata_provider=metadata_provider,
                                                                   connection=connection,
                                                                   authenticator=authenticator,
                                                                   marshaller=marshaller)

        self.assertIs(connection, communicator._AsyncCommunicator__connection)
        self.assertIs(authenticator, communicator._AsyncCommunicator__authenticator)
        self.assertIs(metadata_provider, communicator._AsyncCommunicator__metadata_provider)
        self.assertIs(marshaller, communicator.marshaller)

    # noinspection PyUnresolvedReferences
    async def test_create_client(self):
        client = Factory.create_async_client_from_configuration(create_configuration())
        self.assertIsInstance(client, AsyncClient)
        self.assertIsInstance(client._communicator, AsyncCommunicator)
        await client.aclose()

        client = Factory.create_async_client_from_file(self.configuration_file, CLIENT_ID, CLIENT_SECRET)
        self.assertIsInstance(client, AsyncClient)
        self.assertEqual(25, client._communicator._AsyncCommunicator__connection.max_connections)
        await client.aclose()

        communicator = Factory.create_async_communicator_from_configuration(create_configuration())
        client = Factory.create_async_client_from_communicator(communicator)
        self.assertIs(communicator, client._communicator)
        await client.aclose()

    # noinspection PyUnresolvedReferences
    async def test_create_client_with_the_given_components(self):
        connection = FakeConnection()
        authenticator = MockAsyncAuthenticator()
        client = Factory.create_async_client_from_configuration(create_configuration(), connection=connection, authenticator=authenticator)
        self.assertIs(connection, client._communicator._AsyncCommunicator__connection)
        self.assertIs(authenticator, client._communicator._AsyncCommunicator__authenticator)

        client = Factory.create_async_client_from_file(self.configuration_file, CLIENT_ID, CLIENT_SECRET,
                                                       connection=connection, authenticator=authenticator)
        self.assertIs(connection, client._communicator._AsyncCommunicator__connection)
        self.assertIs(authenticator, client._communicator._AsyncCommunicator__authenticator)

    async def test_the_synchronous_entry_points_are_not_changed(self):
        """The synchronous factory methods still create the synchronous classes"""
        from worldline.acquiring.sdk.client import Client
        from worldline.acquiring.sdk.communication.default_connection import DefaultConnection
        from worldline.acquiring.sdk.communicator import Communicator

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            client = Factory.create_client_from_file(self.configuration_file, CLIENT_ID, CLIENT_SECRET)
        self.assertIsInstance(client, Client)
        # noinspection PyUnresolvedReferences
        communicator = client._communicator
        self.assertIsInstance(communicator, Communicator)
        # noinspection PyUnresolvedReferences
        self.assertIsInstance(communicator._Communicator__connection, DefaultConnection)


if __name__ == '__main__':
    unittest.main()
