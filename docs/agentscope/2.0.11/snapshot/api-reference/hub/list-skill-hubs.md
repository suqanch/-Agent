> ## Documentation Index
> Fetch the complete documentation index at: https://docs.agentscope.io/llms.txt
> Use this file to discover all available pages before exploring further.

> ## Agent Instructions
> For AgentScope Python, use https://docs.agentscope.io/stable/en/index for new projects. For existing projects, check the installed agentscope version and use matching versioned documentation.
> The /latest/ alias points to the newest documentation and may move ahead of /stable/ when a development version exists. Do not mix AgentScope 1.x and 2.x APIs.
> State the AgentScope version when providing installation commands or code examples. ReMe uses its own continuously updated /reme/latest/ documentation.

# List Skill Hubs

> Return every registered skill hub.



## OpenAPI

````yaml /en/versions/2.0.6/deploy/openapi.json get /hub/skill
openapi: 3.1.0
info:
  title: AgentScope
  version: 2.0.6
servers: []
security: []
paths:
  /hub/skill:
    get:
      tags:
        - hub
      summary: List Skill Hubs
      description: Return every registered skill hub.
      operationId: list_skill_hubs_hub_skill_get
      responses:
        '200':
          description: Successful Response
          content:
            application/json:
              schema:
                items:
                  $ref: '#/components/schemas/HubInfo'
                type: array
                title: Response List Skill Hubs Hub Skill Get
components:
  schemas:
    HubInfo:
      properties:
        hub_id:
          type: string
          title: Hub Id
          description: The id addressing this hub.
        display_name:
          type: string
          title: Display Name
          description: The user-facing hub name.
        description:
          type: string
          title: Description
          description: The user-facing description.
        icon_url:
          anyOf:
            - type: string
            - type: 'null'
          title: Icon Url
          description: An image identifying the hub, when it has one.
      type: object
      required:
        - hub_id
        - display_name
        - description
      title: HubInfo
      description: One registered hub, as shown in the hub picker.

````

This documentation is built and hosted on [Mintlify](https://mintlify.com), a developer documentation platform.