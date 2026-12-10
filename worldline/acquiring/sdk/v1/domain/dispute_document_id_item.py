# -*- coding: utf-8 -*-
#
# This file was automatically generated.
#
from typing import Optional

from worldline.acquiring.sdk.domain.data_object import DataObject


class DisputeDocumentIdItem(DataObject):

    __document_id: Optional[str] = None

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

    def to_dictionary(self) -> dict:
        dictionary = super(DisputeDocumentIdItem, self).to_dictionary()
        if self.document_id is not None:
            dictionary['documentId'] = self.document_id
        return dictionary

    def from_dictionary(self, dictionary: dict) -> 'DisputeDocumentIdItem':
        super(DisputeDocumentIdItem, self).from_dictionary(dictionary)
        if 'documentId' in dictionary:
            self.document_id = dictionary['documentId']
        return self
