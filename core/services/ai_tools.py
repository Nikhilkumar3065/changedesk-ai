import json

from core.services.github_service import (
    GitHubSecurityError,
    GitHubServiceError,
)


# ==========================================
# Native Gemini function declarations
# ==========================================

TOOLS = [

    {
        "type": "function",
        "name": "list_files",
        "description": (
            "List authorized website files "
            "in the assigned repository."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },

    {
        "type": "function",
        "name": "read_file",
        "description": (
            "Read the current content of an "
            "authorized website file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": (
                        "Repository-relative file path, "
                        "for example contact.html"
                    ),
                },
            },
            "required": ["path"],
        },
    },

    {
        "type": "function",
        "name": "search_files",
        "description": (
            "Search authorized website files "
            "for relevant text."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Text to search for "
                        "inside website files."
                    ),
                },
            },
            "required": ["query"],
        },
    },

    {
        "type": "function",
        "name": "write_file",
        "description": (
            "Stage the complete updated content "
            "of an existing file included in "
            "the approved change plan. "
            "Preserve unrelated file content. "
            "This does not commit or deploy changes."
        ),
        "parameters": {
            "type": "object",
            "properties": {

                "path": {
                    "type": "string",
                    "description": (
                        "Authorized repository-relative "
                        "file path."
                    ),
                },

                "content": {
                    "type": "string",
                    "description": (
                        "Complete updated file content, "
                        "not a partial snippet."
                    ),
                },

            },
            "required": ["path", "content"],
        },
    },

]


# ==========================================
# Expected tool arguments
# ==========================================

EXPECTED_ARGUMENTS = {

    "list_files": set(),

    "read_file": {"path"},

    "search_files": {"query"},

    "write_file": {"path", "content"},
    "replace_image": {"path", "source"},

}


# ==========================================
# Return permitted tool declarations
# ==========================================

def get_tools(read_only=False, *, images=False):

    if read_only:

        return [

            tool

            for tool in TOOLS

            if tool["name"] != "write_file"

        ]

    if images:
        return [*TOOLS, {
            "type": "function", "name": "replace_image",
            "description": (
                "Replace an approved PNG target with its exact approved "
                "repository source. Before calling this tool, you MUST "
                "call read_file on the target image path and receive "
                "a successful result. Listing files does not satisfy "
                "the read-before-write requirement."
            ),
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "source": {"type": "string"}},
                "required": ["path", "source"],
            },
        }]
    return TOOLS


# ==========================================
# Validate AI-generated arguments
# ==========================================

def validate_arguments(tool_name, arguments):

    if tool_name not in EXPECTED_ARGUMENTS:

        raise GitHubSecurityError(
            "Unknown or unauthorized AI tool."
        )

    if arguments is None:

        arguments = {}

    if not isinstance(arguments, dict):

        raise GitHubSecurityError(
            "Invalid tool arguments."
        )

    expected = EXPECTED_ARGUMENTS[tool_name]

    if set(arguments.keys()) != expected:

        raise GitHubSecurityError(
            "Unexpected or missing tool arguments."
        )

    for key, value in arguments.items():

        if not isinstance(value, str):

            raise GitHubSecurityError(
                f"Invalid argument type: {key}"
            )

        if not value.strip():

            raise GitHubServiceError(
                f"Empty tool argument: {key}"
            )

    return arguments


# ==========================================
# Execute an authorized function call
# ==========================================

def execute_tool(
    service,
    tool_name,
    arguments,
    read_only=False
):

    arguments = validate_arguments(

        tool_name,

        arguments

    )

    if read_only and tool_name in {"write_file", "replace_image"}:

        raise GitHubSecurityError(
            "File writing is disabled in read-only mode."
        )

    # --------------------------------------
    # List files
    # --------------------------------------

    if tool_name == "list_files":

        files = service.list_files()

        return {

            "success": True,

            "files": files,

            "file_count": len(files),

        }

    # --------------------------------------
    # Read file
    # --------------------------------------

    if tool_name == "read_file":

        path = arguments["path"]

        content = service.read_file(path)

        return {

            "success": True,

            "path": path,

            "content": content,

        }

    # --------------------------------------
    # Search files
    # --------------------------------------

    if tool_name == "search_files":

        query = arguments["query"]

        matches = service.search_files(query)

        return {

            "success": True,

            "query": query,

            "matches": matches,

            "match_count": len(matches),

        }

    # --------------------------------------
    # Write file
    # --------------------------------------

    if tool_name == "write_file":

        result = service.write_file(

            path=arguments["path"],

            content=arguments["content"],

        )

        return {

            "success": True,

            "result": result,

        }

    if tool_name == "replace_image" and getattr(service, "image_replacements", None):
        return {"success": True, "result": service.replace_image(**arguments)}
    raise GitHubSecurityError("Unauthorized tool execution blocked.")


# ==========================================
# Format result for Gemini Interactions API
# ==========================================

def build_function_result(
    call_id,
    tool_name,
    result
):

    return {

        "type": "function_result",

        "name": tool_name,

        "call_id": call_id,

        "result": [

            {

                "type": "text",

                "text": json.dumps(

                    result,

                    ensure_ascii=False

                ),

            }

        ],

    }
