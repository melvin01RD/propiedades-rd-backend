import subprocess
import sys


def test_runs_as_a_script():
    """En un proceso nuevo: dentro de pytest los modelos ya están configurados."""
    result = subprocess.run(
        [sys.executable, "-m", "src.jobs.make_admin", "nadie-con-este-correo@test.com"],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 1, result.stderr
    assert "No hay ninguna cuenta" in result.stdout
