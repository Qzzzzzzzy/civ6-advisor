import os
import tempfile

import pytest

# 测试里写的日志、缓存都放到临时文件夹，不碰玩家自己的
os.environ["CIV6_ADVISOR_HOME"] = tempfile.mkdtemp(prefix="civ6-advisor-test-")


@pytest.fixture(autouse=True)
def _nothing_leaks_between_tests():
    """从假游戏里读到的名字、资料库、地图宽度、自动上传是全局的，用完还原。"""
    from civ6_advisor import kb, logsync, names
    from civ6_advisor.geo import set_wrap

    old = kb._KB
    yield
    kb._KB = old
    logsync.start("")
    names.use_game_names({})
    set_wrap(0)
