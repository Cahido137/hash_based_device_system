import sys

from .cli import main as cli_main


def main(argv: list[str] | None = None) -> int:
    """模块入口：默认启动终端；带 --gui 时启动图形界面。"""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--gui" in args:
        args = [item for item in args if item != "--gui"]
        from .gui import main as gui_main

        return gui_main(args)
    return cli_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
