> ## Documentation Index
> Fetch the complete documentation index at: https://docs.agentscope.io/llms.txt
> Use this file to discover all available pages before exploring further.

> ## Agent Instructions
> For AgentScope Python, use https://docs.agentscope.io/stable/en/index for new projects. For existing projects, check the installed agentscope version and use matching versioned documentation.
> The /latest/ alias points to the newest documentation and may move ahead of /stable/ when a development version exists. Do not mix AgentScope 1.x and 2.x APIs.
> State the AgentScope version when providing installation commands or code examples. ReMe uses its own continuously updated /reme/latest/ documentation.

# Add Skills From Library

> Put skills the user has already installed into this workspace.

Each one is re-downloaded from its hub and piped into the
workspace; the server holds no copy in between. Adding is
per-skill, and the response says which ones landed.



## OpenAPI

````yaml /en/versions/2.0.6/deploy/openapi.json post /workspace/skill/from-library
openapi: 3.1.0
info:
  title: AgentScope
  version: 2.0.6
servers: []
security: []
paths:
  /workspace/skill/from-library:
    post:
      tags:
        - workspace
      summary: Add Skills From Library
      description: |-
        Put skills the user has already installed into this workspace.

        Each one is re-downloaded from its hub and piped into the
        workspace; the server holds no copy in between. Adding is
        per-skill, and the response says which ones landed.
      operationId: add_skills_from_library_workspace_skill_from_library_post
      parameters:
        - name: agent_id
          in: query
          required: true
          schema:
            type: string
            title: Agent Id
        - name: session_id
          in: query
          required: true
          schema:
            type: string
            title: Session Id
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
              $ref: '#/components/schemas/AddSkillsFromLibraryRequest'
      responses:
        '201':
          description: Successful Response
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/AddFromLibraryResponse'
        '422':
          description: Validation Error
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/HTTPValidationError'
components:
  schemas:
    AddSkillsFromLibraryRequest:
      properties:
        skill_ids:
          items:
            type: string
          type: array
          title: Skill Ids
          description: The installed-skill record ids to add.
      type: object
      required:
        - skill_ids
      title: AddSkillsFromLibraryRequest
      description: The request to put library skills into a workspace.
    AddFromLibraryResponse:
      properties:
        added:
          items:
            type: string
          type: array
          title: Added
          description: >-
            The names now in the workspace. Excludes ones already present, which
            are skipped rather than re-added.
        failed:
          additionalProperties:
            type: string
          type: object
          title: Failed
          description: Whatever could not be added, mapped to why.
      type: object
      title: AddFromLibraryResponse
      description: |-
        What landed, and what did not.

        Reported per item rather than as one status: installing is done one
        at a time, so a bad API key on the third pick must not throw away
        the two that worked.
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