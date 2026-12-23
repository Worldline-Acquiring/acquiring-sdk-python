# -*- coding: utf-8 -*-
#
# This file was automatically generated.
#
from typing import Mapping, Optional

from worldline.acquiring.sdk.aio.async_api_resource import AsyncApiResource
from worldline.acquiring.sdk.aio.v1.acquirer.merchant.async_merchant_client import AsyncMerchantClient


class AsyncAcquirerClient(AsyncApiResource):
    """
    Acquirer client for asynchronous code. Can be used by any number of concurrent tasks.
    """

    def __init__(self, parent: AsyncApiResource, path_context: Optional[Mapping[str, str]]):
        """
        :param parent:       :class:`worldline.acquiring.sdk.aio.async_api_resource.AsyncApiResource`
        :param path_context: Mapping[str, str]
        """
        super(AsyncAcquirerClient, self).__init__(parent=parent, path_context=path_context)

    def merchant(self, merchant_id: str) -> AsyncMerchantClient:
        """
        Resource /processing/v1/{acquirerId}/{merchantId}

        :param merchant_id:  str
        :return: :class:`worldline.acquiring.sdk.aio.v1.acquirer.merchant.async_merchant_client.AsyncMerchantClient`
        """
        sub_context = {
            "merchantId": merchant_id,
        }
        return AsyncMerchantClient(self, sub_context)
