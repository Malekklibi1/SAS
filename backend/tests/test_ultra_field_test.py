from pathlib import Path
import subprocess
import sys


def test_standalone_ultra_field_simulation() -> None:
    script = Path(__file__).parents[2] / "tests" / "run_ultra_field_test.py"
    completed = subprocess.run(
        [sys.executable, str(script)],
        cwd=script.parents[1],
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "ALL 5 FIELD PHASES PASSED" in completed.stdout
    assert "orders=5" in completed.stdout
    assert "offline_mutations=10" in completed.stdout
