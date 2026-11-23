> ## Documentation Index
> Fetch the complete documentation index at: https://docs.agentscope.io/llms.txt
> Use this file to discover all available pages before exploring further.

> ## Agent Instructions
> For AgentScope Python, use https://docs.agentscope.io/stable/en/index for new projects. For existing projects, check the installed agentscope version and use matching versioned documentation.
> The /latest/ alias points to the newest documentation and may move ahead of /stable/ when a development version exists. Do not mix AgentScope 1.x and 2.x APIs.
> State the AgentScope version when providing installation commands or code examples. ReMe uses its own continuously updated /reme/latest/ documentation.

# List all agents

> Return all agent records belonging to the authenticated user.

Args:
    user_id (`str`):
        Injected authenticated user ID.
    storage (`StorageBase`):
        Injected storage backend.

Returns:
    `ListAgentsResponse`:
        All agent records and their total count.



## OpenAPI

````yaml /en/versions/2.0.2/deploy/openapi.json get /agent/
openapi: 3.1.0
info:
  title: AgentScope
  version: 2.0.1
servers: []
security: []
paths:
  /agent/:
    get:
      tags:
        - agent
      summary: List all agents
      description: |-
        Return all agent records belonging to the authenticated user.

        Args:
            user_id (`str`):
                Injected authenticated user ID.
            storage (`StorageBase`):
                Injected storage backend.

        Returns:
            `ListAgentsResponse`:
                All agent records and their total count.
      operationId: list_agents_agent__get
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
                $ref: '#/components/schemas/ListAgentsResponse'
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
    ListAgentsResponse:
      properties:
        agents:
          items:
            $ref: '#/components/schemas/AgentRecord'
          type: array
          title: Agents
          description: Agent records.
        total:
          type: integer
          title: Total
          description: Total number of agents.
      type: object
      required:
        - agents
        - total
      title: ListAgentsResponse
      description: Response body for listing agents.
    HTTPValidationError:
      properties:
        detail:
          items:
            $ref: '#/components/schemas/ValidationError'
          type: array
          title: Detail
      type: object
      title: HTTPValidationError
    AgentRecord:
      properties:
        id:
          type: string
          title: Id
          description: Unique identifier for the credential.
        updated_at:
          type: string
          format: date-time
          title: Updated At
        created_at:
          type: string
          format: date-time
          title: Created At
        user_id:
          type: string
          title: User Id
        source:
          type: string
          enum:
            - user
            - team
          title: Source
          default: user
        data:
          $ref: '#/components/schemas/AgentData'
      type: object
      required:
        - user_id
        - data
      title: AgentRecord
      description: The agent ORM model.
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
    AgentData:
      properties:
        id:
          type: string
          title: Id
          description: Unique agent id
        name:
          type: string
          title: Name
          description: The name of the agent.
        system_prompt:
          type: string
          format: textarea
          title: System Prompt
          description: The system prompt for the agent.
          default: You're a helpful assistant.
        context_config:
          $ref: '#/components/schemas/ContextConfig'
          title: Context Config
          description: The context config for the agent.
        react_config:
          $ref: '#/components/schemas/ReActConfig'
          title: React Config
          description: The react config for the agent.
      type: object
      required:
        - name
        - context_config
        - react_config
      title: AgentData
      description: The agent data model.
    ContextConfig:
      properties:
        trigger_ratio:
          type: number
          exclusiveMaximum: 0.9
          exclusiveMinimum: 0
          title: Trigger Ratio
          default: 0.8
        reserve_ratio:
          type: number
          exclusiveMaximum: 0.9
          exclusiveMinimum: 0
          title: Reserve Ratio
          default: 0.1
        compression_prompt:
          type: string
          format: textarea
          title: Compression Prompt
          default: >-
            <system-hint>You have been working on the task described above but
            have not yet completed it. Now write a continuation summary that
            will allow you to resume work efficiently in a future context window
            where the conversation history will be replaced with this summary.
            Your summary should be structured, concise, and
            actionable.</system-hint>
        summary_template:
          type: string
          format: textarea
          title: Summary Template
          default: |-
            <system-info>Here is a summary of your previous work
            # Task Overview
            {task_overview}

            # Current State
            {current_state}

            # Important Discoveries
            {important_discoveries}

            # Next Steps
            {next_steps}

            # Context to Preserve
            {context_to_preserve}</system-info>
        summary_schema:
          additionalProperties: true
          type: object
          title: Summary Schema
        tool_result_limit:
          type: integer
          title: Tool Result Limit
          description: >-
            The maximum length of the tool results in tokens. If exceeded, the
            tool result will be truncated.
          default: 3000
      type: object
      title: ContextConfig
      description: The context related configuration in AgentScope
    ReActConfig:
      properties:
        max_iters:
          type: integer
          title: Max Iterations
          description: The maximum number of reasoning-acting iterations in one reply
          default: 20
        stop_on_reject:
          type: boolean
          title: Rejection Handling
          description: Whether to stop replying when being rejected to execute tools.
          default: false
      type: object
      title: ReActConfig
      description: The reasoning related configuration

````

This documentation is built and hosted on [Mintlify](https://mintlify.com), a developer documentation platform.