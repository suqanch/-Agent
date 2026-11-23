> ## Documentation Index
> Fetch the complete documentation index at: https://docs.agentscope.io/llms.txt
> Use this file to discover all available pages before exploring further.

> ## Agent Instructions
> For AgentScope Python, use https://docs.agentscope.io/stable/en/index for new projects. For existing projects, check the installed agentscope version and use matching versioned documentation.
> The /latest/ alias points to the newest documentation and may move ahead of /stable/ when a development version exists. Do not mix AgentScope 1.x and 2.x APIs.
> State the AgentScope version when providing installation commands or code examples. ReMe uses its own continuously updated /reme/latest/ documentation.

# Update Mcp

> Rename, enable/disable, or re-key an installed MCP.

Changing a secret is a re-render, not a field edit: an API key can
sit anywhere in the config — inside a URL, a header, an env var — so
the card's template plus the merged answers is the only thing that
knows where to put it.



## OpenAPI

````yaml /en/versions/2.0.6/deploy/openapi.json patch /mcp/{mcp_id}
openapi: 3.1.0
info:
  title: AgentScope
  version: 2.0.6
servers: []
security: []
paths:
  /mcp/{mcp_id}:
    patch:
      tags:
        - mcp
      summary: Update Mcp
      description: |-
        Rename, enable/disable, or re-key an installed MCP.

        Changing a secret is a re-render, not a field edit: an API key can
        sit anywhere in the config — inside a URL, a header, an env var — so
        the card's template plus the merged answers is the only thing that
        knows where to put it.
      operationId: update_mcp_mcp__mcp_id__patch
      parameters:
        - name: mcp_id
          in: path
          required: true
          schema:
            type: string
            title: Mcp Id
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
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/UpdateMCPRequest'
      responses:
        '200':
          description: Successful Response
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/MCPView'
        '422':
          description: Validation Error
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/HTTPValidationError'
components:
  schemas:
    UpdateMCPRequest:
      properties:
        name:
          anyOf:
            - type: string
            - type: 'null'
          title: Name
          description: >-
            A new name. Must match ``[a-zA-Z0-9_-]+`` and stay unique for this
            user.
        values:
          anyOf:
            - additionalProperties: true
              type: object
            - type: 'null'
          title: Values
          description: >-
            New answers to the card's ``inputs_schema``, merged over the stored
            ones — send only the keys that changed. The config is re-rendered
            from the card, so this needs the originating hub to still be
            registered and reachable.
        enabled:
          anyOf:
            - type: boolean
            - type: 'null'
          title: Enabled
          description: Whether the MCP is turned on.
      type: object
      title: UpdateMCPRequest
      description: The body of a library edit. Omitted fields are left alone.
    MCPView:
      properties:
        id:
          type: string
          title: Id
          description: The installed-MCP record id.
        name:
          type: string
          title: Name
          description: The MCP name, unique for this user.
        is_stateful:
          type: boolean
          title: Is Stateful
          description: Whether it needs a session.
        enabled:
          type: boolean
          title: Enabled
          description: Whether the user has it turned on.
        display_name:
          anyOf:
            - type: string
            - type: 'null'
          title: Display Name
          description: The card's user-facing name at install time.
        description:
          type: string
          title: Description
          description: The card's description at install time.
          default: ''
        tags:
          items:
            type: string
          type: array
          title: Tags
          description: The card's tags at install time.
        author:
          anyOf:
            - type: string
            - type: 'null'
          title: Author
          description: Who published the MCP, at install time.
        icon_url:
          anyOf:
            - type: string
            - type: 'null'
          title: Icon Url
          description: The card's icon at install time.
        url:
          anyOf:
            - type: string
            - type: 'null'
          title: Url
          description: The MCP's page on the hub's website.
        hub_id:
          anyOf:
            - type: string
            - type: 'null'
          title: Hub Id
          description: The hub it came from, or null when added by hand.
        card_id:
          anyOf:
            - type: string
            - type: 'null'
          title: Card Id
          description: The card's id on that hub.
        version:
          anyOf:
            - type: string
            - type: 'null'
          title: Version
          description: The card version installed.
      type: object
      required:
        - id
        - name
        - is_stateful
        - enabled
      title: MCPView
      description: |-
        One installed MCP, as shown in the user's library.

        The rendered ``mcp_config`` is deliberately left out: it carries the
        inputs the user filled in at install time, API keys included, and
        nothing on this screen needs them.
    HTTPValidationError:
      properties:
        detail:
          items:
            $ref: '#/components/schemas/ValidationError'
          type: array
          title: Detail
      type: object
      title: HTTPValidationError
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