if __name__ == "__main__":
    import os
    import requests
    from dotenv import load_dotenv

    load_dotenv(override=True)

    GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
    GITHUB_OWNER = os.getenv("GITHUB_OWNER")

    GITHUB_API_URL = "https://api.github.com"

    if not GITHUB_TOKEN:
        raise ValueError("GitHub token is missing.")

    if not GITHUB_OWNER:
        raise ValueError("GitHub owner is missing.")


    # GitHub authentication headers

    HEADERS = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }


    # Sample website repositories

    REPOSITORIES = [
        "careplus-clinic",
        "fitzone-gym",
        "spice-garden-restaurant"
    ]


    # Test GitHub authentication

    print("Testing GitHub API connectivity...")
    print("-" * 50)

    response = requests.get(
        f"{GITHUB_API_URL}/user",
        headers=HEADERS,
        timeout=15
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"GitHub authentication failed: {response.status_code}"
        )

    user = response.json()

    print("Authentication: Successful")
    print("GitHub Username:", user["login"])


    # Test repository access

    passed = 0

    for repo in REPOSITORIES:

        print("\n" + "=" * 50)
        print("Repository:", repo)

        try:

            repo_url = (
                f"{GITHUB_API_URL}/repos/"
                f"{GITHUB_OWNER}/{repo}"
            )

            response = requests.get(
                repo_url,
                headers=HEADERS,
                timeout=15
            )

            response.raise_for_status()

            repository = response.json()

            branch = repository["default_branch"]

            print("Repository access: Successful")
            print("Default branch:", branch)
            print("Public repository:", not repository["private"])

            # List repository files

            files_response = requests.get(
                f"{repo_url}/contents",
                headers=HEADERS,
                params={"ref": branch},
                timeout=15
            )

            files_response.raise_for_status()

            files = files_response.json()

            print("\nRepository Files:")

            for file in files:

                print(
                    f"  {file['type']}: {file['name']}"
                )

            # Read homepage

            read_response = requests.get(
                f"{repo_url}/contents/index.html",
                headers=HEADERS,
                params={"ref": branch},
                timeout=15
            )

            read_response.raise_for_status()

            file_data = read_response.json()

            print("\nHomepage:", file_data["name"])
            print("File size:", file_data["size"], "bytes")
            print("Read access: Successful")

            print("PASS:", repo)

            passed += 1

        except requests.RequestException as error:

            print("FAILED:", error)


    # Final test summary

    print("\n" + "=" * 50)
    print("GITHUB API TEST SUMMARY")
    print("=" * 50)

    print("Total repositories:", len(REPOSITORIES))
    print("Passed:", passed)
    print("Failed:", len(REPOSITORIES) - passed)

    if passed == len(REPOSITORIES):

        print("\nPASS: All three repositories are accessible.")

    else:

        print("\nFAILED: Some repositories are inaccessible.")