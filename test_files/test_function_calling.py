if __name__ == "__main__":
    import os
    import time
    import json

    from dotenv import load_dotenv
    from google import genai
    from google.genai import types

    load_dotenv(override=True)

    API_KEY = os.getenv("GEMINI_API_KEY")
    MODEL_NAME = os.getenv("GEMINI_MODEL")


    # Initialize Gemini client

    client = genai.Client(
        api_key=API_KEY,
        http_options=types.HttpOptions(
            timeout=30000,
            retry_options=types.HttpRetryOptions(
                attempts=1
            )
        )
    )


    # Sample Python function

    def list_website_files(website_name):

        return {
            "website": website_name,
            "files": [
                "index.html",
                "about.html",
                "services.html",
                "doctors.html",
                "contact.html",
                "assets/css/style.css",
                "assets/js/script.js"
            ]
        }


    # Declare the function as an AI tool

    website_tool = {
        "type": "function",
        "name": "list_website_files",
        "description": (
            "Lists all available files of a website."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "website_name": {
                    "type": "string",
                    "description": "Name of the website"
                }
            },
            "required": ["website_name"]
        }
    }


    print("Testing native function calling...")
    print("Model:", MODEL_NAME)

    start_time = time.time()

    try:

        # Send request with available tool

        interaction = client.interactions.create(
            model=MODEL_NAME,
            input=(
                "Use the list_website_files tool to list "
                "all files in the CarePlus Clinic website. "
                "Do not guess the filenames."
            ),
            tools=[website_tool]
        )

        function_results = []

        # Check whether AI requested a function

        for step in interaction.steps or []:

            if step.type == "function_call":

                print("\nAI requested function:", step.name)
                print("Arguments:", step.arguments)

                # Validate function name

                if step.name != "list_website_files":

                    raise RuntimeError(
                        "Unauthorized function requested."
                    )

                # Execute the Python function

                result = list_website_files(
                    **step.arguments
                )

                print("\nFunction Result:")

                print(json.dumps(result, indent=4))

                # Prepare tool response

                function_results.append({
                    "type": "function_result",
                    "name": step.name,
                    "call_id": step.id,
                    "result": [
                        {
                            "type": "text",
                            "text": json.dumps(result)
                        }
                    ]
                })

        if not function_results:

            raise RuntimeError(
                "AI did not request any function."
            )

        # Return function results to Gemini

        final_response = client.interactions.create(
            model=MODEL_NAME,
            input=function_results,
            previous_interaction_id=interaction.id
        )

        if not final_response.output_text:

            raise RuntimeError(
                "AI did not return a final response."
            )

        print("\nFinal AI Response:")

        print(final_response.output_text)

        print("\nPASS: Native function calling successful.")

    except Exception as error:

        print("\nFAILED:", error)

    finally:

        print(
            "\nExecution time:",
            round(time.time() - start_time, 2),
            "seconds"
        )