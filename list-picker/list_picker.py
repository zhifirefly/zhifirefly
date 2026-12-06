"""Choose one or more distinct items from a list at random."""

import argparse
from random import sample


def main():
    parser = argparse.ArgumentParser(description="从一堆选项里随机抽签。")
    parser.add_argument("options", nargs="+", metavar="选项", help="要抽签的选项")
    parser.add_argument("-n", "--count", type=int, default=1, help="抽取数量，默认抽 1 个")
    args = parser.parse_args()

    labels = [option.strip() for option in args.options]
    if any(not label for label in labels):
        parser.error("选项不能为空")
    options = list(dict.fromkeys(labels))
    if not 1 <= args.count <= len(options):
        parser.error(f"抽取数量必须在 1 到 {len(options)} 之间")

    for option in sample(options, args.count):
        print(option)


if __name__ == "__main__":
    main()
