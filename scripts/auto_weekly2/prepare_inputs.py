"""从已有运行结果准备可读JSON；不连接数据库，按专题整理文本，不调用模型。"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from apps.auto_weekly2.preprocessing import prepare_materials  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, type=Path)
    args = parser.parse_args()
    print("输入准备目录：", prepare_materials(args.run_dir))


if __name__ == "__main__":
    main()
