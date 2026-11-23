"""命令行入口：将参数处理交给 reporting.cli。"""

from apps.auto_weekly.reporting.cli import main

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except OSError:
        print("STORAGE_ERROR：结果读写或连接失败；未确认保存成功。")
        raise SystemExit(1)
