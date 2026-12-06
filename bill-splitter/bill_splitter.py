"""Split a bill evenly and distribute any leftover cents."""

import argparse
import re


def parse_amount(value):
    match = re.fullmatch(r"([0-9]+)(?:\.([0-9]{1,2}))?", value.strip())
    if not match:
        raise argparse.ArgumentTypeError("金额须为非负数，最多两位小数，例如 129.99")

    whole, fraction = match.groups()
    try:
        return int(whole) * 100 + int((fraction or "").ljust(2, "0"))
    except ValueError as error:
        raise argparse.ArgumentTypeError("金额过大") from error


def main():
    parser = argparse.ArgumentParser(description="把账单平摊到每个人，精确到分。")
    parser.add_argument("amount", type=parse_amount, metavar="金额", help="账单总额（元）")
    parser.add_argument("people", nargs="+", metavar="名字", help="参与分摊的人")
    args = parser.parse_args()

    names = [name.strip() for name in args.people]
    if any(not name for name in names):
        parser.error("名字不能为空")
    if len(set(names)) != len(names):
        parser.error("名字不能重复，请用不同的称呼区分同名的人")

    share, remainder = divmod(args.amount, len(names))
    for index, name in enumerate(names):
        due = share + int(index < remainder)
        yuan, cents = divmod(due, 100)
        print(f"{name}  {yuan}.{cents:02d} 元")


if __name__ == "__main__":
    main()
