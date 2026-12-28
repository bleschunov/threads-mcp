import subprocess
import sysconfig
from importlib.metadata import distribution
from pathlib import Path


def test_installed_command_loads_without_configuration() -> None:
    package = distribution("bleschunov-threads-mcp")
    assert package.metadata["License-Expression"] == "MIT"
    (command,) = package.entry_points.select(group="console_scripts", name="threads-mcp")
    assert callable(command.load())
    result = subprocess.run(
        [str(Path(sysconfig.get_path("scripts")) / command.name), "--help"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert "threads-mcp" in result.stdout
