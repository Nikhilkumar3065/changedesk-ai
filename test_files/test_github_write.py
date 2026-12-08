if __name__ == "__main__":
    import os
    import base64
    import requests
    from uuid import uuid4
    from dotenv import load_dotenv

    load_dotenv(override=True)

    GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
    GITHUB_OWNER = os.getenv("GITHUB_OWNER")

    if not GITHUB_TOKEN or not GITHUB_OWNER:
        raise ValueError("GitHub configuration is missing.")


    # Repository configuration

    REPO = "careplus-clinic"

    BASE_BRANCH = "main"

    TEST_BRANCH = f"ai/test-{uuid4().hex[:10]}"

    FILE_PATH = "index.html"

    API_URL = (
        f"https://api.github.com/repos/"
        f"{GITHUB_OWNER}/{REPO}"
    )

    HEADERS = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }


    # GitHub API request helper

    def github_request(method, endpoint, **kwargs):

        response = requests.request(
            method,
            f"{API_URL}{endpoint}",
            headers=HEADERS,
            timeout=20,
            **kwargs
        )

        if not response.ok:

            raise RuntimeError(
                f"GitHub API error {response.status_code}: "
                f"{response.text}"
            )

        return response


    branch_created = False
    pr_number = None
    test_passed = False
    cleanup_passed = True

    print("Testing GitHub write access...")
    print("Repository:", REPO)
    print("Test branch:", TEST_BRANCH)

    try:

        # Step 1: Get main branch commit SHA

        response = github_request(
            "GET",
            f"/git/ref/heads/{BASE_BRANCH}"
        )

        base_sha = response.json()["object"]["sha"]

        print("\nPASS: Main branch retrieved.")


        # Step 2: Create AI test branch

        github_request(
            "POST",
            "/git/refs",
            json={
                "ref": f"refs/heads/{TEST_BRANCH}",
                "sha": base_sha
            }
        )

        branch_created = True

        print("PASS: AI test branch created.")


        # Step 3: Read index.html from test branch

        response = github_request(
            "GET",
            f"/contents/{FILE_PATH}",
            params={"ref": TEST_BRANCH}
        )

        file_data = response.json()

        file_sha = file_data["sha"]

        original_content = base64.b64decode(
            file_data["content"]
        ).decode("utf-8")

        print("PASS: HTML file read successfully.")


        # Step 4: Add a harmless HTML comment

        updated_content = (
            original_content
            + "\n<!-- ChangeDesk AI connectivity test -->\n"
        )

        encoded_content = base64.b64encode(
            updated_content.encode("utf-8")
        ).decode("utf-8")


        # Step 5: Commit changes to AI branch only

        response = github_request(
            "PUT",
            f"/contents/{FILE_PATH}",
            json={
                "message": "Test ChangeDesk AI write access",
                "content": encoded_content,
                "sha": file_sha,
                "branch": TEST_BRANCH
            }
        )

        commit_sha = response.json()["commit"]["sha"]

        print("PASS: Changes committed to AI branch.")
        print("Commit SHA:", commit_sha)


        # Step 6: Create pull request

        response = github_request(
            "POST",
            "/pulls",
            json={
                "title": "ChangeDesk AI connectivity test",
                "body": (
                    "Temporary API integration test. "
                    "This pull request must not be merged."
                ),
                "head": TEST_BRANCH,
                "base": BASE_BRANCH
            }
        )

        pull_request = response.json()

        pr_number = pull_request["number"]

        print("PASS: Pull request created.")
        print("PR Number:", pr_number)
        print("PR URL:", pull_request["html_url"])


        # Step 7: Verify main branch is unchanged

        response = github_request(
            "GET",
            f"/git/ref/heads/{BASE_BRANCH}"
        )

        current_main_sha = response.json()["object"]["sha"]

        if current_main_sha != base_sha:

            raise RuntimeError(
                "Main branch changed during the test."
            )

        print("PASS: Main branch remains unchanged.")

        test_passed = True

    except Exception as error:

        print("\nFAILED:", error)

    finally:

        print("\nCleaning up test resources...")


        # Close the test pull request without merging

        if pr_number is not None:

            try:

                github_request(
                    "PATCH",
                    f"/pulls/{pr_number}",
                    json={"state": "closed"}
                )

                print("PASS: Test pull request closed.")

            except Exception as error:

                cleanup_passed = False

                print("Cleanup error:", error)


        # Delete only the temporary test branch

        if branch_created:

            try:

                github_request(
                    "DELETE",
                    f"/git/refs/heads/{TEST_BRANCH}"
                )

                print("PASS: Test branch deleted.")

            except Exception as error:

                cleanup_passed = False

                print("Cleanup error:", error)


        print("\n" + "=" * 50)

        if test_passed and cleanup_passed:

            print("PASS: GitHub write access verified.")
            print("No changes were merged into main.")

        else:

            print("FAILED: Test or cleanup incomplete.")
            print("Check the errors above.")

        print("=" * 50)