> ## Documentation Index
> Fetch the complete documentation index at: https://docs.agentscope.io/llms.txt
> Use this file to discover all available pages before exploring further.

> ## Agent Instructions
> For AgentScope Python, use https://docs.agentscope.io/stable/en/index for new projects. For existing projects, check the installed agentscope version and use matching versioned documentation.
> The /latest/ alias points to the newest documentation and may move ahead of /stable/ when a development version exists. Do not mix AgentScope 1.x and 2.x APIs.
> State the AgentScope version when providing installation commands or code examples. ReMe uses its own continuously updated /reme/latest/ documentation.

# List Chat Ids

> Known chats for routing config: platform list ∪ passively seen.



## OpenAPI

````yaml /en/versions/2.0.6/deploy/openapi.json get /channels/{channel_id}/chat_ids
openapi: 3.1.0
info:
  title: AgentScope
  version: 2.0.6
servers: []
security: []
paths:
  /channels/{channel_id}/chat_ids:
    get:
      tags:
        - channels
      summary: List Chat Ids
      description: 'Known chats for routing config: platform list ∪ passively seen.'
      operationId: list_chat_ids_channels__channel_id__chat_ids_get
      parameters:
        - name: channel_id
          in: path
          required: true
          schema:
            type: string
            title: Channel Id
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
                $ref: '#/components/schemas/ChannelChatIdsResponse'
        '422':
          description: Validation Error
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/HTTPValidationError'
components:
  schemas:
    ChannelChatIdsResponse:
      properties:
        chats:
          items:
            $ref: '#/components/schemas/ChannelChatId'
          type: array
          title: Chats
      type: object
      title: ChannelChatIdsResponse
      description: Chats available for routing configuration.
    HTTPValidationError:
      properties:
        detail:
          items:
            $ref: '#/components/schemas/ValidationError'
          type: array
          title: Detail
      type: object
      title: HTTPValidationError
    ChannelChatId:
      properties:
        chat_id:
          type: string
          title: Chat Id
        name:
          type: string
          title: Name
          default: ''
        source:
          type: string
          title: Source
          description: '''platform'' or ''recorded''.'
      type: object
      required:
        - chat_id
        - source
      title: ChannelChatId
      description: A chat the bot can route to (from the platform or seen inbound).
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