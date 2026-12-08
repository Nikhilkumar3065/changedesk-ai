if __name__ == "__main__":
    import os
    import time
    from dotenv import load_dotenv
    from google import genai
    from google.genai import types

    load_dotenv(override=True)

    API_KEY = os.getenv("GEMINI_API_KEY")
    MODEL_NAME = os.getenv("GEMINI_MODEL")

    client = genai.Client(
        api_key=API_KEY,
        http_options=types.HttpOptions(
            timeout=20000,
            retry_options=types.HttpRetryOptions(
                attempts=1
            )
        )
    )

    print("Testing Gemini Interactions API...")
    print("Model:", MODEL_NAME)

    start = time.time()

    try:

        response = client.interactions.create(
            model=MODEL_NAME,
            input="Reply with: ChangeDesk AI is working."
        )

        if not response.output_text:
            raise RuntimeError("No text response returned.")

        print("\nResponse:", response.output_text)

        print("\nPASS: Gemini API is working.")

    except Exception as error:

        print("\nFAILED:", error)

    finally:

        print(
            "Execution time:",
            round(time.time() - start, 2),
            "seconds"
        )