import os
import shutil
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def age_tools():
    """优先使用指定目录，否则依次查找仓库构建产物和 PATH。"""
    directory = os.environ.get("AGE_TEST_TOOLS")
    if directory:
        search_path = directory
    else:
        built = Path(__file__).resolve().parents[3] / ".build" / "age-tools"
        search_path = os.pathsep.join((str(built), os.environ.get("PATH", os.defpath)))
    age = shutil.which("age", path=search_path)
    keygen = shutil.which("age-keygen", path=search_path)
    if not age or not keygen:
        pytest.fail("备份测试需要 age 和 age-keygen，请检查 AGE_TEST_TOOLS 或运行 bash scripts/build-age.sh")
    return age, keygen
