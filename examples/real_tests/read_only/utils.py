"""Keep direct read-only scripts using their own .env and the shared helpers."""

from pathlib import Path

from examples.real_tests import utils

get_comment_owner_display = utils.get_comment_owner_display
get_contractor_display = utils.get_contractor_display
get_credentials = utils.get_credentials
get_department_display = utils.get_department_display
get_employee_display = utils.get_employee_display
print_error = utils.print_error
print_header = utils.print_header
print_success = utils.print_success
print_warning = utils.print_warning


def load_env_file(env_path: Path | None = None) -> bool:
    """Load the selected file or the .env next to the read-only scripts."""
    return utils.load_env_file(
        env_path if env_path is not None else Path(__file__).with_name(".env")
    )
