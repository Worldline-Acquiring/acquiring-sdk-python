# -*- coding: utf-8 -*-
#
# This file was automatically generated.
#
from typing import Optional

from worldline.acquiring.sdk.domain.data_object import DataObject


class UploadDocumentResponse(DataObject):

    __document_id: Optional[str] = None
    __request_id: Optional[str] = None

    @property
    def document_id(self) -> Optional[str]:
        """
        | The identifier of a document related to the dispute case.
        |
        | The identifier changes once the document is linked to a dispute:
        
        * When you upload a document, we return a temporary identifier. Use it only in the ``documentIds`` of `Submit Evidence <#operation/submitEvidence>`_.
        * After the evidence is submitted, the document gets a permanent identifier. This identifier is shown in the dispute's entries and is the one you use with `Retrieve Dispute Document <#operation/getDisputeDocument>`_. The temporary identifier can no longer be used.

        Type: str
        """
        return self.__document_id

    @document_id.setter
    def document_id(self, value: Optional[str]) -> None:
        self.__document_id = value

    @property
    def request_id(self) -> Optional[str]:
        """
        | The unique Worldline identifier for the request that resulted in this response.

        Type: str
        """
        return self.__request_id

    @request_id.setter
    def request_id(self, value: Optional[str]) -> None:
        self.__request_id = value

    def to_dictionary(self) -> dict:
        dictionary = super(UploadDocumentResponse, self).to_dictionary()
        if self.document_id is not None:
            dictionary['documentId'] = self.document_id
        if self.request_id is not None:
            dictionary['requestId'] = self.request_id
        return dictionary

    def from_dictionary(self, dictionary: dict) -> 'UploadDocumentResponse':
        super(UploadDocumentResponse, self).from_dictionary(dictionary)
        if 'documentId' in dictionary:
            self.document_id = dictionary['documentId']
        if 'requestId' in dictionary:
            self.request_id = dictionary['requestId']
        return self
