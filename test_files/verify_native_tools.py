if __name__ == "__main__":
    import os

    from google import genai

    from core.services.github_service import GitHubService

    from core.services.ai_tools import (
        get_tools,
        execute_tool,
        build_function_result,
    )


    # ==========================================
    # Gemini configuration
    # ==========================================

    MODEL_NAME = os.getenv(

        "GEMINI_MODEL",

        "gemini-3.5-flash-lite"

    )

    API_KEY = os.getenv("GEMINI_API_KEY")

    if not API_KEY:

        raise RuntimeError(
            "Gemini API key is missing."
        )

    client = genai.Client(
        api_key=API_KEY
    )


    # ==========================================
    # Authorized GitHub context
    # ==========================================

    service = GitHubService(

        workspace_id=1,

        request_id=1

    )


    # ==========================================
    # Read-only tool declarations
    # ==========================================

    tools = get_tools(
        read_only=True
    )


    prompt = """
You are ChangeDesk AI.

This is a read-only verification of native
function calling.

Perform these operations using the supplied tools:

1. Call list_files to list authorized website files.
2. Call search_files to search for clinicPhone.
3. Read contact.html using read_file.
4. Report the existing clinic contact number.

Do not guess the file contents.
Use the actual tool results.

Do not modify any files.
Do not create branches, commits or pull requests.
"""


    # ==========================================
    # Start Gemini interaction
    # ==========================================

    print("=" * 50)

    print("Model:", MODEL_NAME)

    print("Repository:", service.repo)

    print("Mode: Read-only")

    print("=" * 50)


    interaction = client.interactions.create(

        model=MODEL_NAME,

        input=prompt,

        tools=tools,

    )


    # ==========================================
    # Bounded verification loop
    # ==========================================

    tool_count = 0

    called_tools = set()

    completed = False

    MAX_ROUNDS = 5

    MAX_TOOL_CALLS = 8


    for round_number in range(
        1,
        MAX_ROUNDS + 1
    ):

        function_calls = [

            step

            for step in interaction.steps

            if step.type == "function_call"

        ]

        if not function_calls:

            if interaction.status != "completed":

                raise RuntimeError(
                    "Gemini interaction did not complete."
                )

            completed = True

            print("\nFinal Gemini response:")

            print(interaction.output_text)

            break

        if round_number == MAX_ROUNDS:

            raise RuntimeError(
                "Maximum verification rounds reached."
            )

        if (
            tool_count + len(function_calls)
            > MAX_TOOL_CALLS
        ):

            raise RuntimeError(
                "Maximum verification tool calls reached."
            )

        function_results = []

        for step in function_calls:

            tool_count += 1

            print(
                f"\nTool #{tool_count}: {step.name}"
            )

            result = execute_tool(

                service=service,

                tool_name=step.name,

                arguments=step.arguments,

                read_only=True,

            )

            called_tools.add(step.name)

            print("Execution: SUCCESS")

            function_results.append(

                build_function_result(

                    call_id=step.id,

                    tool_name=step.name,

                    result=result,

                )

            )

        interaction = client.interactions.create(

            model=MODEL_NAME,

            input=function_results,

            tools=tools,

            previous_interaction_id=interaction.id,

        )


    # ==========================================
    # Verify final result
    # ==========================================

    required_tools = {

        "list_files",

        "search_files",

        "read_file",

    }

    print("\n" + "=" * 50)

    print("Total tool calls:", tool_count)

    print("Tools called:", sorted(called_tools))

    print("Website modifications: None")

    if (
        completed
        and required_tools.issubset(called_tools)
    ):

        print("Native function calling: PASS")

    else:

        raise RuntimeError(
            "Native function calling verification incomplete."
        )

    print("=" * 50)