"""保留旧 README 的入口，使用同一套点播检测和家宽准入。"""
from check_dns import Network
from generate import run

if __name__ == "__main__":
    run(Network(), publish=True)
