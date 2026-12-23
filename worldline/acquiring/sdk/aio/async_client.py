# -*- coding: utf-8 -*-
#
# This file was automatically generated.
#
from .async_api_resource import AsyncApiResource
from .async_communicator import AsyncCommunicator

from worldline.acquiring.sdk.aio.v1.async_v1_client import AsyncV1Client
from worldline.acquiring.sdk.log.body_obfuscator import BodyObfuscator
from worldline.acquiring.sdk.log.communicator_logger import CommunicatorLogger
from worldline.acquiring.sdk.log.header_obfuscator import HeaderObfuscator
from worldline.acquiring.sdk.log.logging_capable import LoggingCapable
from worldline.acquiring.sdk.log.obfuscation_capable import ObfuscationCapable


class AsyncClient(AsyncApiResource, LoggingCapable, ObfuscationCapable):
    """
    Worldline Acquiring platform client for asynchronous code.

    It can be used by any number of concurrent tasks. Use aclose, or async with, to release its connections.
    """

    def __init__(self, communicator: AsyncCommunicator):
        """
        :param communicator:  :class:`worldline.acquiring.sdk.aio.async_communicator.AsyncCommunicator`
        """
        super(AsyncClient, self).__init__(communicator=communicator)

    def set_body_obfuscator(self, body_obfuscator: BodyObfuscator) -> None:
        # delegate to the communicator
        self._communicator.set_body_obfuscator(body_obfuscator)

    def set_header_obfuscator(self, header_obfuscator: HeaderObfuscator) -> None:
        # delegate to the communicator
        self._communicator.set_header_obfuscator(header_obfuscator)

    def enable_logging(self, communicator_logger: CommunicatorLogger) -> None:
        # delegate to the communicator
        self._communicator.enable_logging(communicator_logger)

    def disable_logging(self) -> None:
        # delegate to the communicator
        self._communicator.disable_logging()

    async def aclose(self) -> None:
        """
        Releases any system resources associated with this object.
        It is safe to call this more than once.
        """
        await self._communicator.aclose()

    async def __aenter__(self) -> 'AsyncClient':
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.aclose()

    def v1(self) -> AsyncV1Client:
        return AsyncV1Client(self, None)
