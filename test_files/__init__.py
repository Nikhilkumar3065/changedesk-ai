"""Discover only the isolated Django tests in this folder."""

AUTOMATED_MODULES = (
    "tests",
    "test_analytics",
    "test_encryption",
    "test_evaluation",
    "test_external_links",
    "test_health_service",
    "test_permission_matrix",
    "test_ready_notification",
    "test_repair",
    "test_rollback",
    "test_security",
    "test_settings_models",
    "test_workflow",
)


def load_tests(loader, standard_tests, pattern):
    return loader.loadTestsFromNames(f"{__name__}.{name}" for name in AUTOMATED_MODULES)
