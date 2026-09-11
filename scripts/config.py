#!/usr/bin/env python3
"""配置读取：~/.config/oversea-demand-mining/config.toml（包外），或 OVERSEA_DEMAND_CONFIG 覆盖。

坑规避：
- 密钥绝不硬编码进脚本、绝不打印到 stdout/日志（get() 只返回值，不 print）。
- 缺失时不静默失败：require() 抛出带填写指引的 MissingConfig，调用方打印指引后退出。
"""
import os
import sys

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None

DEFAULT_PATH = os.path.expanduser("~/.config/oversea-demand-mining/config.toml")
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE_PATH = os.path.join(SKILL_DIR, "config.example.toml")

_PLACEHOLDERS = {"", "REPLACE_WITH_WC_MCP_TOKEN", "REPLACE_ME"}


class MissingConfig(Exception):
    pass


def config_path():
    return os.environ.get("OVERSEA_DEMAND_CONFIG", DEFAULT_PATH)


def _hint(extra=""):
    return (
        f"缺少配置。请执行：\n"
        f"  mkdir -p {os.path.dirname(config_path())}\n"
        f"  cp {EXAMPLE_PATH} {config_path()}\n"
        f"  # 然后编辑填入真实值\n"
        f"或用环境变量 OVERSEA_DEMAND_CONFIG 指向已有配置文件。{extra}"
    )


def load():
    """返回 dict；文件不存在返回空 dict（调用方用 require() 判断具体字段）。"""
    path = config_path()
    if not os.path.exists(path):
        return {}
    if tomllib is None:
        raise MissingConfig("需要 Python 3.11+（tomllib）来解析 config.toml。")
    with open(path, "rb") as f:
        return tomllib.load(f)


def get(key, default=None):
    """读单个字段，占位符视为未填。绝不打印值。"""
    val = load().get(key, default)
    if isinstance(val, str) and val.strip() in _PLACEHOLDERS:
        return default
    return val


def require(key, human_name=None):
    """读必填字段，未填则抛 MissingConfig（含指引）。"""
    val = get(key)
    if not val:
        raise MissingConfig(_hint(f"\n缺失字段：{key}（{human_name or key}）"))
    return val


def status():
    """给 check_deps.py 用：返回各字段是否已填（只返回布尔，不返回值）。"""
    cfg = load()
    exists = os.path.exists(config_path())

    def filled(k):
        v = cfg.get(k)
        return bool(isinstance(v, str) and v.strip() and v.strip() not in _PLACEHOLDERS) or (
            v not in (None, "") and not isinstance(v, str)
        )

    return {
        "path": config_path(),
        "exists": exists,
        "web_cafe_kd_token": filled("web_cafe_kd_token"),
        "capsolver_api_key": filled("capsolver_api_key"),
        "proxy_server": cfg.get("proxy_server") or None,
        "cdp_port": cfg.get("cdp_port", 9222),
        "similarweb_base_url": cfg.get("similarweb_base_url") or None,
    }


if __name__ == "__main__":
    # 自检：打印配置状态（永不打印值本身）
    s = status()
    print(f"config path: {s['path']}")
    print(f"exists: {s['exists']}")
    print(f"web_cafe_kd_token filled: {s['web_cafe_kd_token']}")
    print(f"capsolver_api_key filled: {s['capsolver_api_key']}")
    print(f"cdp_port: {s['cdp_port']}")
    print(f"similarweb_base_url configured: {bool(s['similarweb_base_url'])}")
    if not s["exists"]:
        print("\n" + _hint(), file=sys.stderr)
        sys.exit(1)
