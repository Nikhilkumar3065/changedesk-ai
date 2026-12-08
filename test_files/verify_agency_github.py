if __name__ == "__main__":
    import requests

    from uuid import uuid4

    from core.models import GitHubCredential
    from core.encryption import decrypt_credential


    OWNER = "Nikhilkumar3065"

    API_URL = "https://api.github.com"

    AGENCIES = {
        "Digital Agency A": {
            "careplus-clinic": True,
            "fitzone-gym": True,
            "spice-garden-restaurant": False,
        },
        "Digital Agency B": {
            "careplus-clinic": False,
            "fitzone-gym": False,
            "spice-garden-restaurant": True,
        },
    }

    tokens = []

    passed = 0
    failed = 0


    for agency_name, repositories in AGENCIES.items():

        print("\n" + "=" * 50)
        print(agency_name)
        print("=" * 50)

        credential = GitHubCredential.objects.get(
            workspace__name=agency_name,
            is_active=True
        )

        token = decrypt_credential(
            credential.encrypted_token
        )

        tokens.append(token)

        print(
            "Encrypted storage:",
            token != credential.encrypted_token
        )

        print(
            "Connection status:",
            credential.connection_status
        )

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        for repo, expected_access in repositories.items():

            repo_url = f"{API_URL}/repos/{OWNER}/{repo}"

            branch = f"ai/verify-{uuid4().hex[:12]}"

            try:

                main_response = requests.get(
                    f"{repo_url}/git/ref/heads/main",
                    timeout=15
                )

                main_response.raise_for_status()

                sha = main_response.json()["object"]["sha"]

                response = requests.post(
                    f"{repo_url}/git/refs",
                    headers=headers,
                    json={
                        "ref": f"refs/heads/{branch}",
                        "sha": sha,
                    },
                    timeout=15,
                    allow_redirects=False,
                )

                if response.status_code == 201:

                    cleanup = requests.delete(
                        f"{repo_url}/git/refs/heads/{branch}",
                        headers=headers,
                        timeout=15,
                        allow_redirects=False,
                    )

                    result = (
                        expected_access
                        and cleanup.status_code == 204
                    )

                    if cleanup.status_code != 204:

                        print("Manual cleanup required:", branch)

                elif response.status_code in (403, 404):

                    result = (
                        not expected_access
                        and response.headers.get(
                            "X-RateLimit-Remaining"
                        ) != "0"
                    )

                else:

                    result = False

                print(
                    repo,
                    "| HTTP:", response.status_code,
                    "|", "PASS" if result else "FAIL"
                )

                if result:
                    passed += 1
                else:
                    failed += 1

            except requests.RequestException:

                print(repo, "| Request failed")
                print("Check temporary branch:", branch)

                failed += 1


    print("\n" + "=" * 50)

    print(
        "Separate agency tokens:",
        len(tokens) == 2 and tokens[0] != tokens[1]
    )

    print("Passed repository tests:", passed)
    print("Failed repository tests:", failed)

    print("=" * 50)