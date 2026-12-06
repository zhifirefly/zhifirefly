"""Work backwards from a deadline to plan when each step should start."""

import argparse
from datetime import datetime, timedelta


def parse_deadline(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M")
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            '请用 "年-月-日 时:分" 填写截止时间，例如 "2026-12-06 18:00"'
        ) from error


def parse_step(value):
    name, separator, duration = value.rpartition("=")
    name = name.strip()
    if not separator or not name:
        raise argparse.ArgumentTypeError('请用 "事项=分钟" 填写每一步，例如 "坐地铁=25"')

    try:
        minutes = int(duration)
    except ValueError as error:
        raise argparse.ArgumentTypeError("每一步的分钟数必须是正整数") from error
    if minutes <= 0:
        raise argparse.ArgumentTypeError("每一步的分钟数必须是正整数")
    return name, minutes


def main():
    parser = argparse.ArgumentParser(description="给一个截止时间，倒推每一步几点开始。")
    parser.add_argument("deadline", type=parse_deadline, help="截止时间，格式为 YYYY-MM-DD HH:MM")
    parser.add_argument("steps", nargs="+", type=parse_step, metavar="事项=分钟", help="按执行顺序列出事项")
    args = parser.parse_args()

    start = args.deadline
    schedule = []
    try:
        for name, minutes in reversed(args.steps):
            start -= timedelta(minutes=minutes)
            schedule.append((start, name, minutes))
    except OverflowError:
        parser.error("总耗时太长，无法计算开始时间")

    for start, name, minutes in reversed(schedule):
        print(f"{start:%Y-%m-%d %H:%M}  {name}（{minutes} 分钟）")
    print(f"{args.deadline:%Y-%m-%d %H:%M}  截止")


if __name__ == "__main__":
    main()
