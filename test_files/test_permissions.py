if __name__ == "__main__":
    import os

    import django

    from types import SimpleNamespace


    os.environ.setdefault(
        'DJANGO_SETTINGS_MODULE',
        'config.settings'
    )

    django.setup()


    from core.permissions import has_permission


    test_cases = [

        ('admin', 'manage_sites', True),
        ('admin', 'invite_members', True),
        ('admin', 'manage_members', True),
        ('admin', 'approve_plan', False),
        ('admin', 'approve_deployment', False),

        ('editor', 'create_request', True),
        ('editor', 'approve_plan', True),
        ('editor', 'run_ai', True),
        ('editor', 'manage_sites', False),
        ('editor', 'approve_deployment', False),

        ('reviewer', 'review_changes', True),
        ('reviewer', 'approve_deployment', True),
        ('reviewer', 'send_back_changes', True),
        ('reviewer', 'rollback_changes', True),
        ('reviewer', 'run_ai', False),
        ('reviewer', 'invite_members', False),

        ('unknown', 'view_dashboard', False),

    ]


    passed = 0

    failed = 0


    print("Testing role-based permissions...")

    print("=" * 60)


    for role, permission, expected in test_cases:

        membership = SimpleNamespace(
            role=role,
            is_active=True
        )

        actual = has_permission(
            membership,
            permission
        )

        if actual == expected:

            print(
                f"PASS: {role} -> {permission}"
                f" = {actual}"
            )

            passed += 1

        else:

            print(
                f"FAIL: {role} -> {permission}"
                f" = {actual}"
            )

            failed += 1


    # Test inactive membership

    inactive_member = SimpleNamespace(
        role='admin',
        is_active=False
    )

    if not has_permission(
        inactive_member,
        'manage_sites'
    ):

        print("PASS: Inactive membership denied.")

        passed += 1

    else:

        print("FAIL: Inactive membership allowed.")

        failed += 1


    # Test missing membership

    if not has_permission(
        None,
        'view_dashboard'
    ):

        print("PASS: Missing membership denied.")

        passed += 1

    else:

        print("FAIL: Missing membership allowed.")

        failed += 1


    print("\n" + "=" * 60)

    print("ROLE PERMISSION TEST SUMMARY")

    print("=" * 60)

    print("Total tests:", passed + failed)

    print("Passed:", passed)

    print("Failed:", failed)


    if failed == 0:

        print("\nPASS: All role permission tests passed.")

    else:

        print("\nFAIL: Permission tests require correction.")


    print("=" * 60)

    raise SystemExit(1 if failed else 0)