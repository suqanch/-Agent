> ## Documentation Index
> Fetch the complete documentation index at: https://docs.agentscope.io/llms.txt
> Use this file to discover all available pages before exploring further.

> ## Agent Instructions
> For AgentScope Python, use https://docs.agentscope.io/stable/en/index for new projects. For existing projects, check the installed agentscope version and use matching versioned documentation.
> The /latest/ alias points to the newest documentation and may move ahead of /stable/ when a development version exists. Do not mix AgentScope 1.x and 2.x APIs.
> State the AgentScope version when providing installation commands or code examples. ReMe uses its own continuously updated /reme/latest/ documentation.

# Get browser WebRTC configuration

> Return deployment-provided ICE servers for browser negotiation.



## OpenAPI

````yaml /en/versions/2.0.10/deploy/openapi.json get /realtime/config
openapi: 3.1.0
info:
  title: AgentScope
  version: 2.0.10
servers: []
security: []
paths:
  /realtime/config:
    get:
      tags:
        - realtime
      summary: Get browser WebRTC configuration
      description: Return deployment-provided ICE servers for browser negotiation.
      operationId: get_realtime_config_realtime_config_get
      parameters:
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
                $ref: '#/components/schemas/RealtimeConfigResponse'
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
    RealtimeConfigResponse:
      properties:
        ice_servers:
          items:
            $ref: '#/components/schemas/RealtimeIceServer'
          type: array
          title: Ice Servers
          description: RTCIceServer-compatible dictionaries.
      type: object
      required:
        - ice_servers
      title: RealtimeConfigResponse
      description: Browser-facing WebRTC configuration.
    HTTPValidationError:
      properties:
        detail:
          items:
            $ref: '#/components/schemas/ValidationError'
          type: array
          title: Detail
      type: object
      title: HTTPValidationError
    RealtimeIceServer:
      properties:
        urls:
          anyOf:
            - type: string
            - items:
                type: string
              type: array
          title: Urls
        username:
          anyOf:
            - type: string
            - type: 'null'
          title: Username
        credential:
          anyOf:
            - type: string
            - type: 'null'
          title: Credential
        credentialType:
          anyOf:
            - type: string
              enum:
                - password
                - oauth
            - type: 'null'
          title: Credentialtype
      additionalProperties: false
      type: object
      required:
        - urls
      title: RealtimeIceServer
      description: Browser-compatible WebRTC ICE server configuration.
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