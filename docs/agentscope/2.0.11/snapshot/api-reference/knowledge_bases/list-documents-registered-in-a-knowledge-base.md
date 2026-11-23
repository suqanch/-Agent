> ## Documentation Index
> Fetch the complete documentation index at: https://docs.agentscope.io/llms.txt
> Use this file to discover all available pages before exploring further.

> ## Agent Instructions
> For AgentScope Python, use https://docs.agentscope.io/stable/en/index for new projects. For existing projects, check the installed agentscope version and use matching versioned documentation.
> The /latest/ alias points to the newest documentation and may move ahead of /stable/ when a development version exists. Do not mix AgentScope 1.x and 2.x APIs.
> State the AgentScope version when providing installation commands or code examples. ReMe uses its own continuously updated /reme/latest/ documentation.

# List documents registered in a knowledge base

> List every document registered against a knowledge base.

Reads from the storage backend (service-mode source of truth), so
documents in any lifecycle state — including ``pending`` /
``parsing`` / ``error`` — are returned alongside ``ready`` ones.

Args:
    knowledge_base_id (`str`):
        The target knowledge base id.
    user_id (`str`):
        Injected authenticated user ID.
    service (`KnowledgeBaseService`):
        Injected knowledge base service.

Returns:
    `ListKnowledgeDocumentsResponse`:
        One view per registered document.



## OpenAPI

````yaml /en/versions/2.0.3/deploy/openapi.json get /knowledge_bases/{knowledge_base_id}/documents
openapi: 3.1.0
info:
  title: AgentScope
  version: 2.0.3
servers: []
security: []
paths:
  /knowledge_bases/{knowledge_base_id}/documents:
    get:
      tags:
        - knowledge_bases
      summary: List documents registered in a knowledge base
      description: |-
        List every document registered against a knowledge base.

        Reads from the storage backend (service-mode source of truth), so
        documents in any lifecycle state — including ``pending`` /
        ``parsing`` / ``error`` — are returned alongside ``ready`` ones.

        Args:
            knowledge_base_id (`str`):
                The target knowledge base id.
            user_id (`str`):
                Injected authenticated user ID.
            service (`KnowledgeBaseService`):
                Injected knowledge base service.

        Returns:
            `ListKnowledgeDocumentsResponse`:
                One view per registered document.
      operationId: >-
        list_knowledge_documents_knowledge_bases__knowledge_base_id__documents_get
      parameters:
        - name: knowledge_base_id
          in: path
          required: true
          schema:
            type: string
            description: The knowledge base id.
            title: Knowledge Base Id
          description: The knowledge base id.
        - name: x-user-id
          in: header
          required: true
          schema:
            type: string
            description: >-
              Caller's user ID. Temporary header-based identity; will be
              replaced by JWT auth.
            title: X-User-Id
          description: >-
            Caller's user ID. Temporary header-based identity; will be replaced
            by JWT auth.
      responses:
        '200':
          description: Successful Response
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/ListKnowledgeDocumentsResponse'
        '404':
          description: Not found
        '422':
          description: Validation Error
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/HTTPValidationError'
components:
  schemas:
    ListKnowledgeDocumentsResponse:
      properties:
        documents:
          items:
            $ref: '#/components/schemas/KnowledgeDocumentView'
          type: array
          title: Documents
          description: One view per registered document.
        total:
          type: integer
          title: Total
          description: Total number of returned items.
      type: object
      required:
        - documents
        - total
      title: ListKnowledgeDocumentsResponse
      description: Response body for listing documents inside a knowledge base.
    HTTPValidationError:
      properties:
        detail:
          items:
            $ref: '#/components/schemas/ValidationError'
          type: array
          title: Detail
      type: object
      title: HTTPValidationError
    KnowledgeDocumentView:
      properties:
        id:
          type: string
          title: Id
          description: The document identifier.
        filename:
          type: string
          title: Filename
          description: Original filename at upload time.
        size:
          type: integer
          title: Size
          description: Document size in bytes.
        content_type:
          anyOf:
            - type: string
            - type: 'null'
          title: Content Type
          description: IANA media type recorded at upload time, if any.
        status:
          type: string
          enum:
            - pending
            - parsing
            - chunking
            - indexing
            - ready
            - error
          title: Status
          description: Current lifecycle state of the document.
        error:
          anyOf:
            - type: string
            - type: 'null'
          title: Error
          description: Human-readable failure reason when ``status == 'error'``.
        chunk_count:
          type: integer
          title: Chunk Count
          description: Number of chunks indexed so far.
          default: 0
        created_at:
          type: string
          format: date-time
          title: Created At
          description: Upload timestamp.
        updated_at:
          type: string
          format: date-time
          title: Updated At
          description: Last status transition timestamp.
      type: object
      required:
        - id
        - filename
        - size
        - status
        - created_at
        - updated_at
      title: KnowledgeDocumentView
      description: |-
        A document record as exposed to API clients.

        Surfaces both the static fields the UI needs to render a row
        (``filename`` / ``size``) and the live lifecycle fields the front
        end polls (``status`` / ``error`` / ``chunk_count``).  Internal
        fields (``user_id`` / ``blob_uri`` / ``processing_node`` / lease)
        are deliberately omitted — clients have no business introspecting
        them.
    ValidationError:
      properties:
        loc:
          items:
            anyOf:
              - type: string
              - type: integer
          type: array
          title: Location
        msg:
          type: string
          title: Message
        type:
          type: string
          title: Error Type
        input:
          title: Input
        ctx:
          type: object
          title: Context
      type: object
      required:
        - loc
        - msg
        - type
      title: ValidationError

````

This documentation is built and hosted on [Mintlify](https://mintlify.com), a developer documentation platform.