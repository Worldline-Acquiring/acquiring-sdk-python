# -*- coding: utf-8 -*-
#
# This file was automatically generated.
#
from typing import Mapping, Optional

from worldline.acquiring.sdk.aio.async_api_resource import AsyncApiResource
from worldline.acquiring.sdk.aio.v1.acquirer.async_acquirer_client import AsyncAcquirerClient
from worldline.acquiring.sdk.aio.v1.disputedocuments.async_dispute_documents_client import AsyncDisputeDocumentsClient
from worldline.acquiring.sdk.aio.v1.disputeentries.async_dispute_entries_client import AsyncDisputeEntriesClient
from worldline.acquiring.sdk.aio.v1.disputemanagement.async_dispute_management_client import AsyncDisputeManagementClient
from worldline.acquiring.sdk.aio.v1.ping.async_ping_client import AsyncPingClient


class AsyncV1Client(AsyncApiResource):
    """
    V1 client for asynchronous code. Can be used by any number of concurrent tasks.
    """
    def __init__(self, parent: AsyncApiResource, path_context: Optional[Mapping[str, str]]):
        """
        :param parent:       :class:`worldline.acquiring.sdk.aio.async_api_resource.AsyncApiResource`
        :param path_context: Mapping[str, str]
        """
        super(AsyncV1Client, self).__init__(parent=parent, path_context=path_context)

    def acquirer(self, acquirer_id: str) -> AsyncAcquirerClient:
        """
        Resource /processing/v1/{acquirerId}

        :param acquirer_id:  str
        :return: :class:`worldline.acquiring.sdk.aio.v1.acquirer.async_acquirer_client.AsyncAcquirerClient`
        """
        sub_context = {
            "acquirerId": acquirer_id,
        }
        return AsyncAcquirerClient(self, sub_context)

    def ping(self) -> AsyncPingClient:
        """
        Resource /services/v1/ping

        :return: :class:`worldline.acquiring.sdk.aio.v1.ping.async_ping_client.AsyncPingClient`
        """
        return AsyncPingClient(self, None)

    def dispute_management(self) -> AsyncDisputeManagementClient:
        """
        Resource /dispute-management/v1/disputes/search

        :return: :class:`worldline.acquiring.sdk.aio.v1.disputemanagement.async_dispute_management_client.AsyncDisputeManagementClient`
        """
        return AsyncDisputeManagementClient(self, None)

    def dispute_documents(self) -> AsyncDisputeDocumentsClient:
        """
        Resource /dispute-management/v1/documents

        :return: :class:`worldline.acquiring.sdk.aio.v1.disputedocuments.async_dispute_documents_client.AsyncDisputeDocumentsClient`
        """
        return AsyncDisputeDocumentsClient(self, None)

    def dispute_entries(self) -> AsyncDisputeEntriesClient:
        """
        Resource /dispute-management/v1/dispute-entries/search

        :return: :class:`worldline.acquiring.sdk.aio.v1.disputeentries.async_dispute_entries_client.AsyncDisputeEntriesClient`
        """
        return AsyncDisputeEntriesClient(self, None)
